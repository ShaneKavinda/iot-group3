"""M19 reservation/freeze tests; synthetic review evidence, no hardware/model fits."""
from collections import Counter
import importlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
with patch.object(sys, 'path', [str(ROOT / 'pc'), *sys.path]):
    freeze = importlib.import_module('freeze_m19')


class FreezeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / 'data').mkdir()
        (self.root / 'experiments').mkdir()
        (self.root / 'results').mkdir()
        for module in (freeze.pilots, sys.modules['generate_schedule']):
            context = patch.object(module, 'ROOT', self.root)
            context.start()
            self.addCleanup(context.stop)

    def test_reserved_blocks_are_disjoint_balanced_and_split_as_planned(self):
        rows = freeze.reserve(self.root / 'data/final', {31, 32}, set(), 19019)
        self.assertEqual(len(rows), 8)
        self.assertEqual(Counter(row['split'] for row in rows), dict(train=4, validation=2, test=2))
        self.assertEqual(len({row['seed'] for row in rows}), 8)
        self.assertFalse({31, 32} & {row['seed'] for row in rows})
        self.assertEqual(len({row['realized_sha256'] for row in rows}), 8)
        for index in range(4):
            self.assertEqual(Counter(row['mode_order'][index] for row in rows),
                             dict.fromkeys(freeze.MODES, 2))
        for row in rows:
            self.assertEqual(freeze.sha(self.root / 'data/final' / row['schedule_file']), row['schedule_sha256'])

    def test_realized_pattern_collision_is_rejected_even_with_a_new_seed(self):
        first = freeze.generate(44)
        pattern = freeze.schedule_identity(first)
        with patch.object(freeze.secrets, 'randbits', side_effect=list(range(100, 110))), \
                patch.object(freeze, 'generate', side_effect=[first] + [freeze.generate(seed) for seed in range(45, 53)]):
            rows = freeze.reserve(self.root / 'data/final', set(), {pattern}, 1)
        self.assertNotIn(pattern, {row['realized_sha256'] for row in rows})

    def test_failed_review_does_not_write_a_frozen_protocol(self):
        with patch.object(freeze, 'review_pilots', side_effect=ValueError('bad pilots')), \
                self.assertRaisesRegex(ValueError, 'bad pilots'):
            freeze.freeze(self.root / 'missing-plan.json', self.root / 'data/review', 1)
        self.assertFalse((self.root / 'experiments/phase4_protocol.json').exists())

    def test_existing_freeze_is_never_overwritten(self):
        path = self.root / 'experiments/phase4_protocol.json'
        path.write_text('existing freeze')
        with self.assertRaisesRegex(ValueError, 'already exists'):
            freeze.freeze(self.root / 'missing-plan.json', self.root / 'data/review', 1)
        self.assertEqual(path.read_text(), 'existing freeze')

    def test_success_writes_protocol_template_and_32_private_assignments(self):
        path = self.root / 'data/pilot-plan.json'
        path.write_text('{}')
        rules = json.loads((ROOT / 'experiments/phase2_protocol.json').read_text())
        settings = dict(port='COM8', workload_mode='scheduled', duration_s=600, episodes=15,
                        on_c=22.5, off_c=22.0, padding_target_bytes=320)
        plan = dict(settings=settings, source_sha256={'telemetry.py': 'a' * 64})
        with patch.object(freeze, 'review_pilots', return_value=(plan, rules, [], set(),
                                                               dict(topic='iot/group3/sensor', qos=0))):
            result = freeze.freeze(path, self.root / 'data/review', 19)
        self.assertTrue(result['milestone_complete'])
        protocol = json.loads((self.root / 'experiments/phase4_protocol.json').read_text())
        self.assertEqual(protocol['status'], 'frozen_after_pilots')
        reserved = json.loads((self.root / 'data/review/reservations.json').read_text())
        self.assertEqual(len(reserved['assignments']), 32)
        for block in reserved['blocks']:
            rows = [row for row in reserved['assignments'] if row['block_id'] == block['block_id']]
            self.assertEqual(len({row['split'] for row in rows}), 1)
            self.assertEqual(len({row['schedule_sha256'] for row in rows}), 1)
        self.assertTrue(json.loads((self.root / 'experiments/phase4_manifest.example.json').read_text())['template_not_record'])
