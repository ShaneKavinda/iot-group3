"""Manage a per-run filtered capture without taking ownership of the Pico."""
import argparse
from dataclasses import asdict
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

from capture_tools import CaptureConfig, CaptureError, ROOT, list_interfaces, tool_path, run_tool


class CaptureSession:
    def __init__(self, output, config, duration_limit_s):
        self.output = Path(output).resolve()
        self.directory = self.output / 'pcaps'
        self.directory.mkdir(exist_ok=True)
        if any((self.directory / name).exists() for name in (
                'traffic.pcapng', 'request.json', 'worker-status.json', 'stop.request', 'capture-lifecycle.json')):
            raise CaptureError('Use a new run directory; captures and lifecycle records are never overwritten')
        self.config = config
        self.duration_limit_s = duration_limit_s
        self.process = None
        self.worker_log = None
        self.stopped = False
        self.lifecycle = {'config': asdict(config), 'state': 'not_started', 'recording_complete': False}

    def worker_status(self):
        try:
            return json.loads((self.directory / 'worker-status.json').read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return {}

    def start(self, cancel_check=None):
        self.config.validate()
        if self.process is not None or self.stopped:
            raise CaptureError('Capture session cannot be restarted')
        self.lifecycle.update(state='starting', started_utc=datetime.now(timezone.utc).isoformat(),
                              capture_filter=self.config.capture_filter(),
                              dumpcap_version=run_tool([tool_path('dumpcap', self.config.wireshark_dir), '-v']).splitlines()[0])
        request = self.directory / 'request.json'
        request.write_text(json.dumps({'config': asdict(self.config),
                                      'duration_limit_s': self.duration_limit_s}), encoding='utf-8')
        python = Path(sys.executable)
        flags, startup = 0, None
        if os.name == 'nt':
            python = python.with_name('python.exe')
            flags = subprocess.CREATE_NEW_CONSOLE
            startup = subprocess.STARTUPINFO()
            startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            startup.wShowWindow = subprocess.SW_HIDE
        self.worker_log = (self.directory / 'worker.log').open('w', encoding='utf-8')
        self.process = subprocess.Popen([str(python), str(Path(__file__).with_name('capture_worker.py')), str(request)],
            stdout=self.worker_log, stderr=subprocess.STDOUT, creationflags=flags,
            startupinfo=startup, start_new_session=os.name != 'nt')
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            if cancel_check is not None:
                cancel_check()
            self.check_running()
            state = self.worker_status()
            if state.get('state') == 'ready':
                self.lifecycle.update(state='ready', ready_epoch_s=state['ready_epoch_s'],
                                      readiness=state['readiness'])
                return
            time.sleep(0.05)
        raise CaptureError('Capture readiness timed out; inspect pcaps/dumpcap.log and worker.log')

    def check_running(self):
        if self.process is None or self.process.poll() is not None:
            raise CaptureError('Capture process exited before the run finished; inspect pcaps/worker-status.json')
        if self.worker_status().get('state') == 'failed':
            raise CaptureError('Capture worker reported failure')

    def stop(self):
        if self.stopped:
            return
        self.stopped = True
        try:
            if self.process is not None:
                (self.directory / 'stop.request').write_text('stop\n', encoding='utf-8')
                try:
                    self.process.wait(timeout=18)
                except subprocess.TimeoutExpired:
                    # The worker owns only this dumpcap process tree.
                    if os.name == 'nt':
                        subprocess.run(['taskkill', '/PID', str(self.process.pid), '/T', '/F'],
                                       capture_output=True, timeout=5,
                                       creationflags=subprocess.CREATE_NO_WINDOW)
                    else:
                        os.killpg(self.process.pid, signal.SIGKILL)
                    self.process.wait(timeout=5)
                    self.lifecycle['forced_owner_stop'] = True
                self.lifecycle.update(self.worker_status())
                if self.process.returncode or self.lifecycle.get('forced_owner_stop'):
                    self.lifecycle['state'] = 'failed'
        finally:
            if self.worker_log is not None:
                self.worker_log.close()
            self.lifecycle['finished_utc'] = datetime.now(timezone.utc).isoformat()
            (self.directory / 'capture-lifecycle.json').write_text(
                json.dumps(self.lifecycle, indent=2), encoding='utf-8')

    def export(self):
        from extract_metadata import extract
        if not self.stopped:
            raise CaptureError('Stop and close the capture before extracting metadata')
        return extract(self.directory / 'traffic.pcapng', self.output, self.config, self.lifecycle)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--list-interfaces', action='store_true')
    parser.add_argument('--wireshark-dir', default='')
    parser.add_argument('--interface')
    parser.add_argument('--pico-ip')
    parser.add_argument('--broker-ip')
    parser.add_argument('--broker-port', type=int, default=8883)
    parser.add_argument('--duration-s', type=int, default=60)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args(argv)
    if args.list_interfaces:
        print('\n'.join(list_interfaces(args.wireshark_dir)))
        return 0
    if (args.output is None or not args.interface or not args.pico_ip or not args.broker_ip
            or args.duration_s <= 0):
        parser.error('Supply interface, Pico/broker IPv4 addresses, output, and positive duration')
    output = args.output.resolve()
    if not output.is_relative_to((ROOT / 'data').resolve()):
        parser.error('Store captures under data/')
    output.mkdir(parents=True, exist_ok=False)
    config = CaptureConfig(args.interface, args.pico_ip, args.broker_ip, args.broker_port, args.wireshark_dir)
    capture = CaptureSession(output, config, args.duration_s + 30)
    try:
        capture.start()
        deadline = time.monotonic() + args.duration_s
        while time.monotonic() < deadline:
            capture.check_running()
            time.sleep(0.1)
        capture.lifecycle['recording_complete'] = True
    except (CaptureError, OSError, KeyboardInterrupt) as error:
        print(str(error), file=sys.stderr)
    finally:
        capture.stop()
    report = capture.export()
    print(json.dumps(report, indent=2))
    return 0 if report['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
