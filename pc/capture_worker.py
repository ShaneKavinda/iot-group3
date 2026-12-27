"""Hidden-console dumpcap owner; stop requests deliver a graceful interrupt."""
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import time

from capture_tools import CaptureConfig, isolated_environment, tool_path


def status(path, state, **fields):
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(dict(state=state, **fields), indent=2), encoding='utf-8')
    for attempt in range(50):
        try:
            temporary.replace(path)
            return
        except PermissionError:
            if attempt == 49:
                raise
            time.sleep(0.02)


def stop_child(child):
    if child.poll() is not None:
        return True
    try:
        child.send_signal(signal.CTRL_BREAK_EVENT if os.name == 'nt' else signal.SIGINT)
        child.wait(timeout=8)
        return True
    except (OSError, subprocess.TimeoutExpired):
        child.terminate()
        try:
            child.wait(timeout=3)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait(timeout=3)
        return False


def run(request_path):
    request = json.loads(request_path.read_text(encoding='utf-8'))
    config = CaptureConfig(**request['config'])
    config.validate()
    directory = request_path.parent
    state_path = directory / 'worker-status.json'
    capture = directory / 'traffic.pcapng'
    stop_file = directory / 'stop.request'
    child, forced, requested, ready = None, False, False, False
    started = time.time()
    try:
        limit = request['duration_limit_s']
        if type(limit) is not int or limit <= 0:
            raise ValueError('Invalid capture lifetime limit')
        command = [tool_path('dumpcap', config.wireshark_dir), '-i', config.interface,
                   '-f', config.capture_filter(), '-w', str(capture), '-a', 'duration:' + str(limit), '-q']
        with (directory / 'dumpcap.log').open('w', encoding='utf-8') as log:
            child = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=log,
                env=isolated_environment(directory),
                creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if os.name == 'nt' else 0)
            status(state_path, 'starting', pid=child.pid, started_epoch_s=started)
            while child.poll() is None:
                if stop_file.exists():
                    requested = True
                    forced = not stop_child(child)
                    break
                if not ready and capture.exists() and capture.stat().st_size >= 28:
                    ready = True
                    status(state_path, 'ready', pid=child.pid, started_epoch_s=started,
                           ready_epoch_s=time.time(), readiness='pcapng-header-and-live-process')
                time.sleep(0.05)
    except Exception as error:
        if child is not None:
            forced = not stop_child(child)
        status(state_path, 'failed', error=str(error), forced_stop=forced)
        return 1
    log_text = (directory / 'dumpcap.log').read_text(encoding='utf-8', errors='replace')
    stats = re.search(r'Packets received/dropped on interface .*?:\s*(\d+)/(\d+)', log_text)
    captured = re.search(r'Packets captured:\s*(\d+)', log_text)
    ok = child.returncode == 0 and not forced and requested and ready
    status(state_path, 'closed' if ok else 'failed', started_epoch_s=started,
           finished_epoch_s=time.time(), returncode=child.returncode, forced_stop=forced,
           stop_requested=requested, ready_observed=ready,
           packets_captured=int(captured[1]) if captured else None,
           packets_received=int(stats[1]) if stats else None,
           packets_dropped=int(stats[2]) if stats else None)
    return 0 if ok else 1


if __name__ == '__main__':
    raise SystemExit(run(Path(sys.argv[1])))
