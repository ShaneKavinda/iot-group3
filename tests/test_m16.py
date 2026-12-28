"""M16 fixed-rate tests on simulated clocks and runs. Not physical acceptance evidence."""
import contextlib
import csv
from datetime import datetime, timezone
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

from test_m10 import Clock, schedules
import test_m10_runner
from test_m10_runner import runner
from test_sensor_loop import load_loop
from test_telemetry import load_publisher

ROOT = Path(__file__).resolve().parents[1]
with patch.object(sys, 'path', [str(ROOT / 'pc'), *sys.path]):
    check = importlib.import_module('check_m16')

EPOCH_S, LINK_DELAY_S = 1798113600, 0.05
SETTINGS = dict(SAMPLING_MS=1000, FILTER_WINDOW=1, TEMP_MIN_C=-40, TEMP_MAX_C=85,
                PRESSURE_MIN_PA=30000, PRESSURE_MAX_PA=110000, ALARM_THRESHOLD_C=22.5,
                ALARM_CLEAR_C=22.0, PUBLISH_MS=5000)
HOT, COOL = 30, 20


class SlotTests(unittest.TestCase):
    """Run the real loop and publisher; record (time in ms, message) per publication."""

    MODE = 'D2'

    def setUp(self):
        self.clock, self.sent, self.log = Clock(), [], io.StringIO()
        self.start_ms = self.clock.absolute_ms
        self.failures = []  # Publish calls (0-based) that raise.
        self.reconnect = Mock(side_effect=lambda: self.client())
        self.calls = 0

    def client(self):
        def publish(topic, payload, **kwargs):
            self.calls += 1
            if self.calls - 1 in self.failures:
                raise OSError('link down')
            self.sent.append((self.clock.absolute_ms - self.start_ms, json.loads(payload)))
        return SimpleNamespace(publish=publish, sock=None)

    def run_loop(self, temperatures, read_ms=5, clock=None, watchdog=None, **settings):
        """temperatures: one per second; None makes that sensor read fail."""
        self.publisher = load_publisher().TelemetryPublisher(
            self.client(), 'iot/group3/sensor', 0, 'test-pico', 's',
            reconnect=self.reconnect, defense_mode=self.MODE)
        values = iter(temperatures)

        def read():
            self.clock.sleep_ms(read_ms)
            value = next(values)
            if value is None:
                raise OSError('sensor read failed')
            return value, 100000

        with contextlib.redirect_stdout(self.log):
            load_loop().run_loop(
                SimpleNamespace(read=read), Mock(), SimpleNamespace(**dict(SETTINGS, **settings)),
                max_samples=len(temperatures), clock=clock or self.clock,
                heap=SimpleNamespace(mem_free=lambda: 40000), publisher=self.publisher,
                watchdog=watchdog)
        self.errors = []
        self.report = check.log_report(self.log.getvalue().splitlines(), self.errors)
        self.assertEqual(self.errors, [])

    def test_one_message_per_slot_with_alarms_in_the_next_slot(self):
        self.run_loop([COOL] * 7 + [HOT] * 6 + [COOL] * 13)
        self.assertEqual([time for time, _ in self.sent], [5000, 10000, 15000, 20000, 25000])
        self.assertEqual([row['kind'] for _, row in self.sent],
                         ['telemetry', 'alarm', 'alarm', 'telemetry', 'telemetry'])
        alarm = self.sent[1][1]
        self.assertEqual((alarm['event_id'], alarm['event_state'], alarm['alarm'], alarm['temp_c']),
                         ('s-e000001', 'active', True, HOT))
        self.assertEqual([row['seq'] for _, row in self.sent], list(range(5)))
        self.assertEqual(self.report['alarm_fates'], {'sent': 2})
        self.assertEqual(self.report['max_waited_slots'], 1)

    def test_alarm_in_a_slot_sample_waits_without_changing_that_slot(self):
        self.run_loop([COOL] * 5 + [HOT] * 6)
        self.assertEqual([(time, row['kind']) for time, row in self.sent],
                         [(5000, 'telemetry'), (10000, 'alarm')])

    def test_burst_is_queued_in_order_and_keeps_its_own_readings(self):
        self.run_loop([COOL, HOT, COOL, HOT] + [COOL] * 22)
        alarms = [row for _, row in self.sent if row['kind'] == 'alarm']
        self.assertEqual([row['event_id'] for row in alarms], ['s-e00000%d' % i for i in range(1, 5)])
        self.assertEqual([row['temp_c'] for row in alarms], [HOT, COOL, HOT, COOL])
        for row in alarms:
            self.assertEqual(row['alarm'], row['event_state'] == 'active')
        self.assertEqual([time for time, _ in self.sent], [5000, 10000, 15000, 20000, 25000])
        self.assertEqual(self.report['max_waited_slots'], 4)

    def test_overload_drops_and_logs_the_oldest_alarms(self):
        self.run_loop([COOL, HOT] * 13 + [HOT] * 45)
        fates = self.report['alarm_fates']
        self.assertEqual(sum(fates.values()), 25)
        self.assertEqual(fates, {'sent': 13, 'dropped': 12})
        self.assertLessEqual(max(int(row['queued_events']) for row in check.fields(
            self.log.getvalue().splitlines(), 'M08 diag ')), 8)
        alarms = [row for _, row in self.sent if row['kind'] == 'alarm']
        self.assertEqual((alarms[-1]['event_id'], alarms[-1]['event_state']), ('s-e000025', 'active'))
        times = [time for time, _ in self.sent]
        self.assertEqual({b - a for a, b in zip(times, times[1:])}, {5000})

    def test_failed_alarm_is_kept_and_reconnect_slot_sends_nothing(self):
        self.failures = [1]
        self.run_loop([COOL] * 7 + [HOT] * 20)
        self.assertEqual([(time, row['kind']) for time, row in self.sent],
                         [(5000, 'telemetry'), (20000, 'alarm'), (25000, 'telemetry')])
        self.assertEqual(self.report['outcomes'], {'sent': 3, 'failed': 1, 'reconnected': 1})
        self.assertEqual(self.report['delayed_alarms'], {
            's-e000001': {'fate': 'sent', 'waited_slots': 3, 'failed_attempts': 1}})
        self.assertEqual(self.sent[1][1]['seq'], 2)  # The failed attempt used seq 1.
        self.reconnect.assert_called_once()

    def test_slow_reconnect_misses_slots_and_returns_to_the_grid(self):
        self.failures = [0]

        def slow():
            self.clock.sleep_ms(5200)
            if self.reconnect.call_count == 1:
                raise OSError('timeout')
            return self.client()
        self.reconnect.side_effect = slow
        self.run_loop([COOL] * 40)
        self.assertTrue(self.sent)
        self.assertEqual({time % 5000 for time, _ in self.sent}, {0})
        self.assertEqual(self.report['outcomes']['disconnected'], 1)
        self.assertEqual(self.report['missed_slots'], [3, 5])  # 5.2 s attempts in slots 2 and 4.
        self.assertGreaterEqual(self.sent[0][0], 30000)

    def test_every_slot_line_has_the_pico_time_of_the_slot_start(self):
        self.failures = [1]
        self.reconnect.side_effect = lambda: self.clock.sleep_ms(5200) or self.client()
        self.run_loop([COOL] * 30)
        lines = self.log.getvalue().splitlines()
        slots = {int(row['slot']): int(row['pico_ticks_ms']) for row in check.fields(lines, 'M16 slot=')}
        missed = check.fields(lines, 'M16 slots_missed ')
        for slot, tick in slots.items():  # The reconnect in slot 3 took 5.2 s; its start is logged.
            self.assertEqual(tick, (self.start_ms + slot * 5000) % self.clock.period)
        self.assertEqual([row['first_slot'] for row in missed], ['4'])
        self.assertEqual(int(missed[0]['pico_ticks_ms']), (self.start_ms + 21000) % self.clock.period)
        self.assertEqual(sorted([*slots, 4]), list(range(1, len(slots) + 2)))

    def test_failed_sensor_reads_do_not_silence_a_slot(self):
        self.run_loop([None] * 6 + [COOL] * 6 + [None] * 5)
        self.assertEqual(self.report['outcomes'], {'no_reading': 1, 'sent': 2})
        self.assertEqual([time for time, _ in self.sent], [10000, 15000])
        self.assertEqual(self.report['sent_content'], {'telemetry': 1, 'last_valid_telemetry': 1})

    def test_slots_do_not_drift_and_survive_tick_wraps_and_slow_samples(self):
        self.run_loop([COOL] * 400, read_ms=130)  # The test clock wraps every 65.5 s.
        self.assertEqual([time for time, _ in self.sent], list(range(5000, 400000, 5000)))

    def test_sleep_that_ends_early_does_not_lose_the_slot(self):
        real = self.clock

        class EarlyClock(Clock):
            def __init__(self):
                self.period = real.period

            absolute_ms = property(lambda self: real.absolute_ms)

            def sleep_ms(self, duration):
                real.sleep_ms(duration - 1 if duration > 100 else duration)
        self.run_loop([COOL] * 12, clock=EarlyClock())
        self.assertEqual(len(self.sent), 2)
        self.assertTrue(all(time % 5000 == 0 for time, _ in self.sent), self.sent)

    def test_watchdog_is_fed_around_the_slot(self):
        actions = []
        self.reconnect.side_effect = None
        with patch.object(self, 'client', return_value=SimpleNamespace(
                sock=None, publish=lambda *args, **kwargs: actions.append('publish'))):
            self.run_loop([COOL] * 7, watchdog=SimpleNamespace(feed=lambda: actions.append('feed')))
        index = actions.index('publish')
        self.assertEqual(actions[index - 1:index + 2], ['feed', 'publish', 'feed'])

    def test_publish_interval_must_be_a_multiple_of_the_sample_interval(self):
        with self.assertRaisesRegex(ValueError, 'multiple of SAMPLING_MS'):
            self.run_loop([COOL], PUBLISH_MS=5500)

    def test_payload_has_the_b0_schema_and_natural_size(self):
        self.run_loop([COOL] * 7 + [HOT] * 4)
        for _, message in self.sent:
            self.assertNotIn('pad', message)
        sizes = {row['payload_bytes'] for row in check.fields(
            self.log.getvalue().splitlines(), 'M07 publish_attempt ')}
        self.assertEqual(len(sizes), 2)  # D2 hides timing only; alarm messages stay longer.


class RunCheckTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)

    def simulate(self, mode='D2'):
        """Write the files that a recorded scheduled run contains."""
        private = self.folder / 'events_private'
        private.mkdir()
        document, clock = schedules.generate(31), Clock()
        receipts, markers, log = [], [], io.StringIO()
        data = schedules.encode(document)
        digest = hashlib.sha256(data).hexdigest()
        (private / 'schedule.json').write_bytes(data)

        def publish(topic, payload, **kwargs):
            message = json.loads(payload)
            epoch = EPOCH_S + workload.now() / 1000 + LINK_DELAY_S
            receipts.append({'received_at_utc': datetime.fromtimestamp(epoch, timezone.utc).isoformat(),
                             'valid': True, 'payload_bytes': len(payload),
                             **{key: message.get(key) for key in ('session_id', 'seq', 'kind', 'event_id')}})

        class Sync:
            next_ms = 0

            def service(self):
                now = workload.now()
                if now >= self.next_ms:
                    self.next_ms = now + 5000
                    markers.append({'session_id': 'session', 'device_elapsed_s': now / 1000,
                                    'sent_monotonic_s': 1000 + now / 1000 - 0.01,
                                    'received_monotonic_s': 1000 + now / 1000 + 0.01})

        publisher = load_publisher().TelemetryPublisher(
            SimpleNamespace(publish=publish, sock=None), 'iot/group3/sensor', 0, 'test-pico',
            'session', defense_mode=mode)
        with contextlib.redirect_stdout(log):
            workload = schedules.schema.Workload(document, clock, 'session', digest)
            load_loop().run_loop(
                SimpleNamespace(read=lambda: (20.25, 100000)), Mock(),
                SimpleNamespace(**dict(SETTINGS, FILTER_WINDOW=3)),
                max_samples=document['total_ms'] // 1000 + 3, clock=clock,
                heap=SimpleNamespace(mem_free=lambda: 40000), publisher=publisher,
                workload=workload, sync=Sync())
        records = [dict(json.loads(line.split(' ', 1)[1]), record_type=line.split(' ', 1)[0])
                   for line in log.getvalue().splitlines() if line.startswith('M10_')]
        self.write_rows('events_private/device-private.jsonl', records)
        self.write_rows('events_private/sync.jsonl', markers)
        self.write_rows('receipts.jsonl', receipts)
        (private / 'host-clock.json').write_text(json.dumps({
            'monotonic_s': 1000, 'epoch_s': EPOCH_S, 'anchor_uncertainty_s': 0.001,
            'wall_clock_step_s': 0, 'schedule_sha256': digest}))
        (self.folder / 'device.log').write_text('Sensor: BMP280 chip_id=0x58\n' + log.getvalue()
                                                + '\nM09 capture_complete=true\nM09 restored_config=true\n')
        (self.folder / 'subscriber.log').write_text('M07 subscriber_tls=verified\n')
        (self.folder / 'manifest.json').write_text(json.dumps({'defense_mode': mode}))

    def write_rows(self, name, rows):
        (self.folder / name).write_text(''.join(json.dumps(row) + '\n' for row in rows))

    def edit_receipts(self, change):
        rows = check.m10_evidence.rows(self.folder / 'receipts.jsonl')
        self.write_rows('receipts.jsonl', change(rows) or rows)

    def write_capture(self, extra=()):
        """One Pico packet per message, plus setup, MQTT disconnect and extra packets."""
        times = [datetime.fromisoformat(row['received_at_utc']).timestamp() - EPOCH_S
                 for row in check.m10_evidence.rows(self.folder / 'receipts.jsonl')]
        packets = sorted([(0.0, 300), (times[-1] + 1.2, 24)] + [(t, 318) for t in times] + list(extra))
        (self.folder / 'metadata_only').mkdir(exist_ok=True)
        (self.folder / 'pcaps').mkdir(exist_ok=True)
        with (self.folder / 'metadata_only/packets.csv').open('w', newline='') as output:
            writer = csv.writer(output)
            writer.writerow(('timestamp_s', 'flow_id', 'direction', 'ip_length_bytes',
                             'tcp_payload_bytes', 'tcp_flags', 'retransmission'))
            for value, size in packets:
                writer.writerow(('{:.9f}'.format(value), 'flow_0001', 'pico_to_broker',
                                 size + 40, size, 24, 0))
        (self.folder / 'pcaps/quality-report.json').write_text(json.dumps(
            {'ok': True, 'capture_epoch_origin_s': str(EPOCH_S)}))

    def assert_error(self, text):
        report = check.assess(self.folder)
        self.assertTrue(any(text in error for error in report['errors']), report['errors'])

    def test_scheduled_run_passes_with_every_alarm_in_the_next_slot(self):
        self.simulate()
        self.write_capture()
        report = check.assess(self.folder)
        self.assertTrue(report['ok'], report['errors'])
        self.assertEqual(report['device']['alarm_fates'], {'sent': 30})
        self.assertEqual(report['delivery']['received'], 30)
        self.assertGreater(report['delivery']['max_delay_s'], 1)  # Alarms really waited.
        self.assertLessEqual(report['delivery']['max_delay_s'], 5.5)

    def test_baseline_run_labelled_d2_fails(self):
        self.simulate(mode='B0')
        with self.assertRaisesRegex(ValueError, 'not recorded in D2'):
            check.assess(self.folder)
        (self.folder / 'manifest.json').write_text('{"defense_mode": "D2"}')
        self.assert_error('More than one message in slots')
        self.assert_error('Slot numbers are missing or repeated')

    def test_extra_attempt_lost_alarm_and_lost_message_fail(self):
        self.simulate()
        original = (self.folder / 'receipts.jsonl').read_text()
        self.edit_receipts(lambda rows: [row for row in rows if row['event_id'] != 'session-e000001'])
        self.assert_error('Alarms never received')
        self.assert_error('No message in slots')
        (self.folder / 'receipts.jsonl').write_text(original)
        log = self.folder / 'device.log'
        line = next(row for row in log.read_text().splitlines() if row.startswith('M07 publish_attempt'))
        log.write_text(log.read_text().replace(line, line + '\n' + line, 1))
        self.assert_error('has 2 publish attempts')

    def test_capture_must_follow_the_slots(self):
        self.simulate()
        self.write_capture()
        report = check.assess(self.folder)
        self.assertTrue(report['ok'], report['errors'])
        self.assertEqual(report['wire']['slot_traffic']['alarm'], {'318 bytes in 1 packets': 30})
        self.write_capture(extra=[(52.5, 100)])
        self.assert_error('Captured Pico data packets do not follow the slots')

    def test_missing_or_rejected_capture_fails_an_otherwise_good_run(self):
        self.simulate()
        text = 'Packet capture missing or not accepted'
        self.assertEqual(len(check.assess(self.folder)['errors']), 1)
        self.assert_error(text)
        self.write_capture()
        quality = self.folder / 'pcaps/quality-report.json'
        quality.write_text(quality.read_text().replace('true', 'false'))
        self.assert_error(text)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(check.main(['--run', str(self.folder)]), 1)
        self.assertFalse(json.loads((self.folder / 'm16-summary.json').read_text())['ok'])

    def test_command_line_checks_a_run_or_only_a_device_log(self):
        self.simulate()
        self.write_capture()
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(check.main(['--run', str(self.folder)]), 0)
            self.assertEqual(check.main(['--device-log', str(self.folder / 'device.log')]), 0)
            (self.folder / 'events_private/sync.jsonl').unlink()
            self.assertEqual(check.main(['--run', str(self.folder)]), 1)
        self.assertFalse(json.loads((self.folder / 'm16-summary.json').read_text())['ok'])


class ModeStagingTests(unittest.TestCase):
    setUp = test_m10_runner.M10RunnerTests.setUp
    remote = test_m10_runner.M10RunnerTests.remote

    def staged(self, **options):
        for name, value in options.items():
            setattr(self.args, name, value)
        with patch.object(runner, 'remote', side_effect=self.remote), \
                patch.object(runner.subprocess, 'check_output', return_value='revision'):
            runner.provision(self.args)
        self.args.m10_protocol.close()
        config = {}
        exec(self.board['config.py'], config)
        return config, json.loads((self.output / 'manifest.json').read_text())

    def test_mode_is_staged_on_the_board_and_recorded(self):
        self.original = self.board['config.py'] = self.original + b'PADDING_TARGET_BYTES = 160\n'
        for mode, target in (('B0', None), ('D2', None), ('D3', 320)):
            with self.subTest(mode=mode):
                self.board['config.py'] = self.original
                config, manifest = self.staged(defense_mode=mode)
                self.assertEqual((config['DEFENSE_MODE'], config['PADDING_TARGET_BYTES']), (mode, target))
                self.assertEqual((manifest['defense_mode'], manifest['padding_target_bytes']), (mode, target))

    def test_unknown_mode_is_rejected_before_board_access(self):
        self.args.defense_mode = 'D4'
        with patch.object(runner, 'remote') as remote, self.assertRaisesRegex(ValueError, 'DEFENSE_MODE'):
            runner.provision(self.args)
        remote.assert_not_called()

    def test_every_imported_pico_module_is_deployed(self):
        for name in runner.SOURCES:
            for line in (ROOT / 'pico' / name).read_text(encoding='utf-8').splitlines():
                words = line.split()
                if words[:1] in (['import'], ['from']):
                    module = words[1].rstrip(',') + '.py'
                    if (ROOT / 'pico' / module).is_file() and module not in ('check_broker.py', 'config.py'):
                        self.assertIn(module, runner.SOURCES)  # check_broker is an optional diagnostic.

    def test_offered_modes_are_the_implemented_ones(self):
        for mode in ('B0', 'D1', 'D2', 'D3'):
            with self.subTest(mode=mode):
                if mode in runner.DEFENSE_MODES:
                    self.assertEqual(runner.defense_options(mode)[0], mode)
                else:
                    with self.assertRaisesRegex(ValueError, 'not implemented'):
                        runner.defense_options(mode)


if __name__ == '__main__':
    unittest.main()
