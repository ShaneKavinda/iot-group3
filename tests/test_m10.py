"""M10 runtime simulation. These fixtures are not physical acceptance evidence."""
import contextlib
import hashlib
import importlib
import importlib.util
import io
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from test_sensor_loop import load_loop

ROOT = Path(__file__).resolve().parents[1]
with patch.object(sys, 'path', [str(ROOT / 'pc'), *sys.path]):
    schedules = importlib.import_module('generate_schedule')
    evidence = importlib.import_module('m10_evidence')
    protocol_module = importlib.import_module('m10_protocol')


class Clock:
    def __init__(self):
        self.absolute_ms = 50000
        self.period = 65536

    def ticks_ms(self):
        return self.absolute_ms % self.period

    def ticks_diff(self, a, b):
        return (a - b + self.period // 2) % self.period - self.period // 2

    def ticks_add(self, a, b):
        return (a + b) % self.period

    def sleep_ms(self, milliseconds):
        self.absolute_ms += milliseconds


class M10Tests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.output = Path(self.temp.name)
        self.private = self.output / 'events_private'
        self.private.mkdir()
        self.document = schedules.generate(31)

    def simulate(self, bad_sensor=False):
        clock = Clock()
        receipts, markers = [], []
        loop = load_loop()
        defense_spec = importlib.util.spec_from_file_location(
            'defense', ROOT / 'pico/defense.py')
        defense = importlib.util.module_from_spec(defense_spec)
        defense_spec.loader.exec_module(defense)
        with patch.dict(sys.modules, {'defense': defense}):
            spec = importlib.util.spec_from_file_location(
                'm10_test_telemetry', ROOT / 'pico/telemetry.py')
            telemetry = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(telemetry)

        def publish(topic, payload, **kwargs):
            message = json.loads(payload)
            receipts.append(dict(message, valid=True))

        client = SimpleNamespace(publish=publish, sock=None)
        publisher = telemetry.TelemetryPublisher(client, 'iot/group3/sensor', 0, 'test-pico', session_id='session')
        settings = SimpleNamespace(SAMPLING_MS=1000, FILTER_WINDOW=3, TEMP_MIN_C=-40,
            TEMP_MAX_C=85, PRESSURE_MIN_PA=30000, PRESSURE_MAX_PA=110000,
            ALARM_THRESHOLD_C=22.5, ALARM_CLEAR_C=22.0, PUBLISH_MS=5000)
        data = schedules.encode(self.document)
        digest = hashlib.sha256(data).hexdigest()
        (self.private / 'schedule.json').write_bytes(data)
        log = io.StringIO()
        led = Mock()
        with contextlib.redirect_stdout(log):
            workload = schedules.schema.Workload(self.document, clock, 'session', digest)

            class Sync:
                next_ms = 0

                def service(self):
                    now = workload.now()
                    if now < self.next_ms:
                        return
                    self.next_ms = now + 5000
                    workload.log('SYNC', {'id': str(len(markers)), 'elapsed_ms': now,
                                          'ticks_ms': clock.ticks_ms()})
                    markers.append({'session_id': 'session', 'device_elapsed_s': now / 1000,
                        'device_ticks_ms': clock.ticks_ms(),
                        'sent_monotonic_s': 1000 + now / 1000 - 0.01,
                        'received_monotonic_s': 1000 + now / 1000 + 0.01})

            sensor = SimpleNamespace(read=lambda: (90 if bad_sensor else 20.25, 100000))
            loop.run_loop(sensor, led, settings, max_samples=self.document['total_ms'] // 1000 + 3,
                          clock=clock, heap=SimpleNamespace(mem_free=lambda: 40000),
                          publisher=publisher, workload=workload, sync=Sync())
        text = ('Sensor: BMP280 chip_id=0x58\n' + log.getvalue()
                + '\nM09 capture_complete=true\nM09 restored_config=true\n')
        (self.output / 'device.log').write_text(text)
        (self.output / 'subscriber.log').write_text('M07 subscriber_tls=verified\n')
        (self.output / 'receipts.jsonl').write_text(''.join(json.dumps(row) + '\n' for row in receipts))
        raw = []
        for line in log.getvalue().splitlines():
            if line.startswith('M10_'):
                kind, payload = line.split(' ', 1)
                raw.append(dict(json.loads(payload), record_type=kind))
        (self.private / 'device-private.jsonl').write_text(''.join(json.dumps(row) + '\n' for row in raw))
        (self.private / 'sync.jsonl').write_text(''.join(json.dumps(row) + '\n' for row in markers))
        (self.private / 'host-clock.json').write_text(json.dumps({
            'monotonic_s': 1000, 'epoch_s': 1798113600, 'anchor_uncertainty_s': 0.001,
            'wall_clock_step_s': 0, 'schedule_sha256': digest}))
        return evidence.write_report(self.output), led, raw

    def test_seeded_generation_replay_and_invalid_schedules(self):
        self.assertEqual(schedules.encode(self.document), schedules.encode(schedules.generate(31)))
        self.assertNotEqual(schedules.encode(self.document), schedules.encode(schedules.generate(32)))
        self.assertEqual(len(self.document['steps']), 31)
        for changes in ({'seed': -1}, {'episodes': 0}, {'episodes': 40},
                        {'on_c': float('nan')}, {'off_c': 23}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                schedules.generate(**dict({'seed': 31}, **changes))
        with patch.object(schedules, 'ROOT', self.output):
            path = self.output / 'data/schedule.json'
            schedules.save(self.document, path)
            self.assertEqual(schedules.load(path), self.document)
            with self.assertRaises(FileExistsError):
                schedules.save(self.document, path)
            with self.assertRaises(ValueError):
                schedules.save(self.document, self.output / 'public.json')

    def test_shared_runtime_replays_through_filter_led_and_actual_publisher(self):
        report, led, raw = self.simulate()
        self.assertTrue(report['ok'], report['errors'])
        self.assertEqual(report['event_count'], 30)
        self.assertGreater(report['tick_wraps_observed'], 1)
        self.assertGreater(report['aligned_events'][0]['elapsed_ms'], self.document['steps'][1]['at_ms'])
        samples = [row for row in raw if row['record_type'] == 'M10_SAMPLE']
        self.assertTrue(all(row['real_temp_c'] == 20.25 for row in samples))
        self.assertTrue(any(row['input_temp_c'] != row['real_temp_c'] for row in samples))
        self.assertTrue(any(call.args[0] == 1 for call in led.value.call_args_list))
        self.assertEqual(led.value.call_args_list[-1].args[0], 0)
        first = report['aligned_events']
        second, _, _ = self.simulate()
        self.assertEqual(first, second['aligned_events'])

    def test_invalid_real_readings_are_not_hidden_by_injection(self):
        report, led, raw = self.simulate(bad_sensor=True)
        self.assertFalse(report['ok'])
        self.assertIn('Incomplete real-sensor sample stream or invalid readings', report['errors'])
        self.assertEqual(report['event_count'], 0)
        self.assertFalse((self.private / 'events.jsonl').read_text())

    def test_excessive_clock_uncertainty_removes_previously_generated_labels(self):
        report, _, _ = self.simulate()
        self.assertTrue(report['ok'])
        self.assertTrue((self.private / 'events.jsonl').read_text())
        path = self.private / 'sync.jsonl'
        markers = evidence.rows(path)
        markers[1]['received_monotonic_s'] += 2
        path.write_text(''.join(json.dumps(row) + '\n' for row in markers))
        report = evidence.write_report(self.output)
        self.assertFalse(report['ok'])
        self.assertFalse((self.private / 'events.jsonl').read_text())

    def test_missing_alarm_and_tick_tampering_fail_evidence(self):
        self.simulate()
        receipts = self.output / 'receipts.jsonl'
        original = receipts.read_text()
        lines = original.splitlines()
        receipts.write_text('\n'.join(line for line in lines
            if json.loads(line).get('event_id') != 'session-e000030'))
        self.assertFalse(evidence.write_report(self.output)['ok'])
        receipts.write_text(original)
        raw_path = self.private / 'device-private.jsonl'
        records = evidence.rows(raw_path)
        next(row for row in records if row['record_type'] == 'M10_SAMPLE')['ticks_ms'] += 500
        raw_path.write_text(''.join(json.dumps(row) + '\n' for row in records))
        self.assertFalse(evidence.write_report(self.output)['ok'])
        self.assertFalse((self.private / 'events.jsonl').read_text())

    def test_clock_mapping_validates_drift_order_and_round_trips(self):
        markers = [{'device_elapsed_s': second,
                    'sent_monotonic_s': 1000 + second * 1.0001 - 0.01,
                    'received_monotonic_s': 1000 + second * 1.0001 + 0.01}
                   for second in (0, 10, 20)]
        mapping = evidence.clock_mapping(markers)
        self.assertAlmostEqual(mapping['drift_ppm'], 100, places=5)
        for invalid in (markers[:2], list(reversed(markers)), [markers[0]] * 3,
                        [dict(row, sent_monotonic_s=float('nan')) for row in markers],
                        [dict(row, received_monotonic_s=row['sent_monotonic_s'] - 1) for row in markers]):
            with self.assertRaises(ValueError):
                evidence.clock_mapping(invalid)

    def test_usb_sync_is_incremental_and_bounded(self):
        from collections import deque
        incoming = deque('M10SYNC ')
        stream = SimpleNamespace(read=lambda size: incoming.popleft())
        poller = Mock()
        poller.ipoll.side_effect = lambda timeout: [(stream, 1)] if incoming else []
        workload = Mock()
        workload.now.return_value = 120
        workload.previous = 42
        workload.clock.ticks_ms.return_value = 42
        select = SimpleNamespace(POLLIN=1, POLLERR=8, POLLHUP=16)
        with patch.dict(sys.modules, {'select': select}):
            sync = schedules.schema.UsbSync(workload, stream, poller)
            sync.service()
            workload.log.assert_not_called()
            incoming.extend('7\n')
            sync.service()
            workload.log.assert_called_once_with('SYNC', {'id': '7', 'elapsed_ms': 120, 'ticks_ms': 42})
            incoming.extend('x' * 49)
            with self.assertRaises(ValueError):
                sync.service()
            poller.ipoll.side_effect = lambda timeout: [(stream, 16)]
            with self.assertRaises(OSError):
                sync.service()

    def test_host_protocol_pairs_nonce_and_preserves_clock_reference(self):
        digest = hashlib.sha256(schedules.encode(self.document)).hexdigest()
        with patch.object(protocol_module.time, 'monotonic', return_value=1000), \
                patch.object(protocol_module.time, 'time', return_value=1798113600):
            protocol = protocol_module.Protocol(self.output, self.document, digest)
            protocol.line('M10_READY ' + json.dumps({'session_id': 's', 'schedule_sha256': digest}))
            stream = Mock()
            stream.write.side_effect = len
            protocol.service(stream)
        self.assertEqual(stream.write.call_args.args[0], b'M10SYNC 0\n')
        with patch.object(protocol_module.time, 'monotonic', return_value=1000.02):
            protocol.line('M10_SYNC ' + json.dumps({'session_id': 's', 'id': '0',
                                                   'elapsed_ms': 10, 'ticks_ms': 10}))
            protocol.line('M10_SYNC ' + json.dumps({'session_id': 's', 'id': 'wrong',
                                                   'elapsed_ms': 10, 'ticks_ms': 10}))
        markers = evidence.rows(self.private / 'sync.jsonl')
        self.assertEqual(len(markers), 1)
        self.assertEqual(markers[0]['device_elapsed_s'], 0.01)
        self.assertAlmostEqual(markers[0]['received_monotonic_s'] - markers[0]['sent_monotonic_s'], 0.02)
        with patch.object(protocol_module.time, 'monotonic', return_value=1000.03), \
                patch.object(protocol_module.time, 'time', return_value=1798113600.03):
            protocol.close()
            protocol.close()
        reference = json.loads((self.private / 'host-clock.json').read_text())
        self.assertAlmostEqual(reference['wall_clock_step_s'], 0, places=5)


if __name__ == '__main__':
    unittest.main()
