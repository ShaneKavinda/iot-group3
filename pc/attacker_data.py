"""M13 accepted-derived-data boundary; never follows raw-session lineage paths."""
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re

import numpy as np

from make_windows import FEATURE_COLUMNS, ROOT, feature_schema, read_features

ACCEPTED_MANIFEST = '313213c1712ef271aac79ec1b3f719c465da472d060f4db85aaadd17c2119794'
COUNT_SUFFIXES = ('packet_count', 'interarrival_mean_s', 'interarrival_std_s',
                  'burst_count', 'burst_max_packets')
GROUPS = {
    'count_timing': [c for c in FEATURE_COLUMNS if c.endswith(COUNT_SUFFIXES)],
    'size': [c for c in FEATURE_COLUMNS if not c.endswith(COUNT_SUFFIXES)],
    'combined': list(FEATURE_COLUMNS),
}


def digest(path):
    """SHA-256 of a local artifact."""
    with Path(path).open('rb') as source:
        return hashlib.file_digest(source, 'sha256').hexdigest()


def read_json(path):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError('Duplicate JSON key: ' + key)
            result[key] = value
        return result

    def invalid(value):
        raise ValueError('Nonfinite JSON value: ' + value)

    return json.loads(Path(path).read_text(encoding='utf-8'),
                      object_pairs_hook=unique, parse_constant=invalid)


def load_protocol(path):
    protocol = read_json(path)
    expected = read_json(ROOT / 'experiments/m13_protocol.json')
    if protocol != expected or protocol['dataset_manifest_sha256'] != ACCEPTED_MANIFEST:
        raise ValueError('Unsupported M13 protocol; revise implementation before selection')
    if protocol['feature_groups'] != GROUPS:
        raise ValueError('Protocol feature groups differ from canonical M12 order')
    return protocol


@dataclass
class Split:
    matrix: np.ndarray
    keys: list
    labels: object = None
    excluded: object = None


class Dataset:
    def __init__(self, path, protocol):
        self.path = Path(path).resolve()
        self.protocol = protocol
        manifest_path = self.path / 'events_private/dataset-manifest.json'
        if digest(manifest_path) != protocol['dataset_manifest_sha256']:
            raise ValueError('Accepted dataset manifest hash changed')
        self.manifest = read_json(manifest_path)
        manifest = self.manifest
        if (manifest.get('ok') is not True or manifest.get('accepted_for_training') is not True
                or manifest.get('protocol_status') != 'frozen_after_pilots'
                or manifest.get('split_disjointness_verified') is not True
                or manifest.get('pilots_excluded_from_evaluation') is not True
                or manifest.get('preprocessing_fitted') is not False
                or manifest.get('protocol_sha256') != protocol['m12_protocol_sha256']
                or manifest.get('feature_schema_sha256') != protocol['feature_schema_sha256']):
            raise ValueError('Unaccepted dataset or changed protocol/schema')
        sessions = manifest['sessions']
        for field in ('assignment_id', 'session_id', 'schedule_sha256', 'schedule_family', 'seed'):
            values = [row[field] for row in sessions]
            if len(values) != len(set(values)):
                raise ValueError('Duplicate dataset identity: ' + field)
        if {s['split'] for s in sessions} != {'pilot', 'train', 'validation', 'test'}:
            raise ValueError('Unexpected dataset splits')
        for row in sessions:
            if (not re.fullmatch(r'[a-z]+_[0-9]+', row['assignment_id'])
                    or not row['assignment_id'].startswith(row['split'] + '_')):
                raise ValueError('Invalid assignment/split identity')
        for split, expected in protocol['split_assignments'].items():
            if [r['assignment_id'] for r in self.sessions(split, allow_pilot=True)] != expected:
                raise ValueError('Changed split/session assignments')
            totals = {k: sum(r['prevalence'][k] for r in self.sessions(split, allow_pilot=True))
                      for k in ('positive', 'negative', 'included', 'ambiguous_excluded')}
            if any(manifest['splits'][split][k] != v for k, v in totals.items()):
                raise ValueError('Inconsistent split exclusion/support counts')

    def sessions(self, split, allow_pilot=False):
        if split not in ('train', 'validation', 'test') and not (allow_pilot and split == 'pilot'):
            raise ValueError('Pilot or unknown split is forbidden')
        return sorted((r for r in self.manifest['sessions'] if r['split'] == split),
                      key=lambda r: r['assignment_id'])

    def load_features(self, split):
        values, keys = [], []
        for session in self.sessions(split):
            folder = self.path / split / session['assignment_id'] / 'metadata_only'
            schema = read_json(folder / 'feature-schema.json')
            schema_hash = schema.pop('sha256')
            encoded = json.dumps(schema, sort_keys=True, separators=(',', ':')).encode()
            expected_schema = feature_schema(read_json(ROOT / 'experiments/phase2_protocol.json'))
            if (hashlib.sha256(encoded).hexdigest() != schema_hash
                    or schema_hash != self.protocol['feature_schema_sha256']
                    or dict(schema, sha256=schema_hash) != expected_schema):
                raise ValueError('Changed feature schema')
            path = folder / 'windows.csv'
            if digest(path) != session['features_sha256']:
                raise ValueError('Feature hash changed')
            matrix = read_features(path)
            expected = session['prevalence']
            if len(matrix) != expected['included'] + expected['ambiguous_excluded']:
                raise ValueError('Feature/support count mismatch')
            values.extend(matrix)
            keys.extend(dict(assignment_id=session['assignment_id'],
                             session_id=session['session_id'], window_id=i)
                        for i in range(len(matrix)))
        if not values:
            raise ValueError('Empty split')
        return Split(np.asarray(values, dtype=float), keys)

    def join_labels(self, split, features):
        joined, excluded = {}, {}
        expected_keys = {(key['assignment_id'], key['window_id']) for key in features.keys}
        if len(expected_keys) != len(features.keys):
            raise ValueError('Duplicate feature join identity')
        identities = {s['assignment_id']: s['session_id'] for s in self.sessions(split)}
        if any(identities.get(k['assignment_id']) != k['session_id'] for k in features.keys):
            raise ValueError('Mixed feature sessions')
        for session in self.sessions(split):
            assignment = session['assignment_id']
            path = self.path / split / assignment / 'events_private/labels.json'
            if digest(path) != session['labels_sha256']:
                raise ValueError('Label hash changed')
            rows = read_json(path)
            positive = negative = ambiguous = 0
            for row in rows:
                if (set(row) != {'window_id', 'label', 'ambiguous'}
                        or type(row['window_id']) is not int or row['window_id'] < 0
                        or type(row['ambiguous']) is not bool):
                    raise ValueError('Malformed private label')
                label = row['label']
                if ((row['ambiguous'] and label is not None)
                        or (not row['ambiguous'] and (type(label) is not int or label not in (0, 1)))):
                    raise ValueError('Contradictory or unexplained null label')
                key = (assignment, row['window_id'])
                if key in joined or key not in expected_keys:
                    raise ValueError('Duplicate or unmatched label join')
                joined[key] = label
                positive += label == 1
                negative += label == 0
                ambiguous += row['ambiguous']
            expected = session['prevalence']
            if (positive, negative, ambiguous, positive + negative) != tuple(
                    expected[k] for k in ('positive', 'negative', 'ambiguous_excluded', 'included')):
                raise ValueError('Inconsistent label exclusion/support counts')
            excluded[assignment] = ambiguous
        if set(joined) != expected_keys:
            raise ValueError('Missing feature/label join')
        labels = [joined[(k['assignment_id'], k['window_id'])] for k in features.keys]
        keep = np.asarray([value is not None for value in labels])
        return Split(features.matrix[keep], [k for k, include in zip(features.keys, keep) if include],
                     np.asarray([v for v in labels if v is not None], dtype=int), excluded)
