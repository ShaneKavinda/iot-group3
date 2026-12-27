"""M11 metadata boundary and capture lifecycle; fixtures are not Pico evidence."""
import csv
import hashlib
import importlib
import io
import json
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
with patch.object(sys, 'path', [str(ROOT / 'pc'), *sys.path]):
    metadata = importlib.import_module('extract_metadata')
    tools = importlib.import_module('capture_tools')
    session = importlib.import_module('capture_session')
    runner = importlib.import_module('run_m09')
    control_fixture = importlib.import_module('verify_tls_capture')


def packet_row(**changes):
    row = dict.fromkeys(metadata.READ_FIELDS, '')
    row.update({'frame.time_epoch': '1000.000000000', 'ip.src': '192.0.2.1', 'ip.dst': '192.0.2.2',
                'tcp.srcport': '40000', 'tcp.dstport': '8883', 'tcp.stream': '12', 'ip.len': '60',
                'tcp.len': '0', 'tcp.flags': '0x0010', 'frame.cap_len': '60', 'frame.len': '60',
                'ip.flags.mf': '0', 'ip.frag_offset': '0'})
    row.update(changes)
    return row


class MetadataTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.config = tools.CaptureConfig('test', '192.0.2.1', '192.0.2.2')

    def test_allowed_schema_units_directions_ack_and_retransmissions(self):
        first = packet_row()
        second = packet_row(**{'frame.time_epoch': '1000.100000000', 'ip.src': '192.0.2.2',
            'ip.dst': '192.0.2.1', 'tcp.srcport': '8883', 'tcp.dstport': '40000',
            'tcp.analysis.retransmission': '1', 'tcp.len': '20'})
        rows, quality = metadata.normalize([first, second], self.config)
        self.assertEqual(list(rows[0]), list(metadata.COLUMNS))
        self.assertEqual(rows[1]['timestamp_s'], '0.100000000')
        self.assertEqual(rows[0]['direction'], 'pico_to_broker')
        self.assertEqual(rows[1]['direction'], 'broker_to_pico')
        self.assertEqual(rows[0]['tcp_payload_bytes'], 0)
        self.assertEqual(rows[1]['ip_length_bytes'], 60)
        self.assertEqual(rows[1]['retransmission'], 1)
        self.assertEqual(rows[0]['flow_id'], 'flow_0001')
        self.assertEqual(quality['retransmitted_packets'], 1)
        self.assertNotIn('192.0.2.', json.dumps(rows))

    def test_unknown_fields_wrong_endpoints_and_nonfinite_values_are_rejected(self):
        for changes in ({'event_id': 'secret'}, {'ip.src': '192.0.2.2'},
                        {'frame.time_epoch': 'NaN'}, {'tcp.stream': '12,13'},
                        {'ip.len': '40', 'tcp.len': '1'}, {'tcp.flags': '-1'}):
            with self.subTest(changes=changes), self.assertRaises(tools.CaptureError):
                metadata.normalize([packet_row(**changes)], self.config)
        with self.assertRaises(tools.CaptureError):
            metadata.normalize([packet_row(), packet_row(**{'frame.time_epoch': '999'})], self.config)
        with self.assertRaisesRegex(tools.CaptureError, 'forbidden'):
            metadata.field_rows('tshark', 'absent', self.config, ('mqtt.password',), {})

    def test_quality_flags_are_not_silently_removed(self):
        row = packet_row(**{'frame.cap_len': '50', 'tcp.analysis.lost_segment': '1', 'ip.flags.mf': '1'})
        packets, quality = metadata.normalize([row], self.config)
        self.assertEqual(len(packets), 1)
        for key in ('truncated_frames', 'missing_segments', 'fragmented_packets'):
            self.assertEqual(quality[key], 1)

    def test_csv_loader_rejects_application_fields_and_invalid_values(self):
        path = self.directory / 'packets.csv'
        rows, _ = metadata.normalize([packet_row()], self.config)
        def write(columns, data):
            with path.open('w', newline='') as destination:
                writer = csv.DictWriter(destination, fieldnames=columns)
                writer.writeheader()
                writer.writerows(data)
        write(metadata.COLUMNS, rows)
        self.assertEqual(len(metadata.read_metadata(path)), 1)
        write((*metadata.COLUMNS, 'alarm'), [dict(rows[0], alarm=True)])
        with self.assertRaisesRegex(tools.CaptureError, 'forbidden'):
            metadata.read_metadata(path)
        write(metadata.COLUMNS, [dict(rows[0], flow_id='192.0.2.1:8883')])
        with self.assertRaises(tools.CaptureError):
            metadata.read_metadata(path)

    def test_failed_analysis_clears_stale_features_and_reports_unknown_drops(self):
        folder = self.directory / 'metadata_only'
        folder.mkdir()
        (folder / 'packets.csv').write_text('stale previously accepted features')
        with patch.object(tools.CaptureConfig, 'validate'):
            report = metadata.extract(self.directory / 'absent.pcap', self.directory, self.config)
        self.assertFalse(report['ok'])
        self.assertIsNone(report['packets_dropped'])
        self.assertFalse((folder / 'packets.csv').exists())
        self.assertTrue((self.directory / 'pcaps/quality-report.json').exists())

    def test_tool_error_and_zero_matching_packets_are_distinct(self):
        result = subprocess.CompletedProcess([], 3, stdout='', stderr='private data')
        with patch.object(tools.subprocess, 'run', return_value=result):
            with self.assertRaisesRegex(tools.CaptureError, 'exit 3'):
                tools.run_tool(['tshark'])
        raw = self.directory / 'raw.pcap'
        raw.write_bytes(b'fixture')
        with patch.object(tools.CaptureConfig, 'validate'), \
                patch.object(metadata, 'run_tool', return_value='version'), \
                patch.object(metadata, 'tool_path', return_value='tshark'), \
                patch.object(metadata, 'field_rows', return_value=[]):
            report = metadata.extract(raw, self.directory, self.config)
        self.assertIn('Zero matching', report['errors'][0])

    def test_endpoint_validation_and_client_matching(self):
        with patch.object(tools, 'tool_path', return_value='tool'):
            self.config.validate()
            for pico in ('192.0.2.2', '::1', '0.0.0.0', '192.0.2.1 or tcp', '224.0.0.1'):
                with self.assertRaises(tools.CaptureError):
                    tools.CaptureConfig('test', pico, '192.0.2.2').validate()
        path = self.directory / 'client.json'
        path.write_text(json.dumps({'mqtt': {'host': '192.0.2.2', 'port': 8883}}))
        self.config.validate_client(path)
        path.write_text(json.dumps({'mqtt': {'host': '192.0.2.2', 'port': 9999}}))
        with self.assertRaises(tools.CaptureError):
            self.config.validate_client(path)

    def test_incomplete_or_dropped_capture_never_releases_features(self):
        raw = self.directory / 'raw.pcap'
        raw.write_bytes(b'fixture')
        lifecycle = {'state': 'closed', 'forced_stop': False, 'returncode': 0, 'stop_requested': True,
                     'ready_observed': True, 'recording_complete': True, 'packets_dropped': 0,
                     'packets_captured': 1}
        def fields(tool, capture, config, names, env, display_filter=None):
            return [packet_row()] if names == metadata.READ_FIELDS else [{'frame.number': '1'}]
        with patch.object(tools.CaptureConfig, 'validate'), \
                patch.object(metadata, 'run_tool', return_value='version'), \
                patch.object(metadata, 'tool_path', return_value='tshark'), \
                patch.object(metadata, 'field_rows', side_effect=fields), \
                patch.object(metadata, 'tls_quality', return_value={'ok': True}):
            self.assertTrue(metadata.extract(raw, self.directory, self.config, lifecycle)['ok'])
            for changes in ({'packets_dropped': 1}, {'packets_dropped': None}, {'forced_stop': True},
                            {'state': 'failed'}, {'ready_observed': False}, {'recording_complete': False},
                            {'packets_captured': 2}):
                with self.subTest(changes=changes):
                    report = metadata.extract(raw, self.directory, self.config, dict(lifecycle, **changes))
                    self.assertFalse(report['ok'])
                    self.assertFalse((self.directory / 'metadata_only/packets.csv').exists())

    def test_input_capture_cannot_be_overwritten_by_output(self):
        path = self.directory / 'metadata_only/packets.csv'
        path.parent.mkdir()
        path.write_bytes(b'user input')
        with self.assertRaises(tools.CaptureError):
            metadata.extract(path, self.directory, self.config)
        self.assertEqual(path.read_bytes(), b'user input')


class CaptureLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.output = Path(self.temp.name)

    def test_capture_failure_prevents_boot_and_restores_configuration(self):
        backup = self.output / 'config.before.private.py'
        backup.write_bytes(b'original config')
        digest = hashlib.sha256(backup.read_bytes()).hexdigest()
        packet_capture = Mock()
        packet_capture.start.side_effect = tools.CaptureError('interface unavailable')
        args = SimpleNamespace(port='COM8', output=self.output, config=self.output / 'client.json',
                               packet_capture=packet_capture, duration_s=632)
        subscriber = Mock()
        subscriber.poll.side_effect = lambda: (self.output / 'subscriber.log').write_text('M07 subscriber_ready') and None
        with patch.object(runner, 'provision'), \
                patch.object(runner, 'remote', side_effect=['', digest, '']), \
                patch.object(runner.subprocess, 'Popen', return_value=subscriber), \
                patch.object(runner, 'capture') as capture, self.assertRaises(tools.CaptureError):
            runner.record(args)
        capture.assert_not_called()
        packet_capture.stop.assert_called_once()
        subscriber.terminate.assert_called_once()
        self.assertIn('restored_config=true', (self.output / 'device.log').read_text())

    def test_normal_order_is_capture_ready_boot_drain_restore_then_close(self):
        backup = self.output / 'config.before.private.py'
        backup.write_bytes(b'original config')
        digest = hashlib.sha256(backup.read_bytes()).hexdigest()
        events = []
        packet_capture = Mock(lifecycle={})
        packet_capture.start.side_effect = lambda callback: events.append('ready')
        def closed():
            self.assertIn('restored_config=true', (self.output / 'device.log').read_text())
            events.append('closed')
        packet_capture.stop.side_effect = closed
        args = SimpleNamespace(port='COM8', output=self.output, config=self.output / 'client.json',
                               packet_capture=packet_capture, duration_s=632)
        subscriber = Mock()
        subscriber.poll.side_effect = lambda: (self.output / 'subscriber.log').write_text('M07 subscriber_ready') and None
        with patch.object(runner, 'provision'), \
                patch.object(runner, 'remote', side_effect=['', digest, '']), \
                patch.object(runner.subprocess, 'Popen', return_value=subscriber), \
                patch.object(runner, 'capture', side_effect=lambda *args: events.append('boot')), \
                patch.object(runner.time, 'monotonic', side_effect=[0, 16]), \
                patch.object(runner.time, 'sleep'):
            runner.record(args)
        self.assertEqual(events, ['ready', 'boot', 'closed'])
        self.assertTrue(packet_capture.lifecycle['recording_complete'])

    def test_capture_death_interrupts_device_and_closes_serial(self):
        stream = Mock()
        packet_capture = Mock()
        packet_capture.check_running.side_effect = tools.CaptureError('capture exited')
        with patch.object(runner.serial, 'Serial', return_value=stream), self.assertRaises(tools.CaptureError):
            runner.capture('COM8', self.output, 632, packet_capture=packet_capture)
        stream.read.assert_not_called()
        stream.write.assert_called_once_with(b'\r\x03\x03')
        stream.close.assert_called_once()

    def test_pico_address_mismatch_aborts_capture(self):
        stream = Mock()
        stream.in_waiting = 4096
        stream.read.return_value = b'Pico IP: 192.0.2.99\n'
        packet_capture = Mock()
        packet_capture.config.pico_ip = '192.0.2.1'
        with patch.object(runner.serial, 'Serial', return_value=stream), \
                patch.object(runner.time, 'sleep'), self.assertRaisesRegex(RuntimeError, 'different IP'):
            runner.capture('COM8', self.output, 632, packet_capture=packet_capture)
        self.assertNotIn('capture_complete', (self.output / 'device.log').read_text())
        stream.close.assert_called_once()

    def test_capture_worker_is_stopped_and_lifecycle_persisted(self):
        capture = session.CaptureSession(self.output, tools.CaptureConfig('test', '192.0.2.1', '192.0.2.2'), 60)
        capture.process = Mock(returncode=0)
        capture.worker_log = Mock()
        with patch.object(capture, 'worker_status', return_value={'state': 'closed'}):
            capture.stop()
            capture.stop()
        capture.process.wait.assert_called_once_with(timeout=18)
        capture.worker_log.close.assert_called_once()
        self.assertTrue((self.output / 'pcaps/stop.request').is_file())
        self.assertEqual(json.loads((self.output / 'pcaps/capture-lifecycle.json').read_text())['state'], 'closed')


try:
    TSHARK = tools.tool_path('tshark')
except tools.CaptureError:
    TSHARK = None


@unittest.skipUnless(TSHARK, 'TShark unavailable')
class MetadataRuntimeTests(unittest.TestCase):
    def test_mixed_flow_capture_only_selects_intended_packets(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            capture = directory / 'mixed.pcap'
            control_fixture.write_control(capture, {'private fixture': 'must-never-be-a-feature'})
            original = capture.read_bytes()
            records, position = [], 24
            while position < len(original):
                _, _, size, _ = struct.unpack('<IIII', original[position:position + 16])
                records.append(original[position + 16:position + 16 + size])
                position += 16 + size
            packets = list(records)
            for source, target in ((b'\xc0\x00\x02\x02', b'\xc0\x00\x02\x02'),
                                   (b'\xcb\x00\x71\x01', b'\xcb\x00\x71\x02')):
                for record in records:
                    packet = bytearray(record)
                    packet[12:16], packet[16:20] = source, target
                    packets.append(bytes(packet))
            with capture.open('wb') as destination:
                destination.write(original[:24])
                for index, packet in enumerate(packets):
                    destination.write(struct.pack('<IIII', 1, index * 1000, len(packet), len(packet)))
                    destination.write(packet)
            config = tools.CaptureConfig('', '192.0.2.1', '192.0.2.2')
            env = tools.isolated_environment(directory)
            raw = metadata.field_rows(TSHARK, capture, config, metadata.READ_FIELDS, env)
            rows, quality = metadata.normalize(raw, config)
            self.assertEqual(len(rows), 5)
            self.assertEqual(quality['flow_count'], 1)
            self.assertNotIn('must-never-be-a-feature', json.dumps(rows))
            self.assertNotIn('192.0.2.', json.dumps(rows))
            self.assertEqual(len(metadata.field_rows(TSHARK, capture, config, ('frame.number',), env, 'frame')), 15)
            report = metadata.extract(capture, directory, config)
            self.assertFalse(report['ok'])
            self.assertEqual(report['excluded_frames'], 10)
            self.assertFalse((directory / 'metadata_only/packets.csv').exists())


if __name__ == '__main__':
    unittest.main()
