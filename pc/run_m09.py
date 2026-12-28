"""Record one real-sensor M09 hardware boot with a provisioned TLS broker.

The broker must already be running. Temporarily installs explicit alarm
thresholds, then restores the exact saved board configuration in cleanup.
Uses one hardware boot because the current TLS firmware is unreliable across
soft resets. Raw configuration backups and logs stay private under data/.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
import math
from pathlib import Path
import subprocess
import sys
import time

import serial

ROOT = Path(__file__).resolve().parents[1]
SOURCES = ('main.py', 'sensor_loop.py', 'telemetry.py', 'defense.py', 'mqtt_tls.py',
           'wifi.py', 'events.py', 'bmp280.py', 'experiment_workload.py')
DEFENSE_MODES = ('B0', 'D1', 'D2', 'D3')  # D3 combines padding and fixed slots.


def defense_options(mode='B0', padding_target_bytes=320):
    """Use the firmware's validation for PC-selected publication settings."""
    spec = importlib.util.spec_from_file_location('run_defense', ROOT / 'pico/defense.py')
    defense = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(defense)
    mode = defense.validate_mode(mode)
    target = (defense.validate_padding_target(padding_target_bytes)
              if defense.mode_uses_padding(mode) else None)
    return mode, target


class RunCancelled(RuntimeError):
    """An operator requested a stop; normal configuration cleanup still runs."""


def check_cancelled(stop_event):
    if stop_event is not None and stop_event.is_set():
        raise RunCancelled('Stopped by operator')


def remote(port, *args):
    result = subprocess.run([sys.executable, '-m', 'mpremote', 'connect', port, *args],
                            capture_output=True, text=True, timeout=40,
                            creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0)
    if result.returncode:
        raise RuntimeError('Board operation failed; check the port and provisioned files')
    return result.stdout.strip()


def capture(port, output, duration_s, stop_event=None, protocol=None, packet_capture=None, stress=None):
    """Capture a fresh hardware boot; stop after a whole sample span."""
    stream = serial.Serial(port, 115200, timeout=0.1, write_timeout=2)
    first, pending, last_minute = None, '', -1
    try:
        check_cancelled(stop_event)
        if packet_capture is not None:
            packet_capture.check_running()
        stream.write(b'\r\x03\x03')
        time.sleep(0.1)
        stream.write(b'\x01')
        stream.read_until(b'>')
        stream.write(b'import machine; machine.reset()\x04')
        stream.flush()
        deadline = time.monotonic() + duration_s + 120
        with (output / 'device.log').open('a', encoding='utf-8', newline='') as log:
            while time.monotonic() < deadline:
                check_cancelled(stop_event)
                if packet_capture is not None:
                    packet_capture.check_running()
                if protocol is not None and stream is not None:
                    protocol.service(stream)
                try:
                    if stream is None:
                        stream = serial.Serial(port, 115200, timeout=0.1, write_timeout=2)
                    chunk = stream.read(max(1, stream.in_waiting))
                except (serial.SerialException, OSError):
                    if stream is not None:
                        stream.close()
                    stream = None
                    if first is not None:
                        raise RuntimeError('Serial connection lost after sampling started')
                    time.sleep(0.1)  # Initial hardware-reset USB re-enumeration.
                    continue
                if not chunk:
                    continue
                text = chunk.decode('utf-8', errors='replace')
                log.write(text)
                log.flush()
                pending += text
                while '\n' in pending:
                    line, pending = pending.split('\n', 1)
                    if (packet_capture is not None and line.startswith('Pico IP:')
                            and line.split(':', 1)[1].strip() != packet_capture.config.pico_ip):
                        raise RuntimeError('Pico reported a different IP address than the capture filter')
                    if protocol is not None:
                        protocol.line(line)
                    if stress is not None:
                        stress.line(line)
                    fatal = ('Traceback', 'publish_callback=failed')
                    if stress is None:
                        fatal += ('publish_result=failed',)
                    if any(marker in line for marker in fatal):
                        raise RuntimeError('Device runtime error; inspect device.log')
                    if line.startswith('alarm_transition='):
                        print(line.strip(), flush=True)
                    if not line.startswith('elapsed_s='):
                        continue
                    elapsed = float(line.split()[0].split('=')[1])
                    if first is None:
                        first = elapsed
                        prompt = ('stored simulated schedule is running.' if protocol is not None else
                                  'warm sensor until LED ON, release to cool.')
                        print('Sampling started: ' + prompt, flush=True)
                    minute = int((elapsed - first) // 60)
                    if minute != last_minute:
                        last_minute = minute
                        print('Recorded {:.1f} seconds'.format(elapsed - first), flush=True)
                    # End between publication slots so their entire serial logs
                    # precede the controlled interrupt and receiver drain.
                    if elapsed - first >= duration_s and int(elapsed) % 5:
                        log.write('\nM09 capture_complete=true\n')
                        return
            raise TimeoutError('No complete sensor run before deadline')
    finally:
        try:
            if stream is not None:
                try:
                    stream.write(b'\r\x03\x03')
                finally:
                    stream.close()
        finally:
            if protocol is not None:
                protocol.close()


def provision(args, stop_event=None):
    """Back up config, verify deployed source hashes, and stage fixed thresholds."""
    output = args.output
    check_cancelled(stop_event)
    mode, target = defense_options(getattr(args, 'defense_mode', 'B0'),
                                   getattr(args, 'padding_target_bytes', 320))
    schedule_path = getattr(args, 'schedule', None)
    document = None
    if schedule_path is not None:
        from generate_schedule import load
        document = load(schedule_path)
        if (document['on_c'] != args.on_c or document['off_c'] != args.off_c
                or args.duration_s * 1000 < document['total_ms']):
            raise ValueError('M10 thresholds/duration do not match the stored schedule')
    download = output / 'config.download.private.py'
    remote(args.port, 'fs', 'cp', ':config.py', str(download))
    original_hash = remote(args.port, 'exec', 'import hashlib,binascii; print(binascii.hexlify('
                           'hashlib.sha256(open("config.py","rb").read()).digest()).decode())')
    if hashlib.sha256(download.read_bytes()).hexdigest() != original_hash:
        raise RuntimeError('Configuration backup hash mismatch; board configuration was not changed')
    download.replace(output / 'config.before.private.py')
    hashes = {}
    for name in SOURCES:
        check_cancelled(stop_event)
        expected = hashlib.sha256((ROOT / 'pico' / name).read_bytes()).hexdigest()
        actual = remote(args.port, 'exec', 'import hashlib,binascii; print(binascii.hexlify('
                        f'hashlib.sha256(open({name!r},"rb").read()).digest()).decode())')
        if expected != actual:
            raise RuntimeError('Deploy the current pico/ sources before running M09: ' + name)
        hashes[name] = expected
    # Validate fixed thresholds against the actual provisioned sensor bounds.
    check_cancelled(stop_event)
    environment = remote(args.port, 'exec', 'import config,sys; from events import validate_config; '
           'validate_config(config.SAMPLING_MS,config.FILTER_WINDOW,config.TEMP_MIN_C,'
           'config.TEMP_MAX_C,config.PRESSURE_MIN_PA,config.PRESSURE_MAX_PA,'
           f'{args.on_c!r},{args.off_c!r}); '
           'assert config.SAMPLING_MS==1000 and config.PUBLISH_MS==5000; '
           'assert config.PUBLISH_ENABLED and config.RECONNECT_ENABLED; '
           'assert config.TLS_VERIFY_REQUIRED is True; '
           'assert config.TLS_SERVER_HOSTNAME==config.MQTT_HOST; '
           'assert config.MQTT_QOS==0; '
           'assert getattr(config,"WATCHDOG_MS",None) is None; '
           'print(sys.implementation); '
           'print("TLS_VERIFY_REQUIRED=true hostname_matches=true qos=0 watchdog_ms=None"); '
           'print("time_source="+config.TIME_SOURCE)')
    (output / 'device-environment.txt').write_text(environment, encoding='utf-8')
    before = (output / 'config.before.private.py').read_text(encoding='utf-8-sig')
    staged = output / 'config.run.private.py'
    experiment_config = '\nEXPERIMENT_SCHEDULE_FILE = None\n'
    if document is not None:
        from m10_protocol import Protocol
        private = output / 'events_private'
        private.mkdir(exist_ok=True)
        data = Path(schedule_path).read_bytes()
        if len(data) > 65536:
            raise ValueError('M10 schedule exceeds the 64 KiB staging limit')
        saved = private / 'schedule.json'
        if saved.resolve() != Path(schedule_path).resolve():
            saved.write_bytes(data)
        digest = hashlib.sha256(data).hexdigest()
        name = 'm10_' + output.name + '_' + digest[:16] + '.json'
        remote(args.port, 'fs', 'cp', str(saved), ':' + name)
        args.m10_board_schedule = name
        actual = remote(args.port, 'exec', 'import hashlib,binascii; print(binascii.hexlify('
                        f'hashlib.sha256(open({name!r},"rb").read()).digest()).decode())')
        if actual != digest:
            raise RuntimeError('Deployed M10 schedule hash mismatch')
        environment = remote(args.port, 'exec', 'import config; '
                             'assert config.FILTER_WINDOW == 3; '
                             f'assert config.TEMP_MIN_C <= {document["low_c"]!r}; '
                             f'assert {document["high_c"]!r} <= config.TEMP_MAX_C; print("M10 bounds=ok")')
        experiment_config = f'\nEXPERIMENT_SCHEDULE_FILE = {name!r}\nEXPERIMENT_SCHEDULE_SHA256 = {digest!r}\n'
        args.m10_protocol = Protocol(output, document, digest)
    staged.write_text(before + f'\nALARM_THRESHOLD_C = {args.on_c!r}\n'
                      f'ALARM_CLEAR_C = {args.off_c!r}\n'
                      f'DEFENSE_MODE = {mode!r}\nPADDING_TARGET_BYTES = {target!r}\n'
                      + experiment_config, encoding='utf-8')
    manifest = {'deployed_sha256': hashes, 'on_c': args.on_c, 'off_c': args.off_c,
                'requested_duration_s': args.duration_s,
                'defense_mode': mode, 'padding_target_bytes': target,
                'base_revision': subprocess.check_output(['git', 'rev-parse', 'HEAD'],
                                                        cwd=ROOT, text=True).strip(),
                'started_utc': datetime.now(timezone.utc).isoformat()}
    manifest['event_origin'] = 'simulated' if document is not None else 'real-demo'
    if document is not None:
        manifest.update(schedule_sha256=digest, schedule_seed=document['seed'],
                        analysis_ms=document['analysis_ms'], warmup_ms=document['warmup_ms'])
    (output / 'manifest.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
    (output / 'device.log').write_text(
        f'M09 temporary=true real_sensor=true on_c={args.on_c} off_c={args.off_c} local_only=0\n',
        encoding='utf-8')
    check_cancelled(stop_event)
    remote(args.port, 'fs', 'cp', str(staged), ':config.py')


def record(args, stop_event=None):
    """Capture with a ready subscriber and restore configuration on every exit."""
    output = args.output
    subscriber = None
    packet_capture = getattr(args, 'packet_capture', None)
    try:
        if stop_event is None:
            provision(args)
        else:
            provision(args, stop_event)
        check_cancelled(stop_event)
        with (output / 'subscriber.log').open('w', encoding='utf-8') as log:
            stress = getattr(args, 'm16_stress', None)
            reconnect_options = ['--reconnect-max-delay-s', '2'] if stress is not None else []
            subscriber = subprocess.Popen(
                [sys.executable, '-u', str(ROOT / 'pc/subscribe_telemetry.py'),
                 '--config', str(args.config.resolve()), '--log', str(output / 'receipts.jsonl')]
                + reconnect_options,
                cwd=ROOT, stdout=log, stderr=log,
                creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0)
            for _ in range(100):
                check_cancelled(stop_event)
                if 'M07 subscriber_ready' in (output / 'subscriber.log').read_text(encoding='utf-8'):
                    break
                if subscriber.poll() is not None:
                    raise RuntimeError('Subscriber startup failed; inspect subscriber.log')
                time.sleep(0.1)
            else:
                raise TimeoutError('Subscriber not ready; start the provisioned broker first')
            if packet_capture is not None:
                packet_capture.start(lambda: check_cancelled(stop_event))
            protocol = getattr(args, 'm10_protocol', None)
            if stress is not None:
                if protocol is None or packet_capture is None:
                    raise ValueError('M16 stress requires the scheduled protocol and packet capture')
                capture(args.port, output, args.duration_s, stop_event, protocol, packet_capture, stress)
            elif packet_capture is not None:
                capture(args.port, output, args.duration_s, stop_event, protocol, packet_capture)
            elif protocol is not None:
                capture(args.port, output, args.duration_s, stop_event, protocol)
            elif stop_event is None:
                capture(args.port, output, args.duration_s)
            else:
                capture(args.port, output, args.duration_s, stop_event)
            if subscriber.poll() is not None:
                raise RuntimeError('Subscriber exited during capture; inspect subscriber.log')
            if packet_capture is not None:
                drain_deadline = time.monotonic() + 15
                while time.monotonic() < drain_deadline:
                    check_cancelled(stop_event)
                    packet_capture.check_running()
                    time.sleep(0.1)
            elif stop_event is None:
                time.sleep(15)  # Keep the receiver alive after the controlled interrupt.
            else:
                stop_event.wait(15)
                check_cancelled(stop_event)
            if packet_capture is not None:
                packet_capture.lifecycle['recording_complete'] = True
    finally:
        try:
            backup = output / 'config.before.private.py'
            if backup.exists():
                remote(args.port, 'fs', 'cp', str(backup), ':config.py')
                expected = hashlib.sha256(backup.read_bytes()).hexdigest()
                actual = remote(args.port, 'exec', 'import hashlib,binascii; print(binascii.hexlify('
                                'hashlib.sha256(open("config.py","rb").read()).digest()).decode())')
                if expected != actual:
                    raise RuntimeError('Cannot confirm exact configuration restoration; retain the backup')
                remote(args.port, 'exec', 'import config,machine; '
                       'machine.Pin(config.LED_PIN,machine.Pin.OUT).value(0)')
                with (output / 'device.log').open('a', encoding='utf-8') as log:
                    log.write('\nM09 restored_config=true led_commanded=off\n')
                board_schedule = getattr(args, 'm10_board_schedule', None)
                if board_schedule is not None:
                    remote(args.port, 'exec', 'import os; os.remove(' + repr(board_schedule) + ')')
        finally:
            try:
                try:
                    protocol = getattr(args, 'm10_protocol', None)
                    if protocol is not None:
                        protocol.close()
                finally:
                    if packet_capture is not None:
                        packet_capture.stop()
            finally:
                if subscriber is not None and subscriber.poll() is None:
                    subscriber.terminate()
                    try:
                        subscriber.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        subscriber.kill()
                        subscriber.wait(timeout=5)
                        raise


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', default='COM8')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--config', type=Path, default=ROOT / 'pc/config.local.json')
    parser.add_argument('--schedule', type=Path, help='Replay a stored M10 schedule (private)')
    parser.add_argument('--defense-mode', choices=DEFENSE_MODES, default='B0',
                        help='B0 baseline (default), D1 padding, D2 fixed slots, D3 both')
    parser.add_argument('--padding-target-bytes', type=int, default=320,
                        help='D1/D3 MQTT application payload size, bytes (default 320)')
    parser.add_argument('--on-c', type=float, required=True, help='Activation threshold, degrees C')
    parser.add_argument('--off-c', type=float, required=True, help='Clearing threshold, degrees C')
    parser.add_argument('--duration-s', type=int, default=632,
                        help='Real sample span, seconds; at least 610 (default 632)')
    args = parser.parse_args(argv)
    try:
        defense_options(args.defense_mode, args.padding_target_bytes)
    except ValueError as error:
        parser.error(str(error))
    args.output = args.output.resolve()
    if (not args.output.is_relative_to(ROOT / 'data') or args.duration_s < 610
            or not math.isfinite(args.on_c) or not math.isfinite(args.off_c)
            or not -40 < args.off_c < args.on_c < 85):
        parser.error('Use a new directory under data/, duration >=610 s, and -40 < OFF < ON < 85 C')
    args.output.mkdir(parents=True, exist_ok=False)
    try:
        record(args)
    except (OSError, RuntimeError, TimeoutError, ValueError, subprocess.SubprocessError,
            KeyboardInterrupt) as error:
        (args.output / 'run-error.txt').write_text(str(error), encoding='utf-8')
        print('M09 capture failed; inspect ' + str(args.output), file=sys.stderr)
        if args.schedule is not None:
            from m10_evidence import write_report
            write_report(args.output)
        return 1
    if args.schedule is not None:
        from m10_evidence import write_report
        report = write_report(args.output)
        print('M10 evidence audit: ' + ('PASS' if report['ok'] else 'FAIL; see events_private/m10-summary.json'))
        return 0 if report['ok'] else 1
    print('Capture saved. Record the independent LED observation, then run pc/check_m09.py.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
