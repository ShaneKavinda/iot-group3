"""Gate 3: require accepted, source-matched integration recordings in B0-D3."""
import argparse
import hashlib
import json
from pathlib import Path

import check_m18_run
from m18_integration import MODES
from run_m09 import SOURCES


def assess(runs):
    """Never promote host simulations or missing mode evidence to Gate 3."""
    result = dict(milestone='M18', ok=False, milestone_complete=False, gate3_passed=False,
                  errors=[], modes={}, scope='Physical recordings required; scheduled alarm inputs are simulated')
    if set(runs) != set(MODES):
        result['errors'].append('Exactly one B0, D1, D2 and D3 recording is required')
        return result
    manifests, sessions, contracts, targets = [], [], [], []
    for mode in MODES:
        folder = Path(runs[mode])
        report = check_m18_run.assess(folder)
        result['modes'][mode] = dict(run_directory=str(folder), audit=report)
        if not report['ok'] or report.get('defense_mode') != mode:
            result['errors'].append(mode + ': ' + '; '.join(report['errors'] or ['Wrong recorded mode']))
            continue
        try:
            manifest = json.loads((folder / 'manifest.json').read_text())
            for name in SOURCES:
                digest = manifest['deployed_sha256'][name]
                if not isinstance(digest, str) or len(digest) != 64 or len(bytes.fromhex(digest)) != 32:
                    raise ValueError('Missing or invalid deployed source hash: ' + name)
            manifests.append(manifest)
            sessions.append(report['session_id'])
            contracts.append(report['publication_contract'])
            if mode in ('D1', 'D3'):
                targets.append(report['padding_target_bytes'])
            result['modes'][mode]['evidence_sha256'] = {
                name: hashlib.sha256((folder / name).read_bytes()).hexdigest()
                for name in ('manifest.json', 'device.log', 'receipts.jsonl', 'pcaps/traffic.pcapng',
                             'events_private/schedule.json', 'events_private/sync.jsonl',
                             'events_private/device-private.jsonl', 'events_private/host-clock.json',
                             'events_private/m16-host-actions.jsonl')}
        except (OSError, ValueError, KeyError, TypeError) as error:
            result['errors'].append(mode + ': ' + str(error))
    if len(manifests) == 4:
        if len(set(sessions)) != 4:
            result['errors'].append('Modes must use four distinct device sessions')
        if any(contract != contracts[0] for contract in contracts):
            result['errors'].append('Topic/QoS differ across modes')
        if len(set(targets)) != 1:
            result['errors'].append('D1 and D3 padding targets differ')
        for name in SOURCES:
            if len({manifest['deployed_sha256'][name] for manifest in manifests}) != 1:
                result['errors'].append('Deployed application revisions differ: ' + name)
        if len({manifest['schedule_sha256'] for manifest in manifests}) != 1:
            result['errors'].append('Integration schedules differ across modes')
    result['ok'] = result['milestone_complete'] = result['gate3_passed'] = not result['errors']
    result['limitations'] = ['LED commands are verified from logs; no independent visual observation is inferred.',
                            'Sampled heap excludes transient allocation peaks; no long-term reliability claim.',
                            'Document network/driver settings separately; passing traces do not isolate transport causes.']
    return result


def main(argv=None):
    """Save the four-mode integration review without changing the tracker."""
    parser = argparse.ArgumentParser(description=__doc__)
    for mode in MODES:
        parser.add_argument('--' + mode.lower() + '-run', type=Path, required=True)
    parser.add_argument('--output', type=Path, default=Path('results/m18_summary.json'))
    args = parser.parse_args(argv)
    report = assess({mode: getattr(args, mode.lower() + '_run') for mode in MODES})
    text = json.dumps(report, indent=2, allow_nan=False)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(text + '\n', encoding='utf-8')
    print(text)
    return 0 if report['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
