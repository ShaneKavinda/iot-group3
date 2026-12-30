"""M26 preparation boundaries and offline presentation structure; no hardware."""
from html.parser import HTMLParser
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'pc'))
import prepare_m26 as demo
import m20_common as common


class PreparationTests(unittest.TestCase):
    def test_failed_physical_audit_is_not_accepted(self):
        with patch.object(demo, 'assess', return_value=dict(ok=False)):
            with self.assertRaisesRegex(ValueError, 'physical-system audit failed'):
                demo.physical_evidence(Path('unused'), Path('unused'))

    def test_changed_public_comparison_is_rejected(self):
        with tempfile.TemporaryDirectory(dir=common.ROOT / 'results') as temporary:
            path = Path(temporary)
            (path / 'inference.png').write_bytes(b'changed')
            manifest = dict(private_sha256={}, public_output=str(path),
                            public_sha256={'inference.png': 'wrong-hash'})
            with patch.object(demo, 'verify_seal'), patch.object(common, 'read', return_value=manifest):
                with self.assertRaisesRegex(ValueError, 'public artifact changed'):
                    demo.comparison_evidence(Path('synthetic-run'))
            self.assertEqual((path / 'inference.png').read_bytes(), b'changed')

    def test_existing_output_cannot_be_overwritten(self):
        with tempfile.TemporaryDirectory(dir=common.ROOT / 'results') as public, \
                tempfile.TemporaryDirectory(dir=common.ROOT / 'data') as private:
            sentinel = Path(public) / 'sentinel.txt'
            sentinel.write_text('preserve', encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'overwrite'):
                demo.prepare(Path(private), Path(private), Path(public), Path(private) / 'new')
            self.assertEqual(sentinel.read_text(encoding='utf-8'), 'preserve')

    def test_offline_presentation_has_eight_sections_and_explicit_limits(self):
        modes = ('B0', 'D1', 'D2', 'D3')
        report = dict(physical_system=dict(historical_observation_date='2026-12-24',
            valid_samples=602, sensor_span_s=601.001, telemetry_receipts=120,
            alarm_receipts=10, receipts=130, returned_attempts=130), controlled=dict(
                inference={m: dict(primary='rule', models={'rule': dict(pooled=dict(f1=.5, balanced_accuracy=.5))}) for m in modes},
                costs={'all': {m: dict(paired_overhead_percent=dict(mean=0),
                    event_latency_ms=dict(p95=100), session_minimum_free_heap_bytes=dict(minimum=64)) for m in modes}}))
        class Elements(HTMLParser):
            def __init__(self):
                super().__init__()
                self.sections, self.external = 0, []
            def handle_starttag(self, tag, attrs):
                self.sections += tag == 'section'
                self.external.extend(value for key, value in attrs if key in ('href', 'src') and '://' in value)
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary)
            self.assertEqual(demo.presentation(report, path), 8)
            source = (path / 'index.html').read_text(encoding='utf-8')
            parser = Elements()
            parser.feed(source)
            self.assertEqual(parser.sections, 8)
            self.assertEqual(parser.external, [])
            self.assertIn('strict replay retains 100 ns', source)
            self.assertIn('not a new live board run', source)
            self.assertIn('Speaker notes', source)
