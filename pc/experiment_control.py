"""Local experiment lifecycle; no GUI or device operations occur on import."""
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import time
from types import SimpleNamespace

from check_m09 import assess
from reconcile_m08 import parse_device_log
from generate_schedule import generate, load, save
from m10_evidence import write_report
import run_m09
from capture_session import CaptureSession
from capture_tools import CaptureConfig

ROOT = Path(__file__).resolve().parents[1]
HIDDEN = subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0


@dataclass(frozen=True)
class ExperimentSettings:
    port: str = 'COM8'
    broker_executable: str = r'C:\Program Files\mosquitto\mosquitto.exe'
    broker_config: Path = ROOT / 'broker/mosquitto.local.conf'
    client_config: Path = ROOT / 'pc/config.local.json'
    on_c: float = 22.5
    off_c: float = 22.0
    duration_s: int = 632
    deploy_sources: bool = True
    manage_broker: bool = True
    workload_mode: str = 'real-demo'
    seed: int = 31
    episodes: int = 15
    schedule_file: Path | None = None
    capture_config: CaptureConfig | None = None
    defense_mode: str = 'B0'
    padding_target_bytes: int = 320

    def validate(self):
        run_m09.defense_options(self.defense_mode, self.padding_target_bytes)
        if self.workload_mode not in ('real-demo', 'scheduled', 'm16-stress', 'm18-integration'):
            raise ValueError('Select real-demo, scheduled, m16-stress or m18-integration workload mode')
        if self.workload_mode == 'm16-stress':
            from m16_stress import ANALYSIS_S
            if (self.defense_mode != 'D2' or self.duration_s != ANALYSIS_S or not self.manage_broker
                    or not self.deploy_sources or self.capture_config is None or self.schedule_file is not None):
                raise ValueError('M16 stress requires D2, duration 420 s, source upload, managed '
                                 'local broker, packet capture and an empty replay path')
        if self.workload_mode == 'm18-integration':
            from m18_integration import ANALYSIS_S
            if (self.duration_s != ANALYSIS_S or not self.manage_broker or not self.deploy_sources
                    or self.capture_config is None or self.schedule_file is not None):
                raise ValueError('M18 integration requires duration 420 s, source upload, managed '
                                 'local broker, packet capture and an empty replay path')
        if self.schedule_file is not None and self.workload_mode != 'scheduled':
            raise ValueError('Select scheduled workload mode to replay a schedule, '
                             'or clear the replay file for a real-demo run.')
        if not self.port.strip():
            raise ValueError('Select the Pico serial port.')
        if (type(self.duration_s) is not int or self.duration_s < 10
                or not all(math.isfinite(v) for v in (self.on_c, self.off_c))
                or not -40 < self.off_c < self.on_c < 85):
            raise ValueError('Use duration >= 10 s and -40 < OFF < ON < 85 degrees C.')
        if not Path(self.client_config).is_file():
            raise ValueError('Select the provisioned PC client JSON configuration.')
        if self.workload_mode in ('scheduled', 'm16-stress', 'm18-integration'):
            self.schedule_document()
        if self.capture_config is not None:
            self.capture_config.validate()
            self.capture_config.validate_client(self.client_config)
        if self.manage_broker:
            if not Path(self.broker_config).is_file():
                raise ValueError('Select the provisioned Mosquitto configuration.')
            if not (Path(self.broker_executable).is_file() or shutil.which(self.broker_executable)):
                raise ValueError('Locate mosquitto.exe or install Mosquitto on PATH.')
            broker_configuration(Path(self.broker_config))

    def schedule_document(self):
        if self.workload_mode == 'm18-integration':
            from m18_integration import schedule
            return schedule(self.on_c, self.off_c)
        if self.workload_mode == 'm16-stress':
            from m16_stress import schedule
            return schedule(self.on_c, self.off_c)
        document = (load(self.schedule_file) if self.schedule_file is not None else
                    generate(self.seed, self.duration_s, self.episodes, self.on_c, self.off_c))
        if document['on_c'] != self.on_c or document['off_c'] != self.off_c:
            raise ValueError('Use the replay schedule\'s ON/OFF thresholds')
        if document['analysis_ms'] != self.duration_s * 1000:
            raise ValueError('Duration must match the replay schedule\'s analysis interval')
        return document


def broker_configuration(source, log_path=None):
    """Keep the selected configuration except for its logging destination."""
    lines = []
    for line in source.read_text(encoding='utf-8-sig').splitlines():
        words = line.strip().split()
        if words and words[0] == 'include_dir':
            raise ValueError('Use a single broker configuration without include_dir, '
                             'or uncheck Start a local broker to use your running broker.')
        if words and words[0] == 'daemon' and words[1:] != ['false']:
            raise ValueError('Disable daemon mode so the GUI can manage the broker process.')
        if not words or words[0] != 'log_dest':
            lines.append(line)
    destination = 'stdout' if log_path is None else 'file ' + log_path.resolve().as_posix()
    return '\n'.join(lines) + '\nlog_dest ' + destination + '\n'


class ExperimentController:
    def __init__(self, settings, notify=None):
        self.settings = settings
        self.notify = notify or (lambda kind, message: None)
        self.stop_event = threading.Event()
        self.output = None
        self.broker = None
        self.broker_log = None
        self.finished = False
        self.schedule = None
        self.schedule_document = None
        self.packet_capture = None

    def status(self, stage, message):
        if self.output is not None:
            event = {'at_utc': datetime.now(timezone.utc).isoformat(),
                     'stage': stage, 'message': message}
            with (self.output / 'experiment.jsonl').open('a', encoding='utf-8') as log:
                log.write(json.dumps(event) + '\n')
        self.notify(stage, message)

    def stop(self):
        self.stop_event.set()

    def check_cancelled(self):
        run_m09.check_cancelled(self.stop_event)

    def command(self, command, log_name, timeout_s):
        self.check_cancelled()
        with (self.output / log_name).open('a', encoding='utf-8') as log:
            child = subprocess.Popen(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT,
                                     creationflags=HIDDEN)
            try:
                deadline = time.monotonic() + timeout_s
                while child.poll() is None:
                    self.check_cancelled()
                    if time.monotonic() >= deadline:
                        raise TimeoutError('Operation timed out; inspect ' + log_name)
                    self.stop_event.wait(0.1)
                self.check_cancelled()
                if child.returncode:
                    raise RuntimeError('Operation failed; inspect ' + log_name)
            finally:
                if child.poll() is None:
                    child.terminate()
                    try:
                        child.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        child.kill()
                        child.wait(timeout=5)

    def start_broker(self):
        self.status('broker', 'Starting the local broker; saving broker.log.')
        runtime = self.output / 'broker.runtime.private.conf'
        # Mosquitto buffers redirected stdout on Windows; use its file logger
        # for live, persistent logs and separately capture startup stderr/stdout.
        runtime.write_text(broker_configuration(Path(self.settings.broker_config),
                                                self.output / 'broker.log'), encoding='utf-8')
        self.broker_log = (self.output / 'broker-startup.log').open('a', encoding='utf-8')
        executable = shutil.which(self.settings.broker_executable) or self.settings.broker_executable
        self.broker = subprocess.Popen([executable, '-c', str(runtime), '-v'], cwd=ROOT,
                                       stdout=self.broker_log, stderr=subprocess.STDOUT,
                                       creationflags=HIDDEN)
        self.stop_event.wait(0.5)
        self.check_cancelled()
        if self.broker.poll() is not None:
            raise RuntimeError('Broker could not start; inspect broker.log and broker-startup.log. '
                               'If a broker is already running, uncheck Start a local broker.')

    def prepare(self):
        self.check_cancelled()
        if self.settings.manage_broker:
            self.start_broker()
        else:
            self.status('broker', 'Using an existing broker; its server log is managed externally.')
        self.status('checking', 'Checking authenticated TLS publish/subscribe before starting the Pico.')
        self.command([sys.executable, '-u', str(ROOT / 'pc/check_broker.py'),
                      '--config', str(Path(self.settings.client_config).resolve()),
                      '--timeout', '15', '--evidence', str(self.output / 'broker-check.json')],
                     'broker-check.log', 25)
        if self.broker is not None and self.broker.poll() is not None:
            raise RuntimeError('The managed broker exited; inspect broker.log.')
        if self.settings.workload_mode in ('scheduled', 'm16-stress', 'm18-integration'):
            self.schedule_document = self.settings.schedule_document()
            self.schedule = self.output / 'events_private/schedule.json'
            save(self.schedule_document, self.schedule)
            self.status('schedule', 'Stored simulated-event schedule; clocks will be calibrated over USB.')
        if self.settings.deploy_sources:
            self.status('deploying', 'Uploading application sources; keeping board credentials and CA.')
            for name in run_m09.SOURCES:
                self.command([sys.executable, '-m', 'mpremote', 'connect', self.settings.port,
                              'fs', 'cp', str(ROOT / 'pico' / name), ':' + name],
                             'deployment.log', 45)

    def run(self):
        self.settings.validate()
        if self.output is not None:
            raise RuntimeError('Create a new controller for each experiment.')
        started = datetime.now(timezone.utc)
        self.output = ROOT / 'data/experiments' / started.strftime('%Y%m%dT%H%M%S_%fZ')
        self.output.mkdir(parents=True, exist_ok=False)
        self.notify('output', str(self.output))
        result = {'started_utc': started.isoformat(), 'status': 'preparing',
                  'port': self.settings.port, 'requested_duration_s': self.settings.duration_s,
                  'alarm_on_c': self.settings.on_c, 'alarm_off_c': self.settings.off_c,
                  'managed_broker': self.settings.manage_broker,
                  'deploy_sources': self.settings.deploy_sources}
        result['event_origin'] = 'real-demo' if self.settings.workload_mode == 'real-demo' else 'simulated'
        result['workload_mode'] = self.settings.workload_mode
        result['capture_enabled'] = self.settings.capture_config is not None
        mode, target = run_m09.defense_options(self.settings.defense_mode,
                                              self.settings.padding_target_bytes)
        result.update(defense_mode=mode, padding_target_bytes=target)
        session_file = self.output / 'session.json'
        session_file.write_text(json.dumps(result, indent=2), encoding='utf-8')
        try:
            self.status('preparing', 'Run folder created. All run logs are saved here automatically.')
            self.prepare()
            self.check_cancelled()
            instructions = ('The stored schedule controls simulated alarm input; real sensor reads continue.'
                            if self.schedule is not None else
                            'Warm the sensor until LED ON, then release to cool until OFF.')
            self.status('running', 'Starting subscriber and fresh Pico boot. ' + instructions)
            args = SimpleNamespace(port=self.settings.port, output=self.output,
                                   config=Path(self.settings.client_config),
                                   on_c=self.settings.on_c, off_c=self.settings.off_c,
                                   duration_s=self.settings.duration_s,
                                   defense_mode=mode, padding_target_bytes=target)
            if self.schedule is not None:
                args.schedule = self.schedule
                args.duration_s = self.schedule_document['total_ms'] // 1000 + 2
            if self.settings.workload_mode in ('m16-stress', 'm18-integration'):
                from m16_stress import BrokerOutage
                args.m16_stress = BrokerOutage(self)
                self.status('stress', 'Automatic burst, 2 s loop stall at 94 s, '
                            'broker outage at 115..305 s, then queue drain. No manual heating needed.')
            if self.settings.capture_config is not None:
                self.status('capture', 'Packet capture will start after provisioning, before the Pico boot.')
                self.packet_capture = CaptureSession(self.output, self.settings.capture_config, args.duration_s + 240)
                args.packet_capture = self.packet_capture
            run_m09.record(args, self.stop_event)
            self.check_cancelled()
            if self.broker is not None and self.broker.poll() is not None:
                raise RuntimeError('The managed broker exited during capture; inspect broker.log.')
            result['status'] = 'captured'
        except run_m09.RunCancelled:
            result.update(status='stopped', error='Stopped by operator; capture is incomplete.')
        except Exception as error:
            result.update(status='failed', error=str(error))
        finally:
            # Keep the broker alive through the runner's configuration restoration.
            self.notify('cleanup', 'Finishing cleanup and closing the managed broker.')
            if self.packet_capture is not None:
                try:
                    self.packet_capture.stop()
                except Exception as error:
                    result.update(status='failed', capture_cleanup_error=str(error))
            try:
                if self.broker is not None:
                    if self.broker.poll() is None:
                        self.broker.terminate()
                    try:
                        self.broker.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        self.broker.kill()
                        self.broker.wait(timeout=5)
            except Exception as error:
                result.update(status='failed', cleanup_error=str(error))
            finally:
                if self.broker_log is not None:
                    self.broker_log.close()
                result['finished_utc'] = datetime.now(timezone.utc).isoformat()
                session_file.write_text(json.dumps(result, indent=2), encoding='utf-8')
                self.finished = True
        audit = self.audit()
        if self.settings.workload_mode in ('m16-stress', 'm18-integration'):
            key = 'm16_stress_ok' if self.settings.workload_mode == 'm16-stress' else 'm18_ok'
            result[key] = audit['ok']
            session_file.write_text(json.dumps(result, indent=2), encoding='utf-8')
        if self.packet_capture is not None and self.settings.workload_mode not in ('m16-stress', 'm18-integration'):
            try:
                capture_report = self.packet_capture.export()
            except Exception as error:
                capture_report = {'ok': False, 'errors': [str(error)]}
            result['m11_ok'] = capture_report['ok']
            result['m11_errors'] = capture_report['errors']
            session_file.write_text(json.dumps(result, indent=2), encoding='utf-8')
        message = {'captured': 'Capture finished and settings restored.',
                   'stopped': 'Stopped. Partial logs retained.',
                   'failed': 'Experiment failed.'}[result['status']]
        if result.get('error') or result.get('cleanup_error'):
            message += ' ' + result.get('cleanup_error', result.get('error', ''))
        label = {'scheduled': 'M10', 'real-demo': 'M09', 'm16-stress': 'M16 stress',
                 'm18-integration': 'M18 integration'}[self.settings.workload_mode]
        message += ' ' + label + ' audit: ' + ('passed.' if audit['ok'] else 'pending; see summary.json.')
        if self.packet_capture is not None and self.settings.workload_mode not in ('m16-stress', 'm18-integration'):
            message += ' M11: ' + ('passed.' if result['m11_ok'] else 'incomplete; see pcaps/quality-report.json.')
        self.status(result['status'], message)
        return result

    def audit(self):
        if self.output is None:
            raise ValueError('Start an experiment first.')
        try:
            if self.settings.workload_mode == 'm18-integration':
                from check_m18_run import assess as assess_integration
                report = assess_integration(self.output)
                (self.output / 'm18-summary.json').write_text(
                    json.dumps(report, indent=2), encoding='utf-8')
            elif self.settings.workload_mode == 'm16-stress':
                from check_m16_stress import assess as assess_stress
                report = assess_stress(self.output)
                (self.output / 'm16-stress-summary.json').write_text(
                    json.dumps(report, indent=2), encoding='utf-8')
            elif self.settings.workload_mode == 'scheduled':
                report = write_report(self.output)
            else:
                report = assess(self.output)
        except (OSError, ValueError, KeyError, TypeError) as error:
            report = {'ok': False, 'errors': [str(error)]}
        (self.output / 'summary.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
        return report

    def save_observation(self, observer, led_on, led_off_after_on):
        if self.settings.workload_mode != 'real-demo':
            raise ValueError('Physical observer records apply to real-demo mode; scheduled events are simulated')
        if not self.finished or self.output is None:
            raise ValueError('Wait for the experiment and cleanup to finish.')
        if not observer.strip() or led_on is not True or led_off_after_on is not True:
            raise ValueError('Enter the observer name and confirm both actual LED observations.')
        sessions, _ = parse_device_log((self.output / 'device.log').read_text(
            encoding='utf-8', errors='replace').splitlines())
        if len(sessions) != 1:
            raise ValueError('The log must identify exactly one device session.')
        observation = {'session_id': next(iter(sessions)), 'observer': observer.strip(),
                       'led_on': True, 'led_off_after_on': True,
                       'statement': 'I observed LED ON, then OFF after releasing the sensor.',
                       'recorded_utc': datetime.now(timezone.utc).isoformat()}
        (self.output / 'led-observation.json').write_text(
            json.dumps(observation, indent=2), encoding='utf-8')
        report = self.audit()
        self.status('audit', 'M09 audit ' + ('passed.' if report['ok'] else
                    'incomplete: ' + '; '.join(report['errors'])))
        return report
