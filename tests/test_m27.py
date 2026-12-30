"""Fail-closed checks for the independent peer evidence requirement."""
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'pc'))
import check_m27
import m20_common as common


class PeerTests(unittest.TestCase):
    def test_absence_does_not_pass_gate(self):
        result = check_m27.peer_check(None)
        self.assertFalse(result['ok'])
        self.assertEqual(result['status'], 'not_performed')

    def test_template_is_not_peer_evidence(self):
        with tempfile.TemporaryDirectory(dir=common.ROOT / 'data') as directory:
            path = Path(directory) / 'peer.json'
            common.store(path, common.read(common.ROOT / 'experiments/peer_reproduction.example.json'))
            self.assertFalse(check_m27.peer_check(path)['ok'])

    def test_assistant_cannot_be_a_human_peer(self):
        with tempfile.TemporaryDirectory(dir=common.ROOT / 'data') as directory:
            path = Path(directory) / 'peer.json'
            common.store(path, dict(status='completed', operator='Codex'))
            with self.assertRaisesRegex(ValueError, 'human peer'):
                check_m27.peer_check(path)

    def test_unbound_artifacts_are_rejected(self):
        with tempfile.TemporaryDirectory(dir=common.ROOT / 'data') as directory:
            path = Path(directory) / 'peer.json'
            manifest = Path(directory) / 'manifest.json'
            common.store(manifest, {})
            record = dict(status='completed', operator='Synthetic peer', independent_team_member=True,
                secrets_provisioned_locally=True, collection_performed=True, analysis_reproduced=True,
                statement='Synthetic test only', commands=['test'], run_manifest=str(manifest),
                artifact_sha256={'run_manifest': 'wrong'})
            common.store(path, record)
            with self.assertRaisesRegex(ValueError, 'hash mismatch'):
                check_m27.peer_check(path)
