"""Initialize and resume the frozen M20 collection, one block at a time by default."""
import argparse
from contextlib import contextmanager
import os
from pathlib import Path
import subprocess
import sys

from experiment_control import ExperimentController
from run_m09 import remote
import m20_common as common


def initialize(path, reference, adapter, ap, channel, location):
    path = common.private_path(path)
    if path.exists():
        raise ValueError('State already exists; use collect/status, never reinitialize it')
    if any(not str(value).strip() for value in (adapter, ap, channel, location)):
        raise ValueError('Supply adapter, AP identifier, channel and bench location')
    protocol, reservation, reserved_path = common.frozen()
    capture = common.read(Path(reference) / 'pcaps/capture-lifecycle.json')['config']
    rows = [dict(row, status='pending', attempts=[]) for row in reservation['assignments']]
    state = dict(schema_version=1, purpose='m20-final', protocol_sha256=common.sha(common.PROTOCOL),
        reservations_sha256=common.sha(reserved_path), template_sha256=common.sha(common.TEMPLATE),
        capture_config=capture, network_context=dict(adapter=adapter, ap=ap, channel=channel, location=location),
        assignments=rows)
    settings = common.settings_for(protocol, state, rows[0], reserved_path)
    settings.validate()
    if common.pilots.source_hashes() != protocol['source_sha256']:
        raise ValueError('Current firmware differs from frozen M19 sources')
    state['configuration_checksums'] = common.config_hashes(settings)
    path.parent.mkdir(parents=True, exist_ok=True)
    common.store(path, state)
    return state


@contextmanager
def locked(path):
    lock = Path(path).with_suffix('.lock')
    try:
        stream = lock.open('x', encoding='utf-8')
    except FileExistsError:
        raise ValueError('State is locked; confirm the previous collector has stopped before removing its .lock file')
    try:
        with stream:
            stream.write(str(os.getpid()))
        yield
    finally:
        lock.unlink()


def observe(state, output):
    context = state['network_context']
    script = Path(__file__).with_name('record_m20_network.ps1')
    command = ['powershell', '-NoProfile', '-File', str(script), '-Output', str(output),
        '-AdapterName', context['adapter'], '-Ap', context['ap'], '-Channel', context['channel'],
        '-Location', context['location']]
    result = subprocess.run(command, capture_output=True, text=True, timeout=30,
                            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    if result.returncode:
        raise RuntimeError('Network observation failed; verify Windows read permissions, adapter and No SMPS')


def collect(path, all_blocks=False, retry=False, reason=None):
    path = common.private_path(path)
    with locked(path):
        state, protocol, reserved_path = common.load_state(path)
        rows = state['assignments']
        pending = [row for row in rows if row['status'] != 'accepted']
        if not pending:
            return state
        first_block = pending[0]['block_id']
        sessions = {attempt['session_id'] for row in rows for attempt in row['attempts'] if attempt.get('session_id')}
        for row in pending:
            if not all_blocks and row['block_id'] != first_block:
                break
            previous = row['attempts'][-1] if row['attempts'] else None
            if previous and (not retry or not reason or not reason.strip()):
                raise ValueError('First unfinished assignment has an earlier attempt; use --retry --reason TEXT after reviewing it')
            if previous and previous['status'] == 'running':
                previous.update(status='interrupted', error='Previous process stopped without finalizing; explicit retry requested')
                previous['evidence_sha256'] = common.failure_evidence(previous)
            settings = common.settings_for(protocol, state, row, reserved_path)
            settings.validate()
            if (common.pilots.source_hashes() != protocol['source_sha256']
                    or common.config_hashes(settings) != state['configuration_checksums']):
                raise ValueError('Frozen firmware or initial configuration checksums changed')
            directory = path.parent / 'attempts' / row['assignment_id'] / ('attempt_{:03d}'.format(len(row['attempts']) + 1))
            directory.mkdir(parents=True, exist_ok=False)
            attempt = dict(number=len(row['attempts']) + 1, status='running', retry_reason=reason if previous else None,
                           directory=str(directory), run_directory=None)
            row['attempts'].append(attempt)
            row['status'] = 'running'
            common.store(path, state)
            try:
                before, after = directory / 'network-before.json', directory / 'network-after.json'
                observe(state, before)
                version_text = remote(settings.port, 'exec', 'import mqtt_tls; mqtt_tls.report_versions()')
                versions = dict(python=sys.version, observed_device_output=version_text)
                for line in version_text.splitlines():
                    if line.startswith('M04 ') and '=' in line:
                        key, _, value = line[4:].partition('=')
                        versions[{'firmware': 'firmware', 'umqtt_simple': 'mqtt_client', 'mbedtls': 'tls_library'}.get(key, key)] = value.strip()
                if not all(versions.get(key) and versions[key] != 'unknown'
                           for key in ('firmware', 'mqtt_client', 'tls_library')):
                    raise ValueError('Incomplete device version observation')
                common.store(directory / 'versions.json', versions)

                def notify(stage, message):
                    if stage == 'output':
                        attempt['run_directory'] = str(message)
                        common.store(path, state)
                        common.store(Path(message) / 'm20-assignment.json',
                                     dict(assignment_id=row['assignment_id'], split=row['split'], attempt=attempt['number']))
                    print('{} {}: {}'.format(row['assignment_id'], stage, message), flush=True)

                controller = ExperimentController(settings, notify=notify)
                result = controller.run()
                if result['status'] != 'captured' or result.get('m11_ok') is not True:
                    raise ValueError('Recording/capture failed; retain run logs and review before retry')
                observe(state, after)
                if common.config_hashes(settings) != state['configuration_checksums']:
                    raise ValueError('Configuration changed during recording')
                checked = common.review(protocol, row, controller.output, directory / 'review')
                attempt['session_id'] = checked['session_id']
                if checked['session_id'] in sessions:
                    raise ValueError('Device session ID reused')
                manifest = common.manifest_for(protocol, row, controller.output, state, before, after, checked)
                accepted = directory / 'accepted-manifest.json'
                common.store(accepted, manifest)
                attempt.update(status='accepted', manifest=str(accepted), manifest_sha256=common.sha(accepted))
                row['status'] = 'accepted'
                sessions.add(checked['session_id'])
            except BaseException as error:
                attempt.update(status='interrupted' if isinstance(error, KeyboardInterrupt) else 'rejected', error=str(error))
                attempt['evidence_sha256'] = common.failure_evidence(attempt)
                row['status'] = attempt['status']
                common.store(path, state)
                raise
            common.store(path, state)
        return state


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    init = commands.add_parser('init', help='Create progress state without touching the board')
    init.add_argument('--state', type=Path, required=True)
    init.add_argument('--reference-run', type=Path, required=True)
    init.add_argument('--adapter', default='Wi-Fi')
    for key in ('ap', 'channel', 'location'):
        init.add_argument('--' + key, required=True, help='Operator-reported bench context')
    run = commands.add_parser('collect', help='Collect the first unfinished block')
    run.add_argument('--state', type=Path, required=True)
    run.add_argument('--all', action='store_true', help='Continue through all remaining blocks')
    run.add_argument('--retry', action='store_true')
    run.add_argument('--reason', help='Required operator review/retry explanation')
    status = commands.add_parser('status')
    status.add_argument('--state', type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == 'init':
            state = initialize(args.state, args.reference_run, args.adapter, args.ap, args.channel, args.location)
        elif args.command == 'collect':
            state = collect(args.state, args.all, args.retry, args.reason)
        else:
            state, _, _ = common.load_state(args.state)
        counts = {key: sum(row['status'] == key for row in state['assignments']) for key in
                  ('pending', 'running', 'accepted', 'rejected', 'interrupted')}
        print(counts)
        print('State: ' + str(args.state))
        return 0
    except (OSError, ValueError, RuntimeError, KeyError, TypeError, subprocess.SubprocessError) as error:
        print('M20 collection stopped: ' + str(error))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
