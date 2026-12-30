"""Join frozen M21/M22 evidence and construct anonymous M23 comparisons."""
from copy import deepcopy

import m20_common as common
import m22_metrics as costs

MODES = ('B0', 'D1', 'D2', 'D3')
PROTOCOL = common.ROOT / 'experiments/m23_protocol.json'


def design():
    """Return the versioned comparison rules."""
    rules = common.read(PROTOCOL)
    if rules['revision'] != 'm23-comparison-v1' or rules['modes'] != list(MODES):
        raise ValueError('Unsupported M23 comparison rules')
    return rules


def validate_join(dataset, report, evaluation):
    """Validate complete identities and matched populations before aggregation."""
    entries, records = dataset['records'], report['records']
    if len(entries) != 32 or len(records) != 32 or set(evaluation['modes']) != set(MODES):
        raise ValueError('M23 requires the complete four-mode accepted dataset')
    index = {r['assignment_id']: r for r in entries}
    if (len(index) != 32 or len({r['session_id'] for r in entries}) != 32
            or len({r['assignment_id'] for r in records}) != 32
            or set(index) != {r['assignment_id'] for r in records}):
        raise ValueError('Duplicate or missing session identities')
    identity = ('assignment_id', 'block_id', 'mode', 'split', 'schedule_sha256',
                'session_id', 'accepted_manifest_sha256')
    for row in records:
        if any(row[k] != index[row['assignment_id']][k] for k in identity):
            raise ValueError('Cost/dataset identity mismatch')
        if (row['bandwidth']['start_s'], row['bandwidth']['end_s'],
                row['bandwidth']['duration_s'], row['bandwidth']['byte_layer']) != (15, 615, 600, 'IPv4 total length'):
            raise ValueError('Unexpected bandwidth scope')
        if not row['latency']['observations'] or row['reliability']['min_sampled_free_heap_bytes'] is None:
            raise ValueError('Missing required latency or heap measurement')
    costs.paired(records)  # Reject incomplete blocks and cross-schedule/split pairing.
    required = {'rule', 'logistic_count_timing', 'logistic_size', 'logistic_combined',
                'majority', 'schedule_position'}
    for mode in MODES:
        selected = [r for r in records if r['mode'] == mode]
        if any(sum(r['split'] == s for r in selected) != n
               for s, n in (('train', 4), ('validation', 2), ('test', 2))):
            raise ValueError('Wrong per-mode population')
        expected = {r['assignment_id'] for r in selected if r['split'] == 'test'}
        evaluation_mode = evaluation['modes'][mode]
        if (set(evaluation_mode['models']) != required
                or evaluation_mode['primary'] not in required):
            raise ValueError('Missing detector/reference or selected primary')
        for model in evaluation_mode['models'].values():
            if set(model['per_session']) != expected:
                raise ValueError('Held-out inference/cost session mismatch')


def compare(dataset, report, evaluation):
    """Return private keyed comparisons and a strictly anonymous public report."""
    validate_join(dataset, report, evaluation)
    records = sorted(deepcopy(report['records']), key=lambda r: r['assignment_id'])
    inference = {}
    for mode in MODES:
        source = evaluation['modes'][mode]
        inference[mode] = dict(primary=source['primary'], models={
            name: dict(pooled=deepcopy(row['pooled']),
                       held_out_sessions=[deepcopy(row['per_session'][k]) for k in sorted(row['per_session'])])
            for name, row in source['models'].items()},
            random_reference=deepcopy(source['random_reference']['pooled']))
    gain = {}
    base = inference['B0']['models'][inference['B0']['primary']]['pooled']
    for mode in MODES:
        selected = inference[mode]['models'][inference[mode]['primary']]['pooled']
        gain[mode] = {metric + '_reduction_pp': 100 * (base[metric] - selected[metric])
                      for metric in ('f1', 'balanced_accuracy')}
    populations = {}
    for scope in ('all', 'test'):
        subset = [r for r in records if scope == 'all' or r['split'] == 'test']
        pairs = costs.paired(subset)
        populations[scope] = costs.aggregate(subset, pairs)
        # Per-session values show variability without publishing identities.
        for mode in MODES:
            rows = [r for r in subset if r['mode'] == mode]
            populations[scope][mode]['session_values'] = [dict(
                ipv4_bytes=r['bandwidth']['primary']['ipv4_bytes'],
                overhead_percent=next(p['overhead_percent'] for p in pairs
                                      if p['assignment_id'] == r['assignment_id']),
                latency_median_ms=r['latency']['latency_ms']['median'],
                latency_p95_ms=r['latency']['latency_ms']['p95'],
                minimum_free_heap_bytes=r['reliability']['min_sampled_free_heap_bytes']) for r in rows]
    public = dict(revision=design()['revision'], scopes=design()['populations'],
                  inference=inference, privacy_gain=gain, costs=populations,
                  limitations=design()['limitations'])
    # Private report retains keyed joins; public report is constructed separately.
    joined = [dict(assignment_id=r['assignment_id'], mode=r['mode'], split=r['split'],
                   block_id=r['block_id'], session_id=r['session_id'],
                   schedule_sha256=r['schedule_sha256'], cost=r,
                   inference={name: row['per_session'][r['assignment_id']]
                              for name, row in evaluation['modes'][r['mode']]['models'].items()}
                   if r['split'] == 'test' else None) for r in records]
    return joined, public
