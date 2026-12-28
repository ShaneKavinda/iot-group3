"""Explicit, simulated-input M16 stress profile and owned-broker outage control."""
import json
import time

from generate_schedule import validate_schedule

LEGACY_PROFILE = 'm16-stress-v1'
PROFILE = 'm16-stress-v2'
ANALYSIS_S = 420
BROKER_DOWN_MS = 115000
BROKER_UP_MS = 305000


def schedule(on_c, off_c, profile=PROFILE):
    """Return a frozen workload; v2 leaves time for 5 s reconnect timeouts and filtering."""
    if profile not in (LEGACY_PROFILE, PROFILE):
        raise ValueError('Unknown M16 stress profile')
    analysis_s = 300 if profile == LEGACY_PROFILE else ANALYSIS_S
    document = dict(schema_version=1, profile=profile, seed=16,
                    analysis_ms=analysis_s * 1000, warmup_ms=15000, total_ms=(analysis_s + 20) * 1000,
                    sampling_ms=1000, filter_window=3, on_c=on_c, off_c=off_c,
                    high_c=on_c + 1, low_c=off_c - 1,
                    stall_at_ms=94000, stall_duration_ms=2000)
    offline_steps = (range(132000, 210001, 6000) if profile == LEGACY_PROFILE
                     else range(132000, 288001, 12000))
    times = [0] + list(range(21000, 54001, 3000)) + list(offline_steps)
    document['steps'] = [dict(step_id=index, at_ms=at_ms,
        temp_c=document['high_c'] if index % 2 else document['low_c'],
        transition=None if index == 0 else ('activated' if index % 2 else 'cleared'))
        for index, at_ms in enumerate(times)]
    return validate_schedule(document)


class BrokerOutage:
    def __init__(self, controller):
        self.controller = controller
        self.down = False
        self.finished = False

    def line(self, line):
        """Act on device elapsed time; record confirmed actions with host clocks."""
        if not line.startswith('M10_SAMPLE ') or self.finished:
            return
        elapsed_ms = json.loads(line.split(' ', 1)[1])['elapsed_ms']
        action = None
        if not self.down and elapsed_ms >= BROKER_DOWN_MS:
            child = self.controller.broker
            if child is None or child.poll() is not None:
                raise RuntimeError('M16 outage requires a live broker owned by this run')
            child.terminate()
            child.wait(timeout=5)
            self.controller.broker_log.close()
            self.down, action = True, 'broker_down'
        elif self.down and elapsed_ms >= BROKER_UP_MS:
            self.controller.start_broker()
            self.finished, action = True, 'broker_up'
        if action:
            row = dict(action=action, device_elapsed_ms=elapsed_ms,
                       epoch_s=time.time(), monotonic_s=time.monotonic())
            path = self.controller.output / 'events_private/m16-host-actions.jsonl'
            with path.open('a', encoding='utf-8') as output:
                output.write(json.dumps(row) + '\n')
            self.controller.status('stress', 'M16 ' + action + ' at {:.1f} s'.format(elapsed_ms / 1000))
