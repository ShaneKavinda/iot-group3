"""Frozen all-mode integration workload; labels and faults stay private."""
from generate_schedule import validate_schedule
import m16_stress

PROFILE = 'm18-integration-v1'
MODES = ('B0', 'D1', 'D2', 'D3')
ANALYSIS_S = 420


def schedule(on_c, off_c):
    """Allow two blocking 5 s reconnects between the 20 s offline steps."""
    document = m16_stress.schedule(on_c, off_c)
    document['profile'] = PROFILE
    times = [0] + list(range(21000, 54001, 3000)) + list(range(132000, 312001, 20000))
    document['steps'] = [dict(step_id=index, at_ms=at_ms,
        temp_c=document['high_c'] if index % 2 else document['low_c'],
        transition=None if index == 0 else ('activated' if index % 2 else 'cleared'))
        for index, at_ms in enumerate(times)]
    return validate_schedule(document)
