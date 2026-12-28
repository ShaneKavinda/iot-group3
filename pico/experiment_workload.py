"""M10 private scheduled input and USB markers; never publishes directly."""
import json


def validate_schedule(document):
    if not isinstance(document, dict) or document.get('schema_version') != 1:
        raise ValueError('Unsupported M10 schedule schema')
    profile = document.get('profile')
    if profile not in (None, 'm16-stress-v1', 'm16-stress-v2', 'm18-integration-v1'):
        raise ValueError('Unsupported experiment profile')
    stress = profile is not None
    analysis_ms = 420000 if profile in ('m16-stress-v2', 'm18-integration-v1') else 300000
    if stress and (document.get('analysis_ms') != analysis_ms
                   or document.get('warmup_ms') != 15000
                   or document.get('stall_at_ms') != 94000
                   or document.get('stall_duration_ms') != 2000):
        raise ValueError('M16 stress timing must match the fixed acceptance profile')
    for key in ('seed', 'analysis_ms', 'warmup_ms', 'total_ms', 'sampling_ms', 'filter_window'):
        if type(document.get(key)) is not int or document[key] < 0:
            raise ValueError('Invalid schedule integer: ' + key)
    if (document['seed'] > 4294967295 or document['analysis_ms'] < 24000
            or document['warmup_ms'] < 10000 or document['sampling_ms'] != 1000
            or document['filter_window'] != 3
            or document['total_ms'] != document['warmup_ms'] + document['analysis_ms'] + 5000):
        raise ValueError('Unsupported schedule timing or processing settings')
    values = [document.get(key) for key in ('low_c', 'off_c', 'on_c', 'high_c')]
    if any(type(v) not in (int, float) or v != v or abs(v) == float('inf') for v in values):
        raise ValueError('Schedule temperatures must be finite degrees C')
    if not -40 < values[0] < values[1] < values[2] < values[3] < 85:
        raise ValueError('Require -40 < LOW < OFF < ON < HIGH < 85 C')
    steps = document.get('steps')
    if not isinstance(steps, list) or not 3 <= len(steps) <= 201 or len(steps) % 2 != 1:
        raise ValueError('Schedule requires initial low and paired activation/clearing steps')
    spacing_ms = 3000 if stress else 6000
    previous = -spacing_ms
    for index, step in enumerate(steps):
        if not isinstance(step, dict) or type(step.get('at_ms')) is not int:
            raise ValueError('Invalid schedule step')
        expected = None if index == 0 else ('activated' if index % 2 else 'cleared')
        temperature = document['high_c'] if index % 2 else document['low_c']
        if (step.get('transition') != expected or step.get('temp_c') != temperature
                or step.get('step_id') != index or step['at_ms'] - previous < spacing_ms):
            raise ValueError('Steps must alternate high/low with >={} ms spacing'.format(spacing_ms))
        if index == 0 and step['at_ms'] != 0:
            raise ValueError('Initial low input must start at zero')
        if index and not document['warmup_ms'] <= step['at_ms'] <= (
                document['warmup_ms'] + document['analysis_ms'] - 6000):
            raise ValueError('Event outside analysis interval or missing clearing margin')
        previous = step['at_ms']
    return document


class Workload:
    def __init__(self, document, clock, session_id, schedule_hash, emit=print):
        self.document = validate_schedule(document)
        self.clock, self.session_id, self.schedule_hash = clock, session_id, schedule_hash
        self.emit = emit
        self.previous = clock.ticks_ms()
        self.elapsed_ms = 0
        self.index = -1
        self.real = (None, None)
        self.injected = document['low_c']
        self.stall_done = False
        self.emit('M10_READY ' + json.dumps({'session_id': session_id,
                  'schedule_sha256': schedule_hash, 'seed': document['seed'],
                  'tick_period_ms': clock.ticks_add(0, -1) + 1, 'origin': 'simulated'}))

    def log(self, kind, fields):
        fields.update(session_id=self.session_id, origin='simulated')
        self.emit('M10_' + kind + ' ' + json.dumps(fields))

    def now(self):
        tick = self.clock.ticks_ms()
        delta = self.clock.ticks_diff(tick, self.previous)
        if delta < 0:
            raise RuntimeError('M10 tick interval is ambiguous')
        self.elapsed_ms += delta
        self.previous = tick
        return self.elapsed_ms

    def input(self, real_temp_c, real_pressure_pa):
        self.real = (real_temp_c, real_pressure_pa)
        now = self.now()
        if (self.document.get('profile') in ('m16-stress-v1', 'm16-stress-v2', 'm18-integration-v1') and not self.stall_done
                and now >= self.document['stall_at_ms']):
            self.stall_done = True
            self.log('FAULT', {'action': 'loop_stall_begin', 'elapsed_ms': now,
                              'duration_ms': self.document['stall_duration_ms']})
            self.clock.sleep_ms(self.document['stall_duration_ms'])
            now = self.now()
            self.log('FAULT', {'action': 'loop_stall_end', 'elapsed_ms': now})
        steps = self.document['steps']
        while self.index + 1 < len(steps) and steps[self.index + 1]['at_ms'] <= now:
            self.index += 1
            self.injected = steps[self.index]['temp_c']
            self.log('PLAN', dict(steps[self.index], applied_elapsed_ms=now))
        return self.injected

    def sample(self, result, tick_ms):
        elapsed = self.now()
        self.log('SAMPLE', {'elapsed_ms': elapsed, 'ticks_ms': self.previous,
                 'sample_ticks_ms': tick_ms,
                 'real_temp_c': result['raw_temp_c'], 'real_pressure_pa': result['raw_pressure_pa'],
                 'input_temp_c': result.get('input_temp_c'), 'processed_temp_c': result['proc_temp_c'],
                 'valid': result['valid'], 'alarm': result['alarm']})

    def transition(self, result, event_id):
        step = self.document['steps'][self.index]
        elapsed = self.now()
        self.log('EVENT', {'event_id': event_id, 'transition': 'activated' if result['alarm'] else 'cleared',
                 'elapsed_ms': elapsed, 'ticks_ms': self.previous,
                 'step_id': step['step_id'], 'planned_elapsed_ms': step['at_ms'],
                 'seed': self.document['seed'], 'schedule_sha256': self.schedule_hash,
                 'trigger_reference': 'scheduled-temperature-before-shared-filter'})


class UsbSync:
    def __init__(self, workload, stream=None, poller=None):
        import sys
        import select
        self.workload = workload
        self.stream = sys.stdin if stream is None else stream
        self.poller = select.poll() if poller is None else poller
        self.poller.register(self.stream, select.POLLIN)
        self.error_mask = select.POLLERR | select.POLLHUP
        self.buffer = ''

    def service(self):
        # Bound work and memory per call; never wait for a whole input line.
        for _ in range(64):
            ready = list(self.poller.ipoll(0))
            if not ready:
                break
            if ready[0][1] & self.error_mask:
                raise OSError('M10 USB synchronization stream closed')
            char = self.stream.read(1)
            if not char:
                raise OSError('M10 USB synchronization EOF')
            if char == '\n':
                if self.buffer.startswith('M10SYNC ') and self.buffer[8:].isdigit():
                    elapsed = self.workload.now()
                    self.workload.log('SYNC', {'id': self.buffer[8:],
                        'elapsed_ms': elapsed, 'ticks_ms': self.workload.previous})
                self.buffer = ''
            elif len(self.buffer) < 48:
                self.buffer += char
            else:
                raise ValueError('M10 USB command exceeds 48 characters')
