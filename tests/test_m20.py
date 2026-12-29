"""M20 host orchestration tests; hardware and packet extraction are mocked."""
import importlib
from datetime import datetime, timezone
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
with patch.object(sys, 'path', [str(ROOT / 'pc'), *sys.path]):
    common = importlib.import_module('m20_common')
    runner = importlib.import_module('run_m20')
    builder = importlib.import_module('build_phase4_dataset')
    checker = importlib.import_module('check_m20')


class M20Tests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=ROOT / 'data')
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.path = self.directory / 'state.json'

    def prepare(self):
        protocol, reservation, reserved = common.frozen()
        rows = [dict(row, status='pending', attempts=[]) for row in reservation['assignments']]
        state = dict(schema_version=1, purpose='m20-final', assignments=rows,
            protocol_sha256=common.sha(common.PROTOCOL), reservations_sha256=common.sha(reserved),
            template_sha256=common.sha(common.TEMPLATE), configuration_checksums={})
        common.store(self.path, state)
        return state, protocol

    def simulate(self, fail=False, interrupt=False, **kwargs):
        protocol = common.frozen()[0]
        calls = []

        def controller(settings, notify):
            folder = self.directory / ('run_' + str(len(list(self.directory.glob('run_*')))))
            folder.mkdir()
            calls.append(folder)

            def run():
                notify('output', str(folder))
                if interrupt:
                    raise KeyboardInterrupt('operator stopped')
                return dict(status='failed' if fail else 'captured', m11_ok=not fail)
            return SimpleNamespace(run=run, output=folder)

        with patch.object(common, 'settings_for', return_value=SimpleNamespace(validate=lambda: None, port='mock')), \
                patch.object(common.pilots, 'source_hashes', return_value=protocol['source_sha256']), \
                patch.object(common, 'config_hashes', return_value={}), \
                patch.object(runner, 'observe'), \
                patch.object(runner, 'remote', return_value=(
                    'M04 platform=rp2\nM04 firmware=3.4.0; MicroPython v1.29.0-dirty on 2026-12-07\n'
                    'M04 umqtt_simple=1.7.0\nM04 mbedtls=Mbed TLS 3.6.6')), \
                patch.object(runner, 'ExperimentController', side_effect=controller), \
                patch.object(common, 'review', side_effect=lambda p, r, f, o: dict(session_id=f.name)), \
                patch.object(common, 'manifest_for', return_value={'simulated': True}):
            return runner.collect(self.path, **kwargs), calls

    def test_default_block_and_resume_all_preserve_order(self):
        initial, _ = self.prepare()
        state, calls = self.simulate()
        self.assertEqual(len(calls), 4)
        self.assertTrue(all(r['status'] == 'accepted' for r in state['assignments'][:4]))
        state, calls = self.simulate(all_blocks=True)
        self.assertEqual(len(calls), 28)
        self.assertTrue(all(r['status'] == 'accepted' for r in state['assignments']))
        self.assertEqual([r['assignment_id'] for r in initial['assignments']],
                         [r['assignment_id'] for r in state['assignments']])
        self.assertEqual(len({r['attempts'][0]['session_id'] for r in state['assignments']}), 32)

    def test_failure_requires_explicit_retry_and_retains_attempt(self):
        self.prepare()
        with self.assertRaises(ValueError):
            self.simulate(fail=True)
        self.assertEqual(common.read(self.path)['assignments'][0]['status'], 'rejected')
        with self.assertRaisesRegex(ValueError, 'retry'):
            self.simulate()
        state, _ = self.simulate(retry=True, reason='Reviewed mock failure')
        attempts = state['assignments'][0]['attempts']
        self.assertEqual([a['status'] for a in attempts], ['rejected', 'accepted'])
        self.assertTrue(attempts[0]['error'])
        self.assertEqual(attempts[1]['retry_reason'], 'Reviewed mock failure')

    def test_interrupt_persists_and_unlocks(self):
        self.prepare()
        with self.assertRaises(KeyboardInterrupt):
            self.simulate(interrupt=True)
        self.assertEqual(common.read(self.path)['assignments'][0]['status'], 'interrupted')
        self.assertFalse(self.path.with_suffix('.lock').exists())

    def test_lock_excludes_second_collector(self):
        with runner.locked(self.path):
            with self.assertRaisesRegex(ValueError, 'locked'):
                with runner.locked(self.path):
                    self.fail('second lock acquired')

    def test_split_tampering_rejected(self):
        state, _ = self.prepare()
        state['assignments'][0]['split'] = 'tampered'
        common.store(self.path, state)
        with self.assertRaisesRegex(ValueError, 'split'):
            common.load_state(self.path)

    def test_incomplete_assignment_cannot_build_or_pass_audit(self):
        state, protocol = self.prepare()
        with self.assertRaisesRegex(ValueError, 'accepted'):
            builder.verify_attempt(protocol, state, state['assignments'][0], self.directory / 'out')
        self.assertFalse(checker.assess(self.path, self.directory)['ok'])

    def test_versions_parsed_from_device_key_value_output(self):
        self.prepare()
        self.simulate()
        versions = common.read(self.directory / 'attempts/block_06_D1/attempt_001/versions.json')
        self.assertEqual(versions['firmware'], '3.4.0; MicroPython v1.29.0-dirty on 2026-12-07')
        self.assertEqual(versions['mqtt_client'], '1.7.0')
        self.assertEqual(versions['tls_library'], 'Mbed TLS 3.6.6')

    def test_network_freshness_interface_and_context(self):
        def snapshot(epoch):
            return dict(observed_utc=datetime.fromtimestamp(epoch, timezone.utc).isoformat(),
                smps='No SMPS', capture_interface='test', ap='AP', channel='6', location='bench')
        before, after = snapshot(990), snapshot(1110)
        common.network_check(before, after, dict(interface='TEST'), 1000, 1100)
        for key, value in [('smps', 'Auto'), ('capture_interface', 'wrong'), ('ap', ''),
                           ('observed_utc', snapshot(700)['observed_utc'])]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                common.network_check(dict(before, **{key: value}), after, dict(interface='test'), 1000, 1100)
        with self.assertRaisesRegex(ValueError, 'changed'):
            common.network_check(before, dict(after, channel='11'), dict(interface='test'), 1000, 1100)

    def test_build_and_independent_audit_detect_feature_tampering(self):
        state, protocol = self.prepare()
        for row in state['assignments']:
            row.update(status='accepted', attempts=[dict(status='accepted', manifest_sha256='mock')])
        common.store(self.path, state)

        def verify(p, s, row, output):
            output.mkdir(parents=True)
            reviewed = dict(session_id=row['assignment_id'], windows=[], labels=[],
                            prevalence=dict(positive=1, negative=1))
            manifest = dict(run_directory=row['assignment_id'],
                            versions=dict(firmware='1', mqtt_client='1', tls_library='1', tshark='1'))
            return reviewed, manifest

        dataset = self.directory / 'dataset'
        with patch.object(builder, 'verify_attempt', side_effect=verify):
            result = builder.build(self.path, dataset)
            self.assertEqual(len(result['records']), 32)
            self.assertTrue(checker.assess(self.path, dataset)['ok'])
            features = dataset / result['records'][0]['features']
            features.write_text('tampered', encoding='utf-8')
            self.assertFalse(checker.assess(self.path, dataset)['ok'])

    def test_accepted_manifest_tampering_fails_before_review(self):
        state, protocol = self.prepare()
        manifest = self.directory / 'manifest.json'
        common.store(manifest, {})
        row = dict(state['assignments'][0], status='accepted', attempts=[dict(number=1,
            status='accepted', manifest=str(manifest), manifest_sha256='wrong')])
        with patch.object(common, 'review') as review:
            with self.assertRaisesRegex(ValueError, 'hash changed'):
                builder.verify_attempt(protocol, state, row, self.directory / 'review')
            review.assert_not_called()

    def test_pilot_rejected_before_scientific_processing(self):
        _, protocol = self.prepare()
        folder = self.directory / 'pilot'
        folder.mkdir()
        common.store(folder / 'manifest.json', {})
        (folder / 'pilot-assignment.json').touch()
        with patch.object(common, 'extract') as extract:
            with self.assertRaisesRegex(ValueError, 'Pilot'):
                common.review(protocol, {}, folder, self.directory / 'review')
            extract.assert_not_called()

    def test_excluded_evidence_seal_detects_mutation(self):
        attempt_dir = self.directory / 'attempt'
        attempt_dir.mkdir()
        evidence = attempt_dir / 'network.json'
        common.store(evidence, {'value': 1})
        attempt = dict(directory=str(attempt_dir), run_directory=None)
        seal = common.failure_evidence(attempt)
        common.store(evidence, {'value': 2})
        self.assertNotEqual(seal, common.failure_evidence(attempt))


if __name__ == '__main__':
    unittest.main()
