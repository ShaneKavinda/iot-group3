"""Synthetic run fixtures exercise evidence auditing, not physical hardware."""
import csv
import hashlib
import importlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
with patch.object(sys, 'path', [str(ROOT / 'pc'), *sys.path]):
    evidence = importlib.import_module('m15_evidence')
    checker = importlib.import_module('check_m15')
    metadata = importlib.import_module('extract_metadata')


class RecordedEvidenceTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.b0 = self.make_run('B0')
        self.d1 = self.make_run('D1')

    def make_run(self, mode):
        run = self.root / mode
        run.mkdir(exist_ok=True)
        (run / 'metadata_only').mkdir(exist_ok=True)
        (run / 'pcaps').mkdir(exist_ok=True)
        manifest = dict(defense_mode=mode, padding_target_bytes=320 if mode == 'D1' else None,
                        deployed_sha256={name: hashlib.sha256(name.encode()).hexdigest()
                                         for name in evidence.REQUIRED_SOURCES})
        (run / 'manifest.json').write_text(json.dumps(manifest))
        receipts, lines = [], ['elapsed_s=0 free_heap_bytes=12000',
                              'M08 diag free_heap_bytes=11000',
                              'alarm_transition=activated', 'alarm_transition=cleared']
        for seq, kind in enumerate(('telemetry', 'alarm', 'alarm')):
            length = 320 if mode == 'D1' else (180 if kind == 'telemetry' else 245)
            event = 'session-e{:06d}'.format(seq) if kind == 'alarm' else 'none'
            lines.append(f'M07 publish_attempt session_id=session seq={seq} kind={kind} '
                         f'event_id={event} topic=iot/group3/sensor qos=0 '
                         f'payload_bytes={length} defense_mode={mode}')
            receipts.append(dict(session_id='session', seq=seq, kind=kind, valid=True,
                                 retained=False, topic='iot/group3/sensor', payload_bytes=length,
                                 event_id=None if kind == 'telemetry' else event))
        lines.append('M09 capture_complete=true')
        (run / 'device.log').write_text('\n'.join(lines))
        (run / 'receipts.jsonl').write_text('\n'.join(json.dumps(row) for row in receipts))
        packets = run / 'metadata_only/packets.csv'
        with packets.open('w', newline='') as stream:
            writer = csv.writer(stream)
            writer.writerow(metadata.COLUMNS)
            for index, length in enumerate((480, 480, 600)):
                writer.writerow((index, 'flow_0001', 'pico_to_broker', length, length - 40, 24, 0))
            writer.writerow((3, 'flow_0001', 'broker_to_pico', 40, 0, 16, 0))
        quality = dict(ok=True, tls={'ok': True},
                       metadata_sha256=hashlib.sha256(packets.read_bytes()).hexdigest())
        (run / 'pcaps/quality-report.json').write_text(json.dumps(quality))
        return run

    def test_pair_reports_measured_layers_and_sampled_heap(self):
        result = evidence.compare_runs(self.b0, self.d1, 320)
        self.assertTrue(result['ok'])
        self.assertEqual(result['d1']['application_payload_bytes']['alarm'], {'320': 2})
        self.assertEqual(result['b0']['application_payload_bytes']['telemetry'], {'180': 1})
        self.assertEqual(result['d1']['outbound_data_ip_length_bytes'], {'480': 2, '600': 1})
        self.assertEqual(result['d1']['sampled_free_heap_bytes']['minimum'], 11000)

    def test_missing_or_inconsistent_evidence_fails(self):
        def append(path, text):
            path.write_text(path.read_text() + text)

        corruptions = (
            ('device.log', lambda path: append(path, '\nM07 publish_result=failed')),
            ('device.log', lambda path: path.write_text(path.read_text().replace(
                'M09 capture_complete=true', ''))),
            ('device.log', lambda path: path.write_text(path.read_text().replace(
                'free_heap_bytes=', 'missing_heap='))),
            ('device.log', lambda path: path.write_text(path.read_text().replace(
                'alarm_transition=cleared', ''))),
            ('receipts.jsonl', lambda path: path.write_text(path.read_text().replace(
                '"payload_bytes": 320', '"payload_bytes": 319'))),
            ('receipts.jsonl', lambda path: path.write_text(path.read_text().splitlines()[0])),
            ('receipts.jsonl', lambda path: append(path, '\n' + path.read_text().splitlines()[0])),
            ('metadata_only/packets.csv', lambda path: append(path, '\n')),
            ('pcaps/quality-report.json', lambda path: path.write_text('{"ok": false}')),
            ('manifest.json', lambda path: path.write_text('{"defense_mode": "B0"}')),
        )
        for name, corrupt in corruptions:
            with self.subTest(name=name, corruption=corrupt):
                self.make_run('D1')
                corrupt(self.d1 / name)
                with self.assertRaises((ValueError, KeyError)):
                    evidence.compare_runs(self.b0, self.d1, 320)

    def test_cli_requires_pair_and_preserves_failure_exit(self):
        output = self.root / 'summary.json'
        with patch.object(sys, 'path', [str(ROOT / 'pc'), *sys.path]):
            self.assertEqual(checker.main(['--b0-run', str(self.b0), '--d1-run', str(self.d1),
                                           '--output', str(output)]), 0)
            self.assertTrue(json.loads(output.read_text())['recorded_run_evidence']['ok'])
            with self.assertRaises(SystemExit) as error:
                checker.main(['--d1-run', str(self.d1), '--output', str(output)])
            self.assertEqual(error.exception.code, 2)
            (self.d1 / 'receipts.jsonl').unlink()
            self.assertEqual(checker.main(['--b0-run', str(self.b0), '--d1-run', str(self.d1),
                                           '--output', str(self.root / 'failed.json')]), 1)
            self.assertFalse((self.root / 'failed.json').exists())

    def test_pair_rejects_changed_publication_contract_or_source_versions(self):
        log = self.d1 / 'device.log'
        log.write_text(log.read_text().replace('qos=0', 'qos=1'))
        with self.assertRaisesRegex(ValueError, 'topic and QoS'):
            evidence.compare_runs(self.b0, self.d1, 320)
        self.make_run('D1')
        path = self.d1 / 'manifest.json'
        manifest = json.loads(path.read_text())
        manifest['deployed_sha256']['defense.py'] = '0' * 64
        path.write_text(json.dumps(manifest))
        with self.assertRaisesRegex(ValueError, 'source hashes'):
            evidence.compare_runs(self.b0, self.d1, 320)


if __name__ == '__main__':
    unittest.main()
