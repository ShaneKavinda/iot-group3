"""D2 idle collection/runtime timing simulations; not physical latency evidence."""
import contextlib
import io
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from test_m10 import Clock
from test_m16 import SETTINGS, load_loop, load_publisher
from check_m09 import fields


class HeapPreparationTests(unittest.TestCase):
    def simulate(self, mode='D2', collection_ms=7, initial_free_bytes=40000):
        """Model periodic allocation pressure, collection cost and a 12 ms publish."""
        clock, output = Clock(), io.StringIO()
        started = clock.absolute_ms
        budget = {'free_bytes': initial_free_bytes}
        collected, published = [], []

        def collect():
            collected.append(clock.absolute_ms - started)
            duration = collection_ms[len(collected) - 1] if isinstance(collection_ms, list) else collection_ms
            clock.sleep_ms(duration)
            budget['free_bytes'] = 100000

        def read():
            budget['free_bytes'] -= 6000
            return 20, 100000

        def publish(topic, payload, **kwargs):
            if budget['free_bytes'] < 20000:
                raise MemoryError('synthetic low-heap publication')
            published.append((clock.absolute_ms - started, budget['free_bytes']))
            budget['free_bytes'] -= 10000
            clock.sleep_ms(12)

        publisher = load_publisher().TelemetryPublisher(
            SimpleNamespace(publish=publish, sock=None), 'iot/group3/sensor', 0,
            'heap-test', 'heap-session', defense_mode=mode, padding_target_bytes=320)
        with contextlib.redirect_stdout(output):
            load_loop().run_loop(SimpleNamespace(read=read), Mock(), SimpleNamespace(**SETTINGS),
                max_samples=17, clock=clock, publisher=publisher,
                heap=SimpleNamespace(mem_free=lambda: budget['free_bytes'], collect=collect))
        return dict(text=output.getvalue(), collections=collected, published=published)

    def test_collection_precedes_deadlines_and_reclaims_heap_before_publication(self):
        """A low-heap publish succeeds while the 5 s grid remains intact."""
        result = self.simulate()
        self.assertEqual(result['collections'], [4000, 9000, 14000])
        self.assertEqual([time for time, _ in result['published']], [5000, 10000, 15000])
        self.assertTrue(all(free >= 90000 for _, free in result['published']))
        timings = fields(result['text'].splitlines(), 'M16 timing ')
        self.assertEqual([int(row['call_duration_ms']) for row in timings], [12, 12, 12])
        preparations = fields(result['text'].splitlines(), 'M16 gc_prepare ')
        self.assertTrue(all(int(row['headroom_ms']) == 993 for row in preparations))
        self.assertNotIn('publish_result=failed', result['text'])

    def test_slow_collection_is_logged_and_missed_slots_are_not_sent_late(self):
        """An unexpectedly slow collector must use the existing missed-slot policy."""
        result = self.simulate(collection_ms=[3200, 0, 0, 0, 0])
        self.assertTrue(result['published'])
        self.assertGreaterEqual(result['published'][0][0], 10000)
        self.assertTrue(all(time % 5000 == 0 for time, _ in result['published']))
        missed = fields(result['text'].splitlines(), 'M16 slots_missed ')
        self.assertEqual(missed[0]['first_slot'], '1')
        preparations = fields(result['text'].splitlines(), 'M16 gc_prepare ')
        self.assertEqual(int(preparations[0]['duration_ms']), 3200)
        self.assertLess(int(preparations[0]['headroom_ms']), 0)

    def test_baseline_and_padding_modes_keep_their_existing_collection_behavior(self):
        """The new preparation/timing work applies only to fixed-rate modes."""
        for mode in ('B0', 'D1'):
            with self.subTest(mode=mode):
                result = self.simulate(mode=mode, initial_free_bytes=1000000)
                self.assertEqual(result['collections'], [])
                self.assertNotIn('M16 timing ', result['text'])
                self.assertTrue(result['published'])

    def test_collection_guard_respects_wrap_and_near_deadline_headroom(self):
        """Do not start a collection with less than half a sample's lead."""
        clock, loop = Clock(), load_loop()
        clock.absolute_ms = 65000
        collect = Mock()
        heap = SimpleNamespace(collect=collect, mem_free=lambda: 60000)
        publisher = SimpleNamespace(session_id='s', slot=1)
        with contextlib.redirect_stdout(io.StringIO()):
            for lead_ms in (-1, 0, 499, 1001):
                loop._prepare_slot_heap(publisher, clock.ticks_add(clock.ticks_ms(), lead_ms), 1000, clock, heap)
            collect.assert_not_called()
            loop._prepare_slot_heap(publisher, clock.ticks_add(clock.ticks_ms(), 800), 1000, clock, heap)
        collect.assert_called_once_with()


if __name__ == '__main__':
    unittest.main()
