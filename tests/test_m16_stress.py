"""M16 stress runtime/audit regressions. All fixtures are synthetic, not hardware evidence."""
import contextlib
from copy import deepcopy
from dataclasses import replace
from datetime import datetime, timezone
import hashlib
import importlib
import io
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from test_m10 import Clock, schedules
from test_m16 import SETTINGS, load_loop, load_publisher

ROOT = Path(__file__).resolve().parents[1]
with patch.object(sys, 'path', [str(ROOT / 'pc'), *sys.path]):
    stress = importlib.import_module('m16_stress')
    audit = importlib.import_module('check_m16_stress')
    capture = importlib.import_module('m16_capture')
    control = importlib.import_module('experiment_control')
    runner = importlib.import_module('run_m09')
    acceptance = importlib.import_module('check_m16_acceptance')

EPOCH = 1798400000


class TransportBoundaryTests(unittest.TestCase):
    def test_late_first_packet_is_separate_from_packet_span_and_receipt_work(self):
        receipts = [dict(seq=43, slot=84, offset_s=1.348)]
        packets = [dict(seq=43, offset_s=1.347), dict(seq=43, offset_s=1.304)]
        report = audit.transport_diagnostics(receipts, packets)
        self.assertEqual(report['matched_receipts'], 1)
        row = report['late_receipts'][0]
        self.assertEqual(row['first_packet_offset_s'], 1.304)
        self.assertAlmostEqual(row['packet_group_span_s'], 0.043)
        self.assertAlmostEqual(row['receipt_after_last_packet_s'], 0.001)

    def test_slow_receipt_after_on_time_packets_is_visible(self):
        receipts = [dict(seq=1, slot=2, offset_s=1.5)]
        packets = [dict(seq=1, offset_s=0.01), dict(seq=1, offset_s=0.06)]
        row = audit.transport_diagnostics(receipts, packets)['late_receipts'][0]
        self.assertAlmostEqual(row['receipt_after_last_packet_s'], 1.44)

    def test_missing_packet_group_does_not_invent_transmission_time(self):
        report = audit.transport_diagnostics([dict(seq=1, slot=2, offset_s=1.5)], [])
        self.assertEqual(report['matched_receipts'], 0)
        self.assertEqual(report['late_receipts'], [])


class StressTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        (self.folder / 'events_private').mkdir()

    def write_rows(self, name, rows):
        (self.folder / name).write_text(''.join(json.dumps(row) + '\n' for row in rows), encoding='utf-8')

    def simulate(self, profile=stress.LEGACY_PROFILE, reconnect_delay_ms=0, mode='D2', document=None):
        """Run the actual loop, filter, workload, publisher and checker on a wrapping clock."""
        document, clock = document or stress.schedule(22.5, 22.0, profile=profile), Clock()
        start = clock.absolute_ms
        receipts, markers, packet_flows, state_logs, output = [], [], [], [], io.StringIO()
        data = schedules.encode(document)
        digest = hashlib.sha256(data).hexdigest()
        (self.folder / 'events_private/schedule.json').write_bytes(data)

        actions, broker_down = [], False
        planned_up_ms = 225000 if profile == stress.LEGACY_PROFILE else stress.BROKER_UP_MS

        def disconnected():
            return broker_down

        def emit(line):
            nonlocal broker_down
            print(line)
            if not line.startswith('M10_SAMPLE '):
                return
            elapsed_ms = json.loads(line.split(' ', 1)[1])['elapsed_ms']
            action = None
            if not actions and elapsed_ms >= stress.BROKER_DOWN_MS:
                action, broker_down = 'broker_down', True
            elif len(actions) == 1 and elapsed_ms >= planned_up_ms:
                action, broker_down = 'broker_up', False
            if action:
                actions.append(dict(action=action, device_elapsed_ms=elapsed_ms, epoch_s=EPOCH + elapsed_ms / 1000))

        def publish(topic, payload, **kwargs):
            if disconnected():
                raise OSError('synthetic broker outage')
            message = json.loads(payload)
            stamp = EPOCH + workload.now() / 1000 + 0.03
            receipts.append(dict(received_at_utc=datetime.fromtimestamp(stamp, timezone.utc).isoformat(),
                valid=True, retained=False, topic=topic.decode(), payload_bytes=len(payload),
                **{key: message.get(key) for key in ('session_id', 'seq', 'kind', 'event_id')}))
            state_logs.append('M07 received_at_utc={} session_id={} seq={} kind={} event_id={} alarm={}'.format(
                receipts[-1]['received_at_utc'], message['session_id'], message['seq'], message['kind'],
                message.get('event_id', 'none'), message['alarm']))
            packet_flows.append('flow_0002' if len(actions) == 2 else 'flow_0001')

        client = SimpleNamespace(publish=publish, sock=None)

        def reconnect():
            if disconnected():
                clock.sleep_ms(reconnect_delay_ms)
                raise OSError('synthetic ETIMEDOUT' if reconnect_delay_ms else 'synthetic connection refused')
            return client

        class EndSimulation(Exception):
            pass

        class Sync:
            next_ms = 0

            def service(self):
                now = workload.now()
                if now >= document['total_ms'] + 2000:
                    raise EndSimulation
                if now >= self.next_ms:
                    self.next_ms = now + 5000
                    workload.log('SYNC', dict(id=str(len(markers)), elapsed_ms=now, ticks_ms=clock.ticks_ms()))
                    markers.append(dict(session_id='stress-session', device_elapsed_s=now / 1000,
                        sent_monotonic_s=1000 + now / 1000 - 0.01,
                        received_monotonic_s=1000 + now / 1000 + 0.01))

        publisher = load_publisher().TelemetryPublisher(client, 'iot/group3/sensor', 0,
                    'test-pico', 'stress-session', reconnect=reconnect, defense_mode=mode, clock=clock)
        led = Mock()
        with contextlib.redirect_stdout(output):
            workload = schedules.schema.Workload(document, clock, 'stress-session', digest, emit=emit)
            try:
                load_loop().run_loop(SimpleNamespace(read=lambda: (20.25, 100000)), led,
                    SimpleNamespace(**dict(SETTINGS, FILTER_WINDOW=3)), clock=clock,
                    heap=SimpleNamespace(mem_free=lambda: 40000), publisher=publisher, workload=workload, sync=Sync())
            except EndSimulation:
                pass
        text = output.getvalue()
        self.led_commands = [call.args[0] for call in led.value.call_args_list]
        records = [dict(json.loads(line.split(' ', 1)[1]), record_type=line.split(' ', 1)[0])
                   for line in text.splitlines() if line.startswith('M10_')]
        self.write_rows('events_private/device-private.jsonl', records)
        self.write_rows('events_private/sync.jsonl', markers)
        connect = lambda at, event: dict(received_at_utc=datetime.fromtimestamp(EPOCH + at, timezone.utc).isoformat(),
                                         event=event)
        self.write_rows('receipts.jsonl', [connect(-1, 'subscriber_connect'), *receipts,
            connect(actions[0]['device_elapsed_ms'] / 1000, 'subscriber_disconnect'),
            connect(actions[1]['device_elapsed_ms'] / 1000 + 0.1, 'subscriber_connect')])
        self.write_rows('events_private/m16-host-actions.jsonl', actions)
        (self.folder / 'events_private/host-clock.json').write_text(json.dumps(dict(
            epoch_s=EPOCH, monotonic_s=1000, anchor_uncertainty_s=0.001,
            wall_clock_step_s=0, schedule_sha256=digest)))
        (self.folder / 'manifest.json').write_text(json.dumps(dict(defense_mode=mode, on_c=22.5,
                    off_c=22.0, schedule_sha256=digest, padding_target_bytes=320 if mode in ('D1', 'D3') else None,
                    deployed_sha256=dict.fromkeys(runner.SOURCES, 'a' * 64))))
        (self.folder / 'device.log').write_text('Sensor: BMP280 chip_id=0x58\n' + text +
            '\nM09 capture_complete=true\nM09 restored_config=true led_commanded=off\n')
        (self.folder / 'subscriber.log').write_text('M07 subscriber_tls=verified\n' + '\n'.join(state_logs) + '\n')
        import csv
        packets = [(0.01, 'flow_0001', 500), (actions[1]['device_elapsed_ms'] / 1000 + 0.3, 'flow_0002', 500)]
        for row, flow in zip(receipts, packet_flows):
            at = datetime.fromisoformat(row['received_at_utc']).timestamp() - EPOCH
            packets.append((at, flow, 340))
        with (self.folder / 'events_private/m16-packets.csv').open('w', newline='') as destination:
            writer = csv.writer(destination)
            writer.writerow(capture.COLUMNS)
            for at, flow, size in sorted(packets):
                writer.writerow((at, flow, 'pico_to_broker', size + 40, size, 24, 0))
        return text.splitlines(), records

    def test_v1_blocking_timeout_reproduces_missing_transitions(self):
        """Reproduce the observed failure without accepting the incomplete recording."""
        lines, records = self.simulate(reconnect_delay_ms=5018)
        events = [row for row in records if row['record_type'] == 'M10_EVENT']
        self.assertEqual(len(events), 20)
        self.assertEqual([step for step in (15, 16, 20, 21, 25, 26)
                          if step not in {row['step_id'] for row in events}], [15, 16, 20, 21, 25, 26])
        self.assertNotIn('event=dropped', '\n'.join(lines))
        with self.assertRaisesRegex(ValueError, 'expected 26, observed 20'):
            audit.workload_evidence(self.folder)

    def test_v2_blocking_timeouts_preserve_all_transitions_and_overflow(self):
        """Exercise the fixed profile with the measured five-second blocking pattern."""
        for delay_ms in (0, 5000, 5018):
            with self.subTest(reconnect_delay_ms=delay_ms):
                lines, records = self.simulate(profile=stress.PROFILE, reconnect_delay_ms=delay_ms)
                events = [row for row in records if row['record_type'] == 'M10_EVENT']
                self.assertEqual(len(events), 26)
                document = stress.schedule(22.5, 22.0)
                self.assertEqual(document['total_ms'], 440000)
                evidence = audit.workload_evidence(self.folder)
                device = audit.ledger(lines, 65536)
                self.assertEqual(device['max_queue'], 8)
                self.assertEqual(len(device['dropped']), 6)
                windows = audit.timeout_windows(self.folder, device, evidence['mapping'])
                if delay_ms:
                    self.assertGreater(len(windows), 10)
                    self.assertTrue(all(4.5 <= row['observed_duration_s'] <= 6 for row in windows))
                    self.assertTrue(any(event['elapsed_ms'] - event['planned_elapsed_ms'] > 2500 for event in events))
                capture_report = dict(ok=True, errors=[], capture_epoch_origin_s=str(EPOCH),
                                      complete_tls_flows=['flow_0001', 'flow_0002'])
                with patch.object(audit.m16_capture, 'assess', return_value=capture_report):
                    report = audit.assess(self.folder)
                self.assertTrue(report['ok'], report['errors'])
                self.assertEqual(report['device']['alarm_fates'], dict(sent=20, dropped=6))

    def test_syn_only_capture_needs_unique_measured_timeout_evidence(self):
        """A timeout must not become a blanket exemption for incomplete TLS flows."""
        from test_m11 import packet_row
        complete = dict(syn=True, syn_ack=True, client_hello=True, server_hello_tls13=True,
                        encrypted_record_packets=3)
        tls = dict(streams={'0': complete, '1': {'syn_ack': False}, '2': complete}, decoded_mqtt_packets=0)
        raw = [packet_row(**{'tcp.stream': stream, 'frame.time_epoch': str(at), 'tcp.flags': flags,
                            'tcp.len': str(size)})
               for stream, at, flags, size in (('0', 0, '0x18', 100), ('1', 12, '0x02', 0),
                                               ('1', 14.8, '0x02', 0), ('2', 30, '0x18', 100))]
        window = dict(slot=3, start_epoch_s=11.5, end_epoch_s=17.5, observed_duration_s=5.018)
        with self.assertRaisesRegex(capture.CaptureError, 'ETIMEDOUT'):
            capture.classify_flows(raw, tls, 10, 20)
        result = capture.classify_flows(raw, tls, 10, 20, [window])
        self.assertEqual(result['outage_timeout_flows'], [dict(flow_id='flow_0002', timeout_slot=3)])
        for changes in ({'tcp.len': '7'}, {'tcp.flags': '0x12'}, {'frame.time_epoch': '19'}):
            broken = deepcopy(raw)
            broken[1].update(changes)
            with self.subTest(changes=changes), self.assertRaises(capture.CaptureError):
                capture.classify_flows(broken, tls, 10, 20, [window])

    def test_runtime_covers_burst_overflow_failure_stall_and_recovery(self):
        lines, records = self.simulate()
        result = audit.ledger(lines, 65536)
        self.assertEqual(result['max_queue'], 8)
        self.assertGreater(result['burst_queue'], 1)
        self.assertEqual(len(result['dropped']), 6)
        self.assertEqual(len(result['sent']), 20)
        self.assertIn(19, result['missed'])
        self.assertEqual({row['outcome'] for row in result['slots']},
                         {'sent', 'failed', 'disconnected', 'reconnected'})
        evidence = audit.workload_evidence(self.folder)
        self.assertGreater(evidence['tick_wraps_observed'], 1)
        delivered = audit.delivery_evidence(self.folder, result, evidence['mapping'],
                                            evidence['down_s'], evidence['up_s'])
        self.assertEqual(delivered['surviving_alarms_received'], 20)

    def test_corrupted_queue_and_receipts_fail(self):
        lines, _ = self.simulate()
        overflow = next(line for line in lines if line.startswith('M16 event=dropped '))
        with self.assertRaisesRegex(ValueError, 'oldest'):
            audit.ledger([line.replace(overflow, overflow.replace('event_id=', 'bad_event_id='))
                          for line in lines], 65536)
        reconnect_line = next(line for line in lines if line.startswith('M08 reconnect=failed '))
        with self.assertRaisesRegex(ValueError, 'one attempt'):
            audit.ledger([line for original in lines for line in
                          ([original, original] if original == reconnect_line else [original])], 65536)
        ledger = audit.ledger(lines, 65536)
        evidence = audit.workload_evidence(self.folder)
        receipts = audit.m10_evidence.rows(self.folder / 'receipts.jsonl')
        alarm = next(row for row in receipts if row.get('kind') == 'alarm')
        self.write_rows('receipts.jsonl', [row for row in receipts if row != alarm])
        with self.assertRaisesRegex(ValueError, 'message loss'):
            audit.delivery_evidence(self.folder, ledger, evidence['mapping'], evidence['down_s'], evidence['up_s'])

    def test_full_audit_requires_capture_and_coverage(self):
        self.simulate()
        evidence = dict(ok=True, errors=[], capture_epoch_origin_s=str(EPOCH),
                        complete_tls_flows=['flow_0001', 'flow_0002'])
        with patch.object(audit.m16_capture, 'assess', return_value=evidence):
            report = audit.assess(self.folder)
        self.assertTrue(report['ok'], report['errors'])
        self.assertEqual(report['device']['alarm_fates'], dict(sent=20, dropped=6))
        with patch.object(audit.m16_capture, 'assess', return_value=dict(ok=False, errors=['missing raw capture'])):
            self.assertIn('missing raw capture', audit.assess(self.folder)['errors'][0])
        log = self.folder / 'device.log'
        log.write_text(log.read_text().replace('M09 restored_config=true led_commanded=off', ''))
        self.assertFalse(audit.assess(self.folder)['ok'])

    def test_sender_timing_probes_are_joined_and_corruption_fails_closed(self):
        """Optional new diagnostics must match every serviced slot and never override a failure."""
        lines, _ = self.simulate()
        evidence = audit.workload_evidence(self.folder)
        device = audit.ledger(lines, evidence['period'])
        row = next(slot for slot in device['slots'] if slot['outcome'] == 'sent')
        diagnostic = audit.runtime_diagnostics(lines, device,
            dict(late_receipts=[dict(seq=row['seq'], slot=int(row['slot']), offset_s=1.2)]))
        self.assertTrue(diagnostic['available'])
        self.assertEqual(diagnostic['slot_calls'], len(device['slots']))
        self.assertEqual(diagnostic['late_receipt_sender_traces'][0]['call_duration_ms'], 0)
        self.assertEqual(diagnostic['late_receipt_sender_traces'][0]['heap_before_bytes'], 40000)
        older = [line for line in lines if not line.startswith('M16 timing ')]
        self.assertFalse(audit.runtime_diagnostics(older, device, dict(late_receipts=[]))['available'])
        timing = next(line for line in lines if line.startswith('M16 timing '))
        log = self.folder / 'device.log'
        log.write_text(log.read_text().replace(timing + '\n', '', 1))
        capture_report = dict(ok=True, errors=[], capture_epoch_origin_s=str(EPOCH),
                              complete_tls_flows=['flow_0001', 'flow_0002'])
        with patch.object(audit.m16_capture, 'assess', return_value=capture_report):
            result = audit.assess(self.folder)
        self.assertFalse(result['ok'])
        self.assertIn('timing probes', result['errors'][-1])

    def test_late_receipt_and_wire_packet_remain_failed_with_detailed_offsets(self):
        """Retain strict timing gates and independently report both timing failures."""
        import csv
        self.simulate()
        receipts = audit.m10_evidence.rows(self.folder / 'receipts.jsonl')
        late = next(row for row in receipts if row.get('seq') == 3)
        before = late['received_at_utc']
        late['received_at_utc'] = datetime.fromtimestamp(
            datetime.fromisoformat(before).timestamp() + 1.2, timezone.utc).isoformat()
        self.write_rows('receipts.jsonl', receipts)
        table = self.folder / 'events_private/m16-packets.csv'
        with table.open(newline='') as source:
            packets = list(csv.DictReader(source))
        original_time = datetime.fromisoformat(before).timestamp() - EPOCH
        for packet in packets:
            if abs(float(packet['timestamp_s']) - original_time) < 0.001:
                packet['timestamp_s'] = str(float(packet['timestamp_s']) + 1.2)
        with table.open('w', newline='') as output:
            writer = csv.DictWriter(output, fieldnames=capture.COLUMNS)
            writer.writeheader()
            writer.writerows(packets)
        capture_report = dict(ok=True, errors=[], capture_epoch_origin_s=str(EPOCH),
                              complete_tls_flows=['flow_0001', 'flow_0002'])
        with patch.object(audit.m16_capture, 'assess', return_value=capture_report):
            report = audit.assess(self.folder)
        self.assertFalse(report['ok'])
        self.assertEqual(len(report['errors']), 3)
        self.assertIn('seq=3 slot=4', report['errors'][0])
        self.assertIn('outside the 5 s grid', report['errors'][1])
        self.assertEqual(report['delivery']['late_receipts'][0]['seq'], 3)
        self.assertAlmostEqual(report['delivery']['late_receipts'][0]['offset_s'], 1.23, places=5)
        self.assertEqual(report['wire']['off_slot_data_packets'], 1)
        self.assertEqual(report['wire']['slots_without_packets'], [3])
        self.assertTrue(report['coverage']['overflow'])
        self.assertFalse(report['coverage']['receipt_timing'])
        self.assertFalse(report['coverage']['wire_slot_timing'])

    def test_schema_keeps_normal_six_second_spacing_and_requires_explicit_profile(self):
        document = stress.schedule(22.5, 22.0, profile=stress.LEGACY_PROFILE)
        self.assertEqual(document['total_ms'], 320000)
        self.assertEqual(len(document['steps']), 27)
        schedules.validate_schedule(document)
        normal = deepcopy(document)
        normal.pop('profile')
        with self.assertRaisesRegex(ValueError, '6000 ms'):
            schedules.validate_schedule(normal)
        document['stall_duration_ms'] = 30000
        with self.assertRaisesRegex(ValueError, 'fixed acceptance profile'):
            schedules.validate_schedule(document)

    def test_unsafe_stress_settings_are_rejected_before_hardware(self):
        config, client = self.folder / 'mosquitto.conf', self.folder / 'client.json'
        config.write_text('listener 8883\ntls_version tlsv1.3\n')
        client.write_text('{}')
        settings = control.ExperimentSettings(workload_mode='m16-stress', defense_mode='D2',
            duration_s=420, broker_executable=sys.executable, broker_config=config, client_config=client,
            capture_config=control.CaptureConfig('test', '192.0.2.1', '192.0.2.2'))
        with patch.object(control.CaptureConfig, 'validate'), patch.object(control.CaptureConfig, 'validate_client'):
            settings.validate()
        for change in (dict(duration_s=632), dict(defense_mode='B0'), dict(manage_broker=False),
                       dict(deploy_sources=False), dict(capture_config=None), dict(schedule_file=config)):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, 'M16 stress requires'):
                replace(settings, **change).validate()

    def test_capture_allows_only_payload_free_outage_refusals(self):
        def packet(stream, at, flags, size):
            return {'tcp.stream': stream, 'frame.time_epoch': str(at), 'tcp.flags': str(flags),
                    'tcp.len': str(size),
                    'ip.src': '192.0.2.2' if flags & 4 else '192.0.2.1',
                    'ip.dst': '192.0.2.1' if flags & 4 else '192.0.2.2',
                    'tcp.srcport': '8883' if flags & 4 else '40001',
                    'tcp.dstport': '40001' if flags & 4 else '8883'}
        raw = [packet('0', 0, 24, 200), packet('1', 12, 2, 0),
               packet('1', 12.01, 20, 0), packet('2', 30, 24, 200)]
        complete = dict(syn=True, syn_ack=True, client_hello=True, server_hello_tls13=True,
                        encrypted_record_packets=3)
        tls = dict(streams={'0': complete, '1': {'syn_ack': False}, '2': complete}, decoded_mqtt_packets=0)
        report = capture.classify_flows(raw, tls, 10, 20)
        self.assertEqual(report['outage_refused_flows'], ['flow_0002'])
        for key, value in (('tcp.len', '1'), ('frame.time_epoch', '25'), ('tcp.flags', '18')):
            broken = deepcopy(raw)
            broken[1][key] = value
            with self.subTest(key=key), self.assertRaises(capture.CaptureError):
                capture.classify_flows(broken, tls, 10, 20)

    def test_outage_controls_only_its_owned_broker_and_logs_both_actions(self):
        child = Mock()
        child.poll.return_value = None
        controller = SimpleNamespace(broker=child, broker_log=Mock(), output=self.folder,
                                     start_broker=Mock(), status=Mock())
        monitor = stress.BrokerOutage(controller)
        monitor.line('M10_SAMPLE ' + json.dumps(dict(elapsed_ms=115050)))
        child.terminate.assert_called_once()
        child.wait.assert_called_once_with(timeout=5)
        controller.start_broker.assert_not_called()
        monitor.line('M10_SAMPLE ' + json.dumps(dict(elapsed_ms=305050)))
        controller.start_broker.assert_called_once()
        monitor.line('M10_SAMPLE ' + json.dumps(dict(elapsed_ms=310000)))
        actions = audit.m10_evidence.rows(self.folder / 'events_private/m16-host-actions.jsonl')
        self.assertEqual([row['action'] for row in actions], ['broker_down', 'broker_up'])
        self.assertTrue(monitor.finished)

    def test_expected_publish_failure_is_allowed_only_in_stress_capture(self):
        for enabled in (False, True):
            with self.subTest(stress=enabled):
                stream = Mock()
                stream.in_waiting = 4096
                stream.read.return_value = (b'M07 publish_result=failed session_id=s seq=0\n'
                                            b'elapsed_s=0.01 valid=true\nelapsed_s=11.01 valid=true\n')
                with patch.object(runner.serial, 'Serial', return_value=stream), patch.object(runner.time, 'sleep'):
                    if enabled:
                        runner.capture('COM8', self.folder, 10, stress=Mock())
                        self.assertIn('capture_complete=true', (self.folder / 'device.log').read_text())
                    else:
                        with self.assertRaisesRegex(RuntimeError, 'runtime error'):
                            runner.capture('COM8', self.folder, 10)
                stream.close.assert_called_once()

    def test_combined_acceptance_cannot_pass_with_missing_stress_evidence(self):
        result = acceptance.assess(self.folder, self.folder / 'absent')
        self.assertFalse(result['ok'])
        self.assertFalse(result['milestone_complete'])
        with patch.object(acceptance.check_m16, 'assess', return_value=dict(ok=True)), \
                patch.object(acceptance.check_m16_stress, 'assess', return_value=dict(ok=False)):
            self.assertFalse(acceptance.assess(self.folder, self.folder)['milestone_complete'])

    def test_controller_routes_stress_and_never_uses_normal_m11_export(self):
        client, config = self.folder / 'client.json', self.folder / 'broker.conf'
        client.write_text('{}')
        config.write_text('listener 8883\n')
        settings = control.ExperimentSettings(workload_mode='m16-stress', defense_mode='D2',
            duration_s=420, broker_executable=sys.executable, broker_config=config, client_config=client,
            capture_config=control.CaptureConfig('test', '192.0.2.1', '192.0.2.2'))
        controller = control.ExperimentController(settings)

        def prepare():
            controller.schedule_document = stress.schedule(22.5, 22.0)
            controller.schedule = controller.output / 'events_private/schedule.json'

        session = Mock()
        with patch.object(control, 'ROOT', self.folder), \
                patch.object(control.CaptureConfig, 'validate'), patch.object(control.CaptureConfig, 'validate_client'), \
                patch.object(controller, 'prepare', side_effect=prepare), \
                patch.object(controller, 'audit', return_value=dict(ok=True)), \
                patch.object(control, 'CaptureSession', return_value=session), \
                patch.object(control.run_m09, 'record') as record:
            result = controller.run()
        args = record.call_args.args[0]
        self.assertEqual(args.duration_s, 442)
        self.assertIsInstance(args.m16_stress, stress.BrokerOutage)
        self.assertTrue(result['m16_stress_ok'])
        session.stop.assert_called_once()
        session.export.assert_not_called()

    def test_combiner_checks_hashes_before_marking_complete(self):
        normal = self.folder / 'normal'
        for folder in (normal / 'pcaps', normal / 'metadata_only'):
            folder.mkdir(parents=True)
        (normal / 'pcaps/traffic.pcapng').write_bytes(b'synthetic capture')
        (normal / 'metadata_only/packets.csv').write_bytes(b'synthetic metadata')
        quality = {key: hashlib.sha256((normal / name).read_bytes()).hexdigest()
                   for name, key in (('pcaps/traffic.pcapng', 'capture_sha256'),
                                     ('metadata_only/packets.csv', 'metadata_sha256'))}
        (normal / 'pcaps/quality-report.json').write_text(json.dumps(quality))
        sources = dict.fromkeys(runner.SOURCES, 'a' * 64)
        for folder in (normal, self.folder):
            (folder / 'manifest.json').write_text(json.dumps(dict(deployed_sha256=sources)))
        with patch.object(acceptance.check_m16, 'assess', return_value=dict(ok=True)), \
                patch.object(acceptance.check_m16_stress, 'assess', return_value=dict(ok=True)):
            self.assertTrue(acceptance.assess(normal, self.folder)['milestone_complete'])
            for name in ('sensor_loop.py', 'wifi.py', 'mqtt_tls.py'):
                changed = dict(sources, **{name: 'b' * 64})
                (normal / 'manifest.json').write_text(json.dumps(dict(deployed_sha256=changed)))
                report = acceptance.assess(normal, self.folder)
                self.assertFalse(report['milestone_complete'])
                self.assertIn(name, report['errors'][0])
            (normal / 'manifest.json').write_text(json.dumps(dict(deployed_sha256=sources)))
            (normal / 'pcaps/traffic.pcapng').write_bytes(b'changed')
            self.assertFalse(acceptance.assess(normal, self.folder)['milestone_complete'])

    def test_capture_audit_enforces_lifecycle_and_clears_stale_private_table(self):
        """Exercise the whole capture-audit path with synthetic dissector output."""
        from test_m11 import packet_row
        pcaps = self.folder / 'pcaps'
        pcaps.mkdir()
        (pcaps / 'traffic.pcapng').write_bytes(b'synthetic raw capture')
        self.write_rows('events_private/m16-host-actions.jsonl', [
            dict(action='broker_down', epoch_s=EPOCH + 115.1),
            dict(action='broker_up', epoch_s=EPOCH + 225.1)])
        lifecycle = dict(state='closed', forced_stop=False, returncode=0,
            stop_requested=True, ready_observed=True, recording_complete=True, packets_dropped=0,
            packets_captured=4, config=dict(interface='test', pico_ip='192.0.2.1', broker_ip='192.0.2.2'))
        path = pcaps / 'capture-lifecycle.json'
        path.write_text(json.dumps(lifecycle))
        raw = []
        for stream, at, flags, size in (('0', 0, '0x18', 100), ('1', 120, '0x02', 0),
                                        ('1', 120.01, '0x14', 0), ('2', 230, '0x18', 100)):
            raw.append(packet_row(**{'tcp.stream': stream, 'frame.time_epoch': str(EPOCH + at),
                'tcp.flags': flags, 'tcp.len': str(size), 'ip.len': str(size + 40),
                'frame.cap_len': str(size + 40), 'frame.len': str(size + 40)}))
            if flags == '0x14':
                raw[-1].update({'ip.src': '192.0.2.2', 'ip.dst': '192.0.2.1',
                                'tcp.srcport': '8883', 'tcp.dstport': '40000'})
        complete = dict(syn=True, syn_ack=True, client_hello=True, server_hello_tls13=True,
                        encrypted_record_packets=3)
        tls = dict(streams={'0': complete, '1': {'syn_ack': False}, '2': complete}, decoded_mqtt_packets=0)
        with patch.object(capture, 'tool_path', return_value='synthetic-tool'), \
                patch.object(capture, 'run_tool', return_value='synthetic version'), \
                patch.object(capture, 'field_rows', side_effect=lambda *args: raw), \
                patch.object(capture, 'tls_quality', return_value=tls):
            result = capture.assess(self.folder)
        self.assertTrue(result['ok'], result['errors'])
        self.assertEqual(result['outage_refused_flows'], ['flow_0002'])
        table = self.folder / 'events_private/m16-packets.csv'
        self.assertTrue(table.is_file())
        self.assertFalse((self.folder / 'metadata_only').exists())
        lifecycle['packets_dropped'] = 1
        path.write_text(json.dumps(lifecycle))
        self.assertFalse(capture.assess(self.folder)['ok'])
        self.assertFalse(table.exists())

    def test_gui_settings_and_stress_figure_runtime(self):
        """Select the profile through GUI settings and render only audited evidence."""
        with patch.object(sys, 'path', [str(ROOT / 'pc'), *sys.path]):
            gui = importlib.import_module('experiment_gui')
            figures = importlib.import_module('plot_m16_stress')
        client, broker = self.folder / 'client.json', self.folder / 'broker.conf'
        client.write_text('{}')
        broker.write_text('listener 8883\n')
        app = gui.ExperimentApp.__new__(gui.ExperimentApp)
        values = dict(capture_enabled=True, capture_interface='test', capture_pico_ip='192.0.2.1',
            capture_broker_ip='192.0.2.2', capture_port='8883', wireshark_dir='', port='COM8',
            broker_exe=sys.executable, broker_config=str(broker), client_config=str(client),
            duration='420', on_c='22.5', off_c='22.0', manage_broker=True, deploy=True,
            defense_mode='D2', padding_target='320', workload_mode='m16-stress',
            seed='ignored', episodes='ignored', schedule_file='')
        for name, value in values.items():
            setattr(app, name, Mock(get=Mock(return_value=value)))
        with patch.object(control.CaptureConfig, 'validate'), patch.object(control.CaptureConfig, 'validate_client'):
            settings = app.settings()
        self.assertEqual(settings.workload_mode, 'm16-stress')
        self.assertEqual(settings.schedule_document()['profile'], stress.PROFILE)
        self.simulate()
        evidence = dict(ok=True, errors=[], capture_epoch_origin_s=str(EPOCH),
                        complete_tls_flows=['flow_0001', 'flow_0002'])
        with patch.object(audit.m16_capture, 'assess', return_value=evidence):
            output = figures.render(self.folder, self.folder / 'synthetic-figures')
        self.assertGreater((output / 'stress-recovery.png').stat().st_size, 1000)
        self.assertGreater((output / 'stress-recovery.pdf').stat().st_size, 1000)
        log = self.folder / 'device.log'
        log.write_text(log.read_text().replace('M09 capture_complete=true', ''))
        with self.assertRaisesRegex(ValueError, 'did not pass'):
            figures.render(self.folder, output)


if __name__ == '__main__':
    unittest.main()
