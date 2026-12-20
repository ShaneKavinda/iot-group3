"""Run an explicit Pico Wi-Fi or watchdog fault check with a live TLS subscriber.

Requires an already running lab broker and provisioned board. Writes private
serial/receipt logs under data/. Does not provision credentials or change config.
"""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
import sys
import time
import serial

from reconcile_m08 import parse_device_log, parse_receipts, reconcile

ROOT = Path(__file__).resolve().parents[1]


def start_device(port, case):
    stream = serial.Serial(port, baudrate=115200, timeout=0.2, write_timeout=2)
    try:
        stream.write(b'\r\x03\x03')  # Interrupt, then enter raw REPL without a hard reset.
        time.sleep(0.2)
        stream.write(b'\x01')
        stream.read_until(b'>')
        stream.write(b'\x04')  # Clean module state; raw soft reset skips main.py.
        time.sleep(0.5)
        stream.read_until(b'>')
        source = (f'import config\nconfig.M08_RECOVERY_CASE={case!r}\n'.encode()
                  + (ROOT / 'pico/m08_recovery_check.py').read_bytes())
        # Standard MicroPython raw REPL; pace USB writes on the RP2040.
        for offset in range(0, len(source), 128):
            stream.write(source[offset:offset + 128])
            time.sleep(0.01)
        stream.write(b'\x04')
        if stream.read_until(b'OK')[-2:] != b'OK':
            raise RuntimeError('Pico did not acknowledge raw REPL code')
        return stream
    except Exception:
        stream.close()
        raise


def capture(port, case, output, timeout):
    stream = start_device(port, case)
    deadline = time.monotonic() + timeout
    text = ''
    timeline = []

    def note(event):
        if not any(row['event'] == event for row in timeline):
            timeline.append({'event': event, 'monotonic_s': time.monotonic(),
                             'utc': datetime.now(timezone.utc).isoformat()})
            (output / 'timeline.json').write_text(json.dumps(timeline, indent=2))

    with (output / 'device.log').open('wb') as log:
        try:
            while time.monotonic() < deadline:
                try:
                    if stream is None:
                        stream = serial.Serial(port, 115200, timeout=0.2, write_timeout=2)
                    chunk = stream.read(max(1, stream.in_waiting))
                except (serial.SerialException, OSError):
                    if stream is not None:
                        stream.close()
                    stream = None
                    time.sleep(0.2)  # USB may disappear and re-enumerate after WDT.
                    continue
                if not chunk:
                    continue
                log.write(chunk)
                log.flush()
                text += chunk.decode('utf-8', errors='replace')
                if 'M07 publisher=unavailable' in text or 'Traceback (most recent call last)' in text:
                    raise RuntimeError('Device startup/check failed; inspect device.log')
                if 'M08_CHECK fault=' in text:
                    note('fault_observed')
                if 'watchdog_reset=1' in text.split('M08_CHECK fault=')[-1] and 'M08_CHECK fault=' in text:
                    note('watchdog_boot_observed')
                receipts = output / 'receipts.jsonl'
                records = [json.loads(line) for line in receipts.read_text().splitlines()]
                sessions = {row['session_id'] for row in records if row.get('valid')}
                if case == 'wifi' and len(sessions) >= 2:
                    raise RuntimeError('Pico rebooted during Wi-Fi recovery; inspect device.log')
                if case == 'wifi' and 'M08_CHECK result=pass case=wifi' in text:
                    note('recovered')
                    return
                if (case == 'watchdog' and len(sessions) >= 2
                        and 'M08_CHECK fault=watchdog_starvation' in text):
                    before, after = text.split('M08_CHECK fault=watchdog_starvation', 1)
                    pre_sessions, _ = parse_device_log(before.splitlines())
                    post_sessions, _ = parse_device_log(after.splitlines())
                    if not (sessions & set(pre_sessions)
                            and sessions & (set(post_sessions) - set(pre_sessions))):
                        continue
                    # The serial boot line may precede Windows reopening USB.
                    # Query the hardware cause without any soft/hard reset.
                    stream.write(b'\r\x03\x03')
                    time.sleep(0.1)
                    stream.write(b'\x01')
                    stream.read_until(b'>')
                    stream.write(b"import machine; print('M08_CHECK watchdog_reset='"
                                 b"+str(int(machine.reset_cause()==machine.WDT_RESET)))\x04")
                    time.sleep(0.3)
                    result = stream.read(1024)
                    log.write(result)
                    log.flush()
                    if b'M08_CHECK watchdog_reset=1' not in result:
                        raise RuntimeError('Reboot occurred without confirmed WDT_RESET')
                    note('recovered')
                    return
            raise TimeoutError('No verified recovery before deadline; inspect device.log')
        finally:
            if stream is not None:
                try:
                    # A running WDT cannot be stopped. Hard reset clears the
                    # temporary check and restores the provisioned boot config.
                    stream.write(b'\r\x03\x03')
                    time.sleep(0.1)
                    stream.write(b'\x01')
                    stream.read_until(b'>')
                    stream.write(b'import machine; machine.reset()\x04')
                    stream.flush()
                    time.sleep(0.3)
                except (serial.SerialException, OSError):
                    pass
                stream.close()


def assess(case, output):
    lines = (output / 'device.log').read_text(encoding='utf-8', errors='replace').splitlines()
    sessions, events = parse_device_log(lines)
    received, invalid, _ = parse_receipts((output / 'receipts.jsonl').read_text().splitlines())
    report = reconcile(sessions, received)
    text = '\n'.join(lines)
    valid_sessions = {key for key, seq in received.items() if seq}
    errors = []
    if invalid:
        errors.append('Unexpected malformed receipt')
    if 'M08 watchdog=enabled timeout_ms=8000' not in text:
        errors.append('Application did not enable the 8000 ms watchdog')
    if case == 'wifi':
        required = ('M08_CHECK fault=wifi_down', 'M08_CHECK wifi=available',
                    'M08 wifi=rejoin_started', 'M08 reconnect=ok',
                    'M08_CHECK result=pass case=wifi')
        if not all(marker in text for marker in required) or len(valid_sessions) != 1:
            errors.append('Wi-Fi loss/rejoin/delivery not proven in a single session')
        for row in report.values():
            if row['unexpected'] or row['duplicates']:
                errors.append('Unexpected/duplicate receipts')
        # QoS 0 silent losses may occur, but only within the controlled outage.
        down = next((i for i, line in enumerate(lines) if 'fault=wifi_down' in line), -1)
        up = next((i for i, line in enumerate(lines)
                   if i > down and 'M08 reconnect=ok' in line), -1)
        if any('watchdog_reset=1' in line for line in lines[down + 1:]):
            errors.append('Unexpected watchdog reboot during Wi-Fi test')
        # A QoS 0 write immediately preceding the disconnect may still be in TCP.
        boundary = next((i for i in range(down - 1, -1, -1)
                         if lines[i].startswith('M07 publish_attempt')), down)
        outage_sessions, _ = parse_device_log(lines[boundary:up + 1])
        for session, row in report.items():
            allowed = outage_sessions.get(session, {}).get('attempted', set())
            if not set(row['lost_after_send']) <= allowed:
                errors.append('Unexplained loss outside the outage')
        if not any(line.startswith('elapsed_s=') for line in lines[down:up]):
            errors.append('Sensor sampling did not continue during the outage')
    else:
        before, marker, after = text.partition('M08_CHECK fault=watchdog_starvation')
        pre_sessions, _ = parse_device_log(before.splitlines())
        post_sessions, _ = parse_device_log(after.splitlines())
        if ('M08_CHECK watchdog_reset=1' not in after or not marker
                or not valid_sessions & set(pre_sessions)
                or not valid_sessions & (set(post_sessions) - set(pre_sessions))):
            errors.append('Watchdog reset and delivery from a new boot session not proven')
    return {'ok': not errors, 'case': case, 'errors': errors, 'sessions': report,
            'device_events': events, 'watchdog_ms': 8000,
            'wifi_fault_scope': 'Pico association and temporary unavailable SSID; router unchanged'}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--case', choices=('wifi', 'watchdog'), required=True)
    parser.add_argument('--port', default='COM8')
    parser.add_argument('--config', type=Path, default=ROOT / 'pc/config.local.json')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--timeout', type=float, default=120, help='Recovery deadline, seconds')
    args = parser.parse_args(argv)
    output = args.output.resolve()
    if not output.is_relative_to(ROOT / 'data') or not 30 <= args.timeout <= 300:
        parser.error('Output must be a new directory under data/; timeout must be 30..300 seconds')
    output.mkdir(parents=True, exist_ok=False)
    summary = {'ok': False, 'case': args.case, 'started_utc': datetime.now(timezone.utc).isoformat()}
    subscriber = None
    with (output / 'subscriber.log').open('w', encoding='utf-8') as log:
        try:
            # Stop any previously running application before subscribing, so
            # receipts from an old boot cannot count as recovery evidence.
            preflight = subprocess.run(
                [sys.executable, '-m', 'mpremote', 'connect', args.port, 'exec', 'pass'],
                capture_output=True, timeout=15)
            if preflight.returncode:
                raise RuntimeError('Cannot interrupt Pico before starting subscriber')
            subscriber = subprocess.Popen(
                [sys.executable, '-u', str(ROOT / 'pc/subscribe_telemetry.py'),
                 '--config', str(args.config.resolve()), '--log', str(output / 'receipts.jsonl')],
                stdout=log, stderr=log,
                creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0)
            for _ in range(50):
                time.sleep(0.1)
                if 'M07 subscriber_ready' in (output / 'subscriber.log').read_text():
                    break
                if subscriber.poll() is not None:
                    raise RuntimeError('Subscriber exited; inspect subscriber.log')
            else:
                raise TimeoutError('Subscriber not ready; start the lab broker first')
            print('Subscriber ready; running physical ' + args.case + ' check.', flush=True)
            capture(args.port, args.case, output, args.timeout)
            summary.update(assess(args.case, output))
        except (OSError, RuntimeError, TimeoutError, ValueError) as error:
            summary['errors'] = [str(error)]
        finally:
            if subscriber is not None and subscriber.poll() is None:
                subscriber.terminate()
                subscriber.wait(timeout=5)
    summary['finished_utc'] = datetime.now(timezone.utc).isoformat()
    (output / 'summary.json').write_text(json.dumps(summary, indent=2), encoding='utf-8')
    print(json.dumps(summary, indent=2))
    return 0 if summary['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
