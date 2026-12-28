"""Audit a scheduled D3 recording for padding, slot timing and alert receipt."""
import argparse
import json
from pathlib import Path

import check_m16


def assess(folder):
    """Require both defense contracts on the same recorded run."""
    folder = Path(folder)
    report = check_m16.assess(folder, expected_mode='D3')
    report['milestone'] = 'M17'
    errors = report['errors']
    manifest = json.loads((folder / 'manifest.json').read_text(encoding='utf-8'))
    target = manifest.get('padding_target_bytes')
    if type(target) is not int or target <= 0:
        errors.append('Missing or invalid padding_target_bytes in manifest')
    receipts = check_m16.m10_evidence.rows(folder / 'receipts.jsonl')
    lines = (folder / 'device.log').read_text(encoding='utf-8').splitlines()
    attempts = check_m16.fields(lines, 'M07 publish_attempt ')
    sizes = [row.get('payload_bytes') for row in receipts if row.get('valid')]
    if not sizes or any(size != target for size in sizes):
        errors.append('Received MQTT payload sizes do not all equal the padding target')
    if not attempts or any(row.get('defense_mode') != 'D3'
                           or int(row['payload_bytes']) != target for row in attempts):
        errors.append('Device publish attempts do not all use D3 and the padding target')
    report['padding'] = {'target_bytes': target, 'received_messages': len(sizes),
                         'attempted_messages': len(attempts),
                         'received_payload_bytes': sorted(set(sizes), key=str)}
    report['ok'] = not errors
    return report


def main(argv=None):
    """Save m17-summary.json and return zero only when all checks pass."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', type=Path, required=True)
    args = parser.parse_args(argv)
    if not args.run.is_dir():
        parser.error('Choose an existing run folder')
    try:
        report = assess(args.run)
    except (OSError, ValueError, KeyError, TypeError, IndexError) as error:
        report = {'milestone': 'M17', 'ok': False, 'errors': [str(error) or repr(error)]}
    text = json.dumps(report, indent=2, allow_nan=False)
    (args.run / 'm17-summary.json').write_text(text, encoding='utf-8')
    print(text)
    return 0 if report['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
