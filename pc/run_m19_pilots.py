"""Collect two scheduled B0-D3 pilot blocks; never freeze the final protocol."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import random
import secrets

import check_m16
import check_m17
from capture_tools import CaptureConfig
from experiment_control import ExperimentController, ExperimentSettings, ROOT
from generate_schedule import generate, load, save
from m15_evidence import audit_run
from run_m09 import SOURCES, DEFENSE_MODES


def source_hashes():
    """Record the exact deployed application revision, including local edits."""
    return {name: hashlib.sha256((ROOT / 'pico' / name).read_bytes()).hexdigest() for name in SOURCES}


def known_seeds():
    """Find seeds already recorded in experiment schedules or reserved pilot plans."""
    used = set()
    for path in (ROOT / 'data/experiments').glob('*/events_private/schedule.json'):
        used.add(load(path)['seed'])
    for path in (ROOT / 'data/m19_pilots').glob('*/pilot-plan.json'):
        plan = json.loads(path.read_text(encoding='utf-8'))
        used.update(row['seed'] for row in plan['assignments'])
    return used


def prepare(reference, seeds=None, order_seed=None, port='COM8'):
    """Save both schedules and all eight assignments before hardware is touched."""
    used = known_seeds()
    if seeds is None:
        seeds = []
        while len(seeds) < 2:
            value = secrets.randbits(32)
            if value not in used and value not in seeds:
                seeds.append(value)
    if (len(seeds) != 2 or len(set(seeds)) != 2
            or any(type(seed) is not int or not 0 <= seed <= 4294967295 or seed in used for seed in seeds)):
        raise ValueError('Choose two distinct, unused uint32 event seeds')
    order_seed = secrets.randbits(32) if order_seed is None else order_seed
    if type(order_seed) is not int or not 0 <= order_seed <= 4294967295:
        raise ValueError('Order seed must be a uint32 integer')
    lifecycle = json.loads((Path(reference) / 'pcaps/capture-lifecycle.json').read_text(encoding='utf-8'))
    capture = CaptureConfig(**lifecycle['config'])
    capture.validate()
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S_%fZ')
    directory = ROOT / 'data/m19_pilots' / stamp
    directory.mkdir(parents=True, exist_ok=False)
    plan = dict(schema_version=1, purpose='m19-pilots', status='planned',
        excluded_from_final_evaluation=True, protocol_frozen=False,
        order_seed=order_seed, capture_config=lifecycle['config'], source_sha256=source_hashes(),
        settings=dict(port=port, workload_mode='scheduled', duration_s=600, episodes=15,
                      on_c=22.5, off_c=22.0, padding_target_bytes=320), assignments=[])
    rng = random.Random(order_seed)
    for block, seed in enumerate(seeds, 1):
        name = 'pilot_{:02d}.json'.format(block)
        digest = save(generate(seed), directory / name)
        order = list(DEFENSE_MODES)
        rng.shuffle(order)
        for mode in order:
            plan['assignments'].append(dict(block=block, mode=mode, seed=seed,
                schedule_file=name, schedule_sha256=digest, status='planned', run_directory=None))
    path = directory / 'pilot-plan.json'
    path.write_text(json.dumps(plan, indent=2) + '\n', encoding='utf-8')
    return path


def settings_for(plan, assignment, plan_path):
    """Replay the saved block schedule through the normal scheduled workflow."""
    schedule = (plan_path.parent / assignment['schedule_file']).resolve()
    if not schedule.is_relative_to(plan_path.parent.resolve()):
        raise ValueError('Schedule must be inside the pilot plan directory')
    document = load(schedule)
    if (hashlib.sha256(schedule.read_bytes()).hexdigest() != assignment['schedule_sha256']
            or document['seed'] != assignment['seed']):
        raise ValueError('Saved pilot schedule or seed changed')
    return ExperimentSettings(**plan['settings'], defense_mode=assignment['mode'],
        schedule_file=schedule, capture_config=CaptureConfig(**plan['capture_config']))


def review(folder, mode, plan, assignment):
    """Require existing capture/delivery checks and the planned source/schedule hashes."""
    common = json.loads((folder / 'summary.json').read_text(encoding='utf-8'))
    manifest = json.loads((folder / 'manifest.json').read_text(encoding='utf-8'))
    if not common['ok']:
        raise ValueError('M10 audit: ' + '; '.join(common['errors']))
    if (manifest['deployed_sha256'] != plan['source_sha256']
            or manifest['schedule_sha256'] != assignment['schedule_sha256']
            or manifest['defense_mode'] != mode):
        raise ValueError('Recorded sources, mode or schedule differ from the pilot plan')
    quality = json.loads((folder / 'pcaps/quality-report.json').read_text(encoding='utf-8'))
    if quality['ok'] is not True:
        raise ValueError('M11 capture audit failed')
    for name, key in (('pcaps/traffic.pcapng', 'capture_sha256'),
                      ('metadata_only/packets.csv', 'metadata_sha256')):
        if hashlib.sha256((folder / name).read_bytes()).hexdigest() != quality.get(key):
            raise ValueError('Capture/metadata hash mismatch')
    if mode in ('B0', 'D1'):
        contract = audit_run(folder, mode, 320)
    else:
        contract = check_m16.assess(folder) if mode == 'D2' else check_m17.assess(folder)
        if not contract['ok']:
            raise ValueError('Defense contract: ' + '; '.join(contract['errors']))
    report = dict(ok=True, session_id=common['session_id'], defense_contract=contract,
                  pilot_review_pending=True, protocol_frozen=False)
    (folder / 'pilot-collection-check.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    return report


def collect(plan_path):
    """Run sequentially; keep failed attempts and existing controller cleanup."""
    path = Path(plan_path).resolve()
    if not path.is_relative_to((ROOT / 'data/m19_pilots').resolve()):
        raise ValueError('Pilot plans must stay under data/m19_pilots/')
    plan = json.loads(path.read_text(encoding='utf-8'))
    if (plan.get('purpose') != 'm19-pilots' or plan.get('status') != 'planned'
            or plan.get('excluded_from_final_evaluation') is not True):
        raise ValueError('Choose an unstarted pilot plan; existing attempts are never overwritten')
    rows = plan['assignments']
    if (len(rows) != 8 or any(sorted(row['mode'] for row in rows if row['block'] == block)
                            != sorted(DEFENSE_MODES) for block in (1, 2))):
        raise ValueError('Plan must contain each mode once in each of two blocks')
    if (any(row['status'] != 'planned' or row['run_directory'] is not None for row in rows)
            or any(len({(row['seed'], row['schedule_file'], row['schedule_sha256'])
                        for row in rows if row['block'] == block}) != 1 for block in (1, 2))
            or len({row['seed'] for row in rows}) != 2):
        raise ValueError('Require two distinct, paired schedules and unstarted assignments')
    selected = [settings_for(plan, row, path) for row in rows]
    for settings in selected:
        settings.validate()

    def persist():
        temporary = path.with_suffix('.tmp')
        temporary.write_text(json.dumps(plan, indent=2) + '\n', encoding='utf-8')
        temporary.replace(path)

    sessions = set()
    plan['status'] = 'collecting'
    persist()
    try:
        for row, settings in zip(rows, selected):
            if source_hashes() != plan['source_sha256']:
                raise ValueError('Firmware changed after planning; retain this plan and create a new one')
            row['status'] = 'running'
            persist()

            def notify(stage, message):
                if stage == 'output':
                    row['run_directory'] = str(message)
                    persist()
                    (Path(message) / 'pilot-assignment.json').write_text(json.dumps(dict(
                        plan=str(path), assignment={key: row[key] for key in
                            ('block', 'mode', 'seed', 'schedule_sha256')},
                        split='pilot', excluded_from_final_evaluation=True),
                        indent=2), encoding='utf-8')
                print('pilot {} {} {}: {}'.format(row['block'], row['mode'], stage, message), flush=True)

            controller = ExperimentController(settings, notify=notify)
            result = controller.run()
            if result['status'] != 'captured' or result.get('m11_ok') is not True:
                raise ValueError('Recording or capture failed; see retained run logs')
            checked = review(controller.output, row['mode'], plan, row)
            if checked['session_id'] in sessions:
                raise ValueError('Device session ID reused across pilot recordings')
            sessions.add(checked['session_id'])
            row.update(status='collected', session_id=checked['session_id'])
            persist()
        plan['status'] = 'collected'
        plan['pilot_review_pending'] = True
    except Exception as error:
        plan.update(status='failed', error=str(error))
        if 'row' in locals() and row['status'] == 'running':
            row.update(status='failed', error=str(error))
    finally:
        if plan['status'] == 'collecting':
            plan['status'] = 'interrupted'
            if 'row' in locals() and row['status'] == 'running':
                row['status'] = 'interrupted'
        persist()
    return plan


def main(argv=None):
    """Prepare/review a plan, or explicitly invoke its physical collection."""
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--reference-run', type=Path, help='Reuse this run\'s explicit capture endpoints/interface')
    source.add_argument('--plan', type=Path, help='Collect an existing unstarted pilot-plan.json')
    parser.add_argument('--plan-only', action='store_true', help='Save the plan without touching hardware')
    parser.add_argument('--seeds', type=int, nargs=2, help='Two unused event seeds; otherwise chosen automatically')
    parser.add_argument('--order-seed', type=int, help='Reproducible mode-order seed; otherwise chosen automatically')
    parser.add_argument('--port', default='COM8')
    args = parser.parse_args(argv)
    if args.plan and (args.plan_only or args.seeds is not None or args.order_seed is not None or args.port != 'COM8'):
        parser.error('An existing plan owns its settings; use --plan alone')
    try:
        path = args.plan or prepare(args.reference_run, args.seeds, args.order_seed, args.port)
        print('Pilot plan: ' + str(path), flush=True)
        if args.plan_only:
            return 0
        result = collect(path)
        print('Collection status: ' + result['status'], flush=True)
        return 0 if result['status'] == 'collected' else 1
    except (OSError, ValueError, KeyError, TypeError) as error:
        print('Pilot collection failed: ' + str(error), flush=True)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
