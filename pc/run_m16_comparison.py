"""Run the existing physical M16 workload with a labelled network comparison."""
import argparse
import json
from pathlib import Path

from capture_tools import CaptureConfig
import check_m16
from experiment_control import ExperimentController, ExperimentSettings


def settings_from(reference, workload):
    """Keep the reference capture endpoints and the existing M16 protocol."""
    reference = Path(reference)
    lifecycle = json.loads((reference / 'pcaps/capture-lifecycle.json').read_text(encoding='utf-8'))
    capture = CaptureConfig(**lifecycle['config'])
    if workload not in ('stress', 'healthy'):
        raise ValueError('Choose stress or healthy workload')
    return ExperimentSettings(workload_mode='m16-stress' if workload == 'stress' else 'scheduled',
                              defense_mode='D2', duration_s=420 if workload == 'stress' else 632,
                              capture_config=capture)


def main(argv=None):
    """Record a fresh physical run and save the comparison label privately."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reference-run', type=Path, required=True)
    parser.add_argument('--network-trial', type=Path, required=True)
    parser.add_argument('--workload', choices=('stress', 'healthy'), default='stress')
    args = parser.parse_args(argv)
    # Verify a concrete, saved network-settings record before touching hardware.
    trial = json.loads(args.network_trial.read_text(encoding='utf-8-sig'))
    if not trial.get('trial_value') or not trial.get('original_value'):
        parser.error('Network trial must record original_value and trial_value')
    settings = settings_from(args.reference_run, args.workload)

    def notify(stage, message):
        if stage == 'output':
            output = Path(message)
            (output / 'network-trial.json').write_text(json.dumps({
                'source_record': str(args.network_trial.resolve()), 'settings': trial,
                'workload': args.workload}, indent=2), encoding='utf-8')
            trial.setdefault('runs', []).append(str(output))
            args.network_trial.write_text(json.dumps(trial, indent=2), encoding='utf-8')
        print(stage + ': ' + str(message), flush=True)

    controller = ExperimentController(settings, notify=notify)
    result = controller.run()
    print(json.dumps({'output': str(controller.output), 'status': result['status'],
                      'stress_ok': result.get('m16_stress_ok'),
                      'capture_ok': result.get('m11_ok')}, indent=2))
    report = json.loads((controller.output / 'summary.json').read_text(encoding='utf-8'))
    if args.workload == 'healthy' and result['status'] == 'captured':
        report = check_m16.assess(controller.output)
        (controller.output / 'm16-summary.json').write_text(
            json.dumps(report, indent=2), encoding='utf-8')
        if result.get('m11_ok') is not True:
            return 1
    return 0 if result['status'] == 'captured' and report['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
