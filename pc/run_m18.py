"""Collect source-matched B0-D3 integration runs sequentially on the provisioned bench."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path

import check_m18
from capture_tools import CaptureConfig
from experiment_control import ExperimentController, ExperimentSettings, ROOT
from m18_integration import MODES, ANALYSIS_S


def settings_from(reference, mode):
    """Use explicit endpoints from a previous capture, with the frozen M18 profile."""
    if mode not in MODES:
        raise ValueError('Unknown defense mode')
    lifecycle = json.loads((Path(reference) / 'pcaps/capture-lifecycle.json').read_text())
    return ExperimentSettings(workload_mode='m18-integration', defense_mode=mode,
        duration_s=ANALYSIS_S, capture_config=CaptureConfig(**lifecycle['config']))


def collect(reference, modes=MODES, network_record=None):
    """Keep every run, stop on a failed audit and preserve configuration cleanup."""
    if not modes or len(set(modes)) != len(modes):
        raise ValueError('Select distinct modes')
    settings = [settings_from(reference, mode) for mode in modes]
    for selected in settings:
        selected.validate()
    network = (json.loads(Path(network_record).read_text(encoding='utf-8-sig'))
               if network_record else None)
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S_%fZ')
    collection = ROOT / 'data/m18_collections' / (stamp + '.json')
    collection.parent.mkdir(parents=True, exist_ok=True)
    state = dict(schema_version=1, modes=list(modes), runs={}, status='collecting',
                 network_observation=network, gate3_passed=False)

    def save():
        collection.write_text(json.dumps(state, indent=2), encoding='utf-8')

    save()
    print('collection: ' + str(collection), flush=True)
    try:
        for selected in settings:
            mode = selected.defense_mode

            def notify(stage, message):
                if stage == 'output':
                    state['runs'][mode] = str(message)
                    save()
                    (Path(message) / 'integration-collection.json').write_text(
                        json.dumps(dict(collection=str(collection), mode=mode,
                                        network_observation=network), indent=2), encoding='utf-8')
                print(mode + ' ' + stage + ': ' + str(message), flush=True)

            controller = ExperimentController(selected, notify=notify)
            result = controller.run()
            if result['status'] != 'captured' or result.get('m18_ok') is not True:
                state.update(status='failed', failed_mode=mode)
                return state
        state['status'] = 'captured'
        if set(modes) == set(MODES):
            report = check_m18.assess(state['runs'])
            review_path = collection.with_name(collection.stem + '-acceptance.json')
            review_path.write_text(json.dumps(report, indent=2), encoding='utf-8')
            state.update(gate3_passed=report['gate3_passed'], acceptance=str(review_path))
            if not report['ok']:
                state['status'] = 'failed'
        return state
    finally:
        if state['status'] == 'collecting':
            state['status'] = 'interrupted'
        save()


def main(argv=None):
    """Start real hardware runs only when this command is explicitly invoked."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reference-run', type=Path, required=True)
    parser.add_argument('--modes', choices=MODES, nargs='+', default=list(MODES))
    parser.add_argument('--network-record', type=Path,
                        help='Optional saved adapter observation; this command does not change Windows settings')
    args = parser.parse_args(argv)
    state = collect(args.reference_run, args.modes, args.network_record)
    print(json.dumps(state, indent=2))
    return 0 if state['status'] == 'captured' else 1


if __name__ == '__main__':
    raise SystemExit(main())
