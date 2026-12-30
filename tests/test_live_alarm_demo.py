"""Synthetic packet-clock, frozen-model and live-process lifecycle checks."""
from copy import deepcopy
from decimal import Decimal
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'pc'))
from capture_tools import CaptureConfig, CaptureError
from extract_metadata import READ_FIELDS, normalize
from live_alarm_inference import FrozenAlarmModels, LiveWindows
import live_alarm_capture as capture
import m20_common as common


def packet(epoch, flags='0x0010', stream='0', length=60):
    row = dict.fromkeys(READ_FIELDS, '')
    row.update({'frame.time_epoch': str(epoch), 'ip.src': '192.0.2.2', 'ip.dst': '192.0.2.1',
        'tcp.srcport': '45000', 'tcp.dstport': '8883', 'tcp.stream': stream,
        'ip.len': str(length), 'tcp.len': str(length - 40), 'tcp.flags': flags,
        'frame.cap_len': str(length + 14), 'frame.len': str(length + 14),
        'ip.flags.mf': '0', 'ip.frag_offset': '0'})
    return row


class WindowTests(unittest.TestCase):
    def setUp(self):
        self.config = CaptureConfig(interface='1', pico_ip='192.0.2.2', broker_ip='192.0.2.1')
        self.models = Mock(rules=dict(window_s=5, warmup_s=15, analysis_s=600, burst_gap_s=.25))
        self.models.predict.side_effect = lambda mode, features: dict(primary='rule',
            predicted_transition=int(features['pico_to_broker_packet_count'] > 1), detectors=dict(rule=0))
        self.engine = LiveWindows(self.config, self.models, 'B0')

    def test_wait_for_syn_then_half_open_windows_and_grace(self):
        self.engine.ingest(packet(99))
        self.assertEqual(self.engine.advance(200), [])
        for raw in (packet(100, '0x0002'), packet('114.9'), packet(115), packet(119), packet(120)):
            self.engine.ingest(raw)
        self.assertEqual(self.engine.advance('120.999'), [])
        result = self.engine.advance(121)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]['features']['pico_to_broker_packet_count'], 2)
        self.assertEqual(result[0]['predicted_transition'], 1)
        self.assertTrue(result[0]['provisional'])
        self.assertEqual(result[0]['end_s'], 20)
        self.assertNotIn('event_id', self.models.predict.call_args.args[1])

    def test_empty_windows_retransmissions_and_limit(self):
        self.engine.ingest(packet(100, '0x0002'))
        rows = self.engine.advance(126)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]['features']['pico_to_broker_packet_count'], 0)
        self.assertIsNone(rows[0]['features']['pico_to_broker_ip_length_mean_bytes'])
        self.assertEqual(len(self.engine.advance(10000)), 118)
        self.assertEqual(self.engine.advance(10001), [])
        fresh = LiveWindows(self.config, self.models, 'D1')
        fresh.ingest(packet(100, '0x0002'))
        retransmission = packet(116)
        retransmission['tcp.analysis.retransmission'] = '1'
        fresh.ingest(retransmission)
        self.assertEqual(fresh.advance(121)[0]['features']['pico_to_broker_packet_count'], 1)

    def test_short_demo_excludes_cleanup_tail_from_predictions(self):
        short = LiveWindows(self.config, self.models, 'B0', end_s=90)
        short.ingest(packet(100, '0x0002'))
        self.assertEqual(len(short.advance(191)), 15)
        self.assertEqual(short.emitted[0]['start_s'], 15)
        self.assertEqual(short.emitted[-1]['end_s'], 90)
        self.assertEqual(short.advance(210), [])
        self.assertEqual(short.advance(10000), [])
        with self.assertRaisesRegex(ValueError, 'complete feature window'):
            LiveWindows(self.config, self.models, 'B0', end_s=19)

    def test_late_packet_and_reconnect_invalidate(self):
        self.engine.ingest(packet(100, '0x0002'))
        self.engine.ingest(packet(119))
        self.engine.advance(121)
        with self.assertRaisesRegex(CaptureError, 'after its window'):
            self.engine.ingest(packet('119.5'))
        with self.assertRaises(CaptureError):
            self.engine.advance(126)
        fresh = LiveWindows(self.config, self.models, 'D2')
        fresh.ingest(packet(100, '0x0002'))
        with self.assertRaisesRegex(CaptureError, 'reconnected'):
            fresh.ingest(packet(102, '0x0002', stream='1'))

    def test_reconcile_requires_matching_final_features(self):
        raw = [packet(100, '0x0002'), packet(116)]
        for row in raw:
            self.engine.ingest(row)
        self.engine.advance(121)
        final, _ = normalize(raw + [packet(126)], self.config)
        self.assertEqual(self.engine.reconcile(final), 1)
        changed, _ = normalize(raw + [packet(118), packet(126)], self.config)
        with self.assertRaisesRegex(CaptureError, 'differ'):
            self.engine.reconcile(changed)
        with self.assertRaisesRegex(CaptureError, 'span'):
            self.engine.reconcile(final[:-1])

    def test_model_boundary_rejects_ids_and_uses_fitted_detectors(self):
        models = FrozenAlarmModels.__new__(FrozenAlarmModels)
        models.bundles = {'B0': dict(primary='logistic_combined', selected={
            name: dict(config={}) for name in ('rule', 'logistic_count_timing', 'logistic_size', 'logistic_combined')},
            models={name: Mock() for name in ('logistic_count_timing', 'logistic_size', 'logistic_combined')})}
        from make_windows import FEATURE_COLUMNS
        features = dict.fromkeys(FEATURE_COLUMNS, 0)
        with patch('live_alarm_inference.rule_predict', return_value=np.array([0])), \
                patch('live_alarm_inference.logistic_predict', return_value=np.array([1])) as fitted:
            self.assertEqual(models.predict('B0', features)['predicted_transition'], 1)
            self.assertEqual(fitted.call_count, 3)
            self.assertEqual(fitted.call_args.args[1].shape, (1, 20))
        features['event_id'] = 'private'
        with self.assertRaisesRegex(ValueError, 'forbidden'):
            models.predict('B0', features)


class CaptureTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='live-demo-test-', dir=common.ROOT / 'data')
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.config = CaptureConfig('1', '192.0.2.2', '192.0.2.1')
        self.models = Mock(rules=dict(window_s=5, warmup_s=15, analysis_s=600, burst_gap_s=.25), binding={})
        self.models.predict.return_value = dict(primary='rule', predicted_transition=0, detectors=dict(rule=0))
        self.notify = Mock()
        self.preview = capture.LiveAlarmPreview(self.config, self.models, 'B0', self.root / 'live', self.notify)

    def test_command_is_line_buffered_metadata_only(self):
        config = CaptureConfig('1', '192.0.2.2', '192.0.2.1')
        with patch.object(capture, 'tool_path', return_value='tshark'):
            argv = capture.command(config)
        self.assertIn('-l', argv)
        self.assertNotIn('-2', argv)
        self.assertEqual([argv[i + 1] for i, value in enumerate(argv) if value == '-e'], list(READ_FIELDS))
        self.assertNotIn('mqtt', ' '.join(argv))

    def test_bad_field_header_and_unexpected_process_exit(self):
        import io
        self.preview.directory.mkdir()
        self.preview.process = Mock(stdout=io.StringIO('forbidden\n'))
        self.preview.read_packets()
        self.assertIn('schema', self.preview.error)
        self.preview.error = None
        self.preview.process.poll.return_value = 1
        self.preview.run()
        self.assertIn('exited', self.preview.error)
        self.assertIsNotNone(self.preview.engine.invalid)
        self.assertIn('INVALID', self.notify.call_args.args[0])

    def test_queue_overflow_is_not_interpreted_as_empty_traffic(self):
        import csv
        import io
        import queue
        text = io.StringIO()
        writer = csv.DictWriter(text, fieldnames=READ_FIELDS, delimiter='\t')
        writer.writeheader()
        writer.writerows([packet(100, '0x0002'), packet(116)])
        self.preview.directory.mkdir()
        self.preview.process = Mock(stdout=io.StringIO(text.getvalue()))
        self.preview.queue = queue.Queue(maxsize=1)
        self.preview.read_packets()
        self.assertIn('overflow', self.preview.error)

    def test_final_independent_metadata_and_anchor_are_required(self):
        self.preview.directory.mkdir()
        (self.preview.directory / 'raw-metadata.jsonl').write_text('{}\n', encoding='utf-8')
        (self.preview.directory / 'predictions.jsonl').write_text('{}\n', encoding='utf-8')
        raw = [packet(100, '0x0002'), packet(116)]
        for row in raw:
            self.preview.engine.ingest(row)
        self.preview.engine.advance(121)
        (self.root / 'pcaps').mkdir()
        common.store(self.root / 'session.json', dict(status='captured', m11_ok=True))
        quality = dict(ok=True, capture_epoch_origin_s='100', capture_sha256='saved-capture')
        common.store(self.root / 'pcaps/quality-report.json', quality)
        packets, _ = normalize(raw + [packet(126)], self.config)
        with patch.object(capture, 'read_metadata', return_value=packets):
            report = self.preview.finish(self.root)
            self.assertTrue(report['metadata_replay_verified'])
            self.assertFalse(report['provisional'])
            quality['capture_epoch_origin_s'] = '101'
            common.store(self.root / 'pcaps/quality-report.json', quality)
            self.assertFalse(self.preview.finish(self.root)['metadata_replay_verified'])

    def test_cancellation_keeps_previous_results_provisional(self):
        self.preview.directory.mkdir()
        common.store(self.root / 'session.json', dict(status='stopped', m11_ok=False))
        (self.root / 'pcaps').mkdir()
        common.store(self.root / 'pcaps/quality-report.json', dict(ok=False))
        result = self.preview.finish(self.root)
        self.assertFalse(result['metadata_replay_verified'])
        self.assertTrue(result['provisional'])
        self.assertTrue(result['errors'])

    def test_stop_terminates_only_owned_process_tree(self):
        import io
        self.preview.process = Mock(stdout=io.StringIO(), pid=12345)
        self.preview.process.poll.return_value = None
        self.preview.stderr = io.StringIO()
        with patch.object(capture.sys, 'platform', 'win32'), patch.object(capture.subprocess, 'run') as kill:
            self.preview.stop()
            self.preview.stop()
        self.assertEqual(kill.call_count, 1)
        self.assertEqual(kill.call_args.args[0], ['taskkill', '/PID', '12345', '/T', '/F'])
        self.assertTrue(self.preview.stopping.is_set())
        self.preview.process.wait.assert_called_once()

    def test_real_subprocess_stream_emits_and_cleans_up(self):
        # A local Python producer exercises real pipes/threads; no NIC or device.
        self.models.rules.update(window_s=.05, warmup_s=0, analysis_s=.15)
        self.preview.engine = LiveWindows(self.config, self.models, 'B0', grace_s=.2)
        script = ('import csv,sys,time,json\n'
            'rows=json.loads(sys.argv[1]);base=time.time()\n'
            'writer=csv.DictWriter(sys.stdout,fieldnames=list(rows[0]),delimiter=chr(9))\n'
            'writer.writeheader()\n'
            'for row in rows:\n'
            ' row["frame.time_epoch"]=str(base+float(row["frame.time_epoch"]))\n'
            ' writer.writerow(row)\n'
            'sys.stdout.flush();time.sleep(5)\n')
        rows = [packet(0, '0x0002'), packet('.02'), packet('.06'), packet('.16')]
        argv = [sys.executable, '-u', '-c', script, json.dumps(rows)]
        try:
            with patch.object(capture, 'command', return_value=argv), \
                    patch.object(CaptureConfig, 'validate'):
                self.preview.start()
            self.assertTrue(self.preview.engine.emitted)
            self.assertIsNone(self.preview.error)
            self.assertTrue((self.preview.directory / 'predictions.jsonl').is_file())
        finally:
            self.preview.stop()
        self.assertIsNotNone(self.preview.process.poll())
        self.assertFalse(self.preview.worker.is_alive())
        self.assertFalse(self.preview.reader.is_alive())
