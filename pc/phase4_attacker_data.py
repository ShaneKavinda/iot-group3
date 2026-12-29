"""M21 derived-data boundary; no raw capture, broker or schedule file access."""
from collections import Counter
from pathlib import Path

import numpy as np

from attacker_data import FEATURE_COLUMNS, GROUPS, ROOT, Split, digest, read_json
from label_windows import prevalence
from make_windows import feature_schema, read_features

PROTOCOL = ROOT / 'experiments/m21_protocol.json'
MODES = ('B0', 'D1', 'D2', 'D3')
ACCESS_ROOT = ROOT / 'data/m21_test_access'


def load_protocol(path=PROTOCOL):
    """Accept only the prospective, versioned analysis design."""
    protocol = read_json(path)
    if protocol != read_json(PROTOCOL) or protocol['feature_groups'] != GROUPS:
        raise ValueError('Unsupported or changed M21 analysis protocol')
    return protocol


class Dataset:
    def __init__(self, path, protocol):
        self.path, self.protocol = Path(path).resolve(), protocol
        if not self.path.is_relative_to((ROOT / 'data').resolve()):
            raise ValueError('Use a private derived dataset under data/')
        accepted = read_json(ROOT / 'results/m20_summary.json')
        phase4 = read_json(ROOT / 'experiments/phase4_protocol.json')
        manifest_path = self.path / 'dataset-manifest.json'
        if (accepted.get('ok') is not True or accepted.get('milestone_complete') is not True
                or accepted['accepted_recordings'] != 32
                or digest(manifest_path) != accepted['dataset_manifest_sha256']
                or digest(manifest_path) != protocol['dataset_manifest_sha256']
                or digest(ROOT / 'experiments/phase4_protocol.json') != protocol['phase4_protocol_sha256']
                or accepted['protocol_sha256'] != protocol['phase4_protocol_sha256']
                or phase4['feature_schema'] != feature_schema(phase4['window_rules'])
                or phase4['feature_schema']['sha256'] != protocol['feature_schema_sha256']):
            raise ValueError('Dataset is not bound to accepted M20 evidence and schema')
        self.schema = phase4['feature_schema']
        self.manifest = read_json(manifest_path)
        manifest = self.manifest
        rows = manifest['records']
        if (manifest.get('accepted_for_evaluation') is not True or len(rows) != 32
                or manifest['protocol_sha256'] != protocol['phase4_protocol_sha256']
                or manifest['reservations_sha256'] != accepted['reservations_sha256']):
            raise ValueError('Invalid accepted dataset manifest')
        for field in ('assignment_id', 'session_id', 'features', 'labels'):
            if len({r[field] for r in rows}) != 32:
                raise ValueError('Duplicate dataset identity: ' + field)
        blocks = {}
        for row in rows:
            if (row['mode'] not in MODES or row['split'] not in ('train', 'validation', 'test')
                    or row['assignment_id'] != row['block_id'] + '_' + row['mode']
                    or row['feature_schema_sha256'] != protocol['feature_schema_sha256']):
                raise ValueError('Invalid mode, split or schema identity')
            base = Path(row['mode']) / row['split'] / row['assignment_id']
            if (Path(row['features']) != base / 'metadata_only/windows.csv'
                    or Path(row['labels']) != base / 'events_private/labels.json'):
                raise ValueError('Cross-mode or cross-split artifact path')
            blocks.setdefault(row['block_id'], []).append(row)
        if len(blocks) != 8 or len({b[0]['schedule_sha256'] for b in blocks.values()}) != 8:
            raise ValueError('Independent schedule blocks required')
        for block in blocks.values():
            if (Counter(r['mode'] for r in block) != Counter(MODES)
                    or len({(r['split'], r['schedule_sha256']) for r in block}) != 1):
                raise ValueError('Paired block or schedule leaks across splits')
        for mode in MODES:
            if Counter(r['split'] for r in rows if r['mode'] == mode) != Counter(train=4, validation=2, test=2):
                raise ValueError('Changed independent split counts')

    def artifact(self, relative):
        path = (self.path / relative).resolve()
        if not path.is_relative_to(self.path):
            raise ValueError('Artifact path escapes dataset')
        return path

    def sessions(self, mode, split):
        if mode not in MODES or split not in ('train', 'validation', 'test'):
            raise ValueError('Unknown mode or split; pilots are forbidden')
        return sorted((r for r in self.manifest['records'] if r['mode'] == mode and r['split'] == split),
                      key=lambda r: r['assignment_id'])

    def load_features(self, mode, split):
        values, keys = [], []
        for session in self.sessions(mode, split):
            path = self.artifact(session['features'])
            if (digest(path) != session['features_sha256']
                    or read_json(path.parent / 'feature-schema.json') != self.schema):
                raise ValueError('Feature hash or whitelist/schema changed')
            matrix = read_features(path)
            if len(matrix) != self.protocol['windows_per_session']:
                raise ValueError('Changed frozen window count')
            values.extend(matrix)
            keys.extend(dict(assignment_id=session['assignment_id'], session_id=session['session_id'], window_id=i)
                        for i in range(len(matrix)))
        return Split(np.asarray(values, dtype=float), keys)

    def authorize_test(self, marker):
        if marker is None:
            raise ValueError('Test labels require committed predictions and an access record')
        marker = Path(marker).resolve()
        entry = read_json(marker)
        ledger = ACCESS_ROOT / (self.protocol['dataset_manifest_sha256'] + '.json')
        if entry != read_json(ledger) or entry['binding']['run'] != str(marker.parent):
            raise ValueError('Test-label access ledger differs from this run')
        for key, name in (('lock_sha256', 'lock.json'), ('predictions_sha256', 'test-predictions.json'),
                          ('prediction_commit_sha256', 'prediction-commit.json')):
            if entry['binding'][key] != digest(marker.parent / name):
                raise ValueError('Test-label access artifacts changed')

    def join_labels(self, mode, split, features, *, test_access=None):
        if split == 'test':
            self.authorize_test(test_access)
        expected = [dict(assignment_id=r['assignment_id'], session_id=r['session_id'], window_id=i)
                    for r in self.sessions(mode, split) for i in range(self.protocol['windows_per_session'])]
        if features.keys != expected or len(features.matrix) != len(expected):
            raise ValueError('Mixed modes, sessions, reordered or incomplete feature join')
        labels, excluded = [], {}
        for session in self.sessions(mode, split):
            path = self.artifact(session['labels'])
            if digest(path) != session['labels_sha256']:
                raise ValueError('Label hash changed')
            rows = read_json(path)
            if len(rows) != self.protocol['windows_per_session']:
                raise ValueError('Missing labels')
            for i, row in enumerate(rows):
                if (set(row) != {'window_id', 'label', 'ambiguous'}
                        or type(row['window_id']) is not int or row['window_id'] != i
                        or type(row['ambiguous']) is not bool
                        or (row['ambiguous'] and row['label'] is not None)
                        or (not row['ambiguous'] and (type(row['label']) is not int or row['label'] not in (0, 1)))):
                    raise ValueError('Malformed or contradictory private label')
            if prevalence(rows) != session['prevalence']:
                raise ValueError('Label prevalence/exclusion count changed')
            excluded[session['assignment_id']] = sum(r['ambiguous'] for r in rows)
            labels.extend(r['label'] for r in rows)
        keep = np.asarray([v is not None for v in labels])
        return Split(features.matrix[keep], [k for k, include in zip(expected, keep) if include],
                     np.asarray([v for v in labels if v is not None], dtype=int), excluded)
