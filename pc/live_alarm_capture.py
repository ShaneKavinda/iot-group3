"""Concurrent TShark metadata stream; no MQTT payloads enter inference."""
import csv
from decimal import Decimal
import json
import os
from pathlib import Path
import queue
import signal
import subprocess
import sys
import threading
import time

from capture_tools import CaptureError, HIDDEN, isolated_environment, tool_path
from extract_metadata import READ_FIELDS, read_metadata
from live_alarm_inference import LiveWindows
import m20_common as common


def command(config):
    """Live single-pass export; -l flushes after every packet (local TShark manual)."""
    result = [tool_path('tshark', config.wireshark_dir), '-n', '-l', '-i', config.interface,
              '-f', config.capture_filter(), '-Y', config.display_filter(),
              '-o', 'tls.keylog_file:', '-o', 'tcp.analyze_sequence_numbers:TRUE',
              '-T', 'fields', '-E', 'header=y', '-E', 'quote=d', '-E', 'occurrence=a']
    for field in READ_FIELDS:
        result.extend(['-e', field])
    return result


class LiveAlarmPreview:
    def __init__(self, config, models, mode, directory, notify, duration_s=None):
        self.config, self.models, self.mode = config, models, mode
        self.directory, self.notify = Path(directory), notify
        self.duration_s = duration_s
        self.engine = LiveWindows(config, models, mode, end_s=duration_s)
        self.queue = queue.Queue(maxsize=10000)
        self.stopping = threading.Event()
        self.process = self.reader = self.worker = self.stderr = None
        self.error = None
        self.end_epoch = None

    def start(self):
        self.config.validate()
        self.directory.mkdir(parents=True, exist_ok=False)
        self.stderr = (self.directory / 'tshark.log').open('x', encoding='utf-8')
        flags = HIDDEN | subprocess.CREATE_NEW_PROCESS_GROUP if sys.platform == 'win32' else 0
        self.process = subprocess.Popen(command(self.config), stdout=subprocess.PIPE,
            stderr=self.stderr, text=True, encoding='utf-8', errors='strict', bufsize=1,
            env=isolated_environment(self.directory), creationflags=flags,
            start_new_session=sys.platform != 'win32')
        self.reader = threading.Thread(target=self.read_packets, name='live-packet-reader', daemon=True)
        self.worker = threading.Thread(target=self.run, name='live-predictions', daemon=True)
        self.reader.start()
        self.worker.start()
        if self.stopping.wait(.5) or self.process.poll() is not None:
            self.stop()
            raise CaptureError('Live TShark startup failed; inspect live-demo/tshark.log')
        self.notify('Waiting for the new Pico TCP SYN, then 15 s warmup and 5 s windows (+1 s buffering grace).')

    def read_packets(self):
        try:
            with (self.directory / 'raw-metadata.jsonl').open('x', encoding='utf-8') as saved:
                reader = csv.DictReader(self.process.stdout, delimiter='\t')
                if reader.fieldnames != list(READ_FIELDS):
                    raise CaptureError('Live TShark field schema changed or capture failed')
                for row in reader:
                    if set(row) != set(READ_FIELDS) or any(v is None for v in row.values()):
                        raise CaptureError('Malformed live packet metadata')
                    saved.write(json.dumps(row) + '\n')
                    saved.flush()
                    self.queue.put_nowait(row)
        except (OSError, ValueError, UnicodeError, csv.Error, queue.Full, CaptureError) as error:
            if not self.stopping.is_set():
                self.error = str(error) or 'Live packet queue overflow'

    def run(self):
        try:
            with (self.directory / 'predictions.jsonl').open('x', encoding='utf-8') as saved:
                while not self.stopping.is_set() or not self.queue.empty():
                    if self.error:
                        raise CaptureError(self.error)
                    if not self.stopping.is_set() and self.process.poll() is not None:
                        raise CaptureError('Live capture exited; no further predictions are valid')
                    try:
                        self.engine.ingest(self.queue.get(timeout=.1))
                        while not self.queue.empty():
                            self.engine.ingest(self.queue.get_nowait())
                    except queue.Empty:
                        pass
                    now = time.time() if self.end_epoch is None else self.end_epoch
                    for row in self.engine.advance(now):
                        saved.write(json.dumps(row, allow_nan=False) + '\n')
                        saved.flush()
                        verdict = 'TRANSITION PREDICTED' if row['predicted_transition'] else 'no transition predicted'
                        self.notify('[provisional] {} [{:.0f},{:.0f}) s: {} ({}) | {}'.format(
                            row['mode'], row['start_s'], row['end_s'], verdict,
                            row['primary'], row['detectors']))
        except (OSError, ValueError, KeyError, TypeError, CaptureError) as error:
            self.error = str(error)
            self.engine.invalid = self.error
            self.notify('LIVE PREVIEW INVALID: ' + self.error + '; earlier predictions are provisional only.')

    def stop(self):
        if self.stopping.is_set():
            return
        self.end_epoch = time.time()
        self.stopping.set()
        try:
            if self.process is not None and self.process.poll() is None:
                if sys.platform == 'win32':
                    subprocess.run(['taskkill', '/PID', str(self.process.pid), '/T', '/F'],
                                   capture_output=True, timeout=10, creationflags=HIDDEN)
                else:
                    os.killpg(self.process.pid, signal.SIGTERM)
                self.process.wait(timeout=10)
            for worker in (self.reader, self.worker):
                if worker is not None:
                    worker.join(timeout=5)
                    if worker.is_alive():
                        raise CaptureError('Live inference worker did not stop')
        except (OSError, subprocess.SubprocessError, CaptureError) as error:
            self.error = 'Live cleanup failed: ' + str(error)
        finally:
            if self.stderr is not None:
                self.stderr.close()
            if self.process is not None and self.process.stdout is not None:
                self.process.stdout.close()

    def finish(self, run):
        self.stop()
        report = dict(metadata_replay_verified=False, mode=self.mode,
            requested_capture_s=self.duration_s, maximum_prediction_windows=self.engine.limit,
            window_s=self.models.rules['window_s'], grace_s=float(self.engine.grace),
            emitted_windows=len(self.engine.emitted), model_binding=self.models.binding,
            event_origin='real sensor', provisional=True, errors=[],
            limitations=['Activation OR clearing onset per traffic window, not current alarm state.',
                         'Training used simulated workloads; real-sensor demo accuracy is unmeasured.',
                         'Metadata replay verification is not physical LED observation or an accuracy score.'])
        try:
            if self.error:
                raise CaptureError(self.error)
            session = common.read(Path(run) / 'session.json')
            quality = common.read(Path(run) / 'pcaps/quality-report.json')
            if session['status'] != 'captured' or not session.get('m11_ok') or not quality['ok']:
                raise CaptureError('Final capture failed quality checks or run was interrupted')
            if self.engine.origin != Decimal(str(quality['capture_epoch_origin_s'])):
                raise CaptureError('Live and final captures have different SYN anchors')
            report['emitted_windows'] = self.engine.reconcile(list(read_metadata(Path(run) / 'metadata_only/packets.csv')))
            report.update(metadata_replay_verified=True, provisional=False,
                canonical_capture_sha256=quality['capture_sha256'],
                live_metadata_sha256=common.sha(self.directory / 'raw-metadata.jsonl'),
                predictions_sha256=common.sha(self.directory / 'predictions.jsonl'))
        except (OSError, ValueError, KeyError, TypeError, CaptureError) as error:
            report['errors'].append(str(error))
        common.store(self.directory / 'summary.json', report)
        self.notify('Live metadata replay: ' + ('VERIFIED' if report['metadata_replay_verified'] else 'UNVERIFIED')
                    + ' ({} windows). {}'.format(report['emitted_windows'], '; '.join(report['errors'])))
        return report
