"""Combine independently audited healthy and stress recordings for M16 sign-off."""
import argparse
import hashlib
import json
from pathlib import Path

import check_m16
import check_m16_stress


def assess(healthy, stress):
    """Require both recordings and consistent core publisher/processing sources."""
    healthy, stress = Path(healthy), Path(stress)
    report = dict(milestone='M16', ok=False, milestone_complete=False, errors=[],
                  healthy_run=str(healthy), stress_run=str(stress),
                  scope='Physical Pico/network runs with simulated alarm inputs; logged LED commands')
    try:
        normal = check_m16.assess(healthy)
        faults = check_m16_stress.assess(stress)
        report.update(healthy=normal, stress=faults)
        if normal['ok'] is not True or faults['ok'] is not True:
            raise ValueError('Both healthy and stress recording audits must pass')
        quality = json.loads((healthy / 'pcaps/quality-report.json').read_text())
        for name, key in (('pcaps/traffic.pcapng', 'capture_sha256'),
                          ('metadata_only/packets.csv', 'metadata_sha256')):
            if hashlib.sha256((healthy / name).read_bytes()).hexdigest() != quality.get(key):
                raise ValueError('Healthy capture/metadata hash does not match its quality report')
        sources = [json.loads((folder / 'manifest.json').read_text())['deployed_sha256']
                   for folder in (healthy, stress)]
        for name in ('telemetry.py', 'defense.py', 'events.py'):
            if len(sources[0].get(name, '')) != 64 or sources[0][name] != sources[1].get(name):
                raise ValueError('Healthy and stress publisher/defense/processing source hashes differ: ' + name)
        report.update(ok=True, milestone_complete=True,
            limitations=['Scheduled temperatures and loop stall are injected; board, sensor reads and network are real.',
                         'Tick rollover and arbitrary socket-timeout duration remain host-test coverage, '
                         'not newly claimed physical observations.',
                         'Sampled heap does not measure transient allocation peaks or long-term reliability.'])
    except (OSError, ValueError, KeyError, TypeError, IndexError) as error:
        report['errors'].append(str(error))
    return report


def main(argv=None):
    """Write a reviewable completion report; never change milestone markdown."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--healthy-run', type=Path, required=True)
    parser.add_argument('--stress-run', type=Path, required=True)
    parser.add_argument('--output', type=Path, default=Path('results/m16_acceptance.json'))
    args = parser.parse_args(argv)
    report = assess(args.healthy_run, args.stress_run)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(report, indent=2))
    return 0 if report['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
