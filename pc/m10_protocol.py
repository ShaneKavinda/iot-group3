"""Host USB synchronization on the same serial connection used for capture."""
import json
import time


class Protocol:
    def __init__(self, output, schedule, schedule_hash):
        self.output = output / 'events_private'
        self.output.mkdir(exist_ok=True)
        self.schedule = schedule
        self.schedule_hash = schedule_hash
        before = time.monotonic()
        utc = time.time()
        after = time.monotonic()
        self.reference = {'monotonic_s': (before + after) / 2, 'epoch_s': utc,
                          'anchor_uncertainty_s': (after - before) / 2,
                          'origin': 'simulated', 'schedule_sha256': schedule_hash}
        self.ready = None
        self.pending = None
        self.sequence = 0
        self.next_sync = 0
        self.closed = False
        self.write('host-clock.json', self.reference, append=False)

    def write(self, name, row, append=True):
        with (self.output / name).open('a' if append else 'w', encoding='utf-8') as output:
            output.write(json.dumps(row, allow_nan=False) + '\n')

    def service(self, stream):
        now = time.monotonic()
        if self.pending is not None and now - self.pending['sent_monotonic_s'] > 2:
            self.write('sync-unanswered.jsonl', self.pending)
            self.pending = None
        if self.ready is None or self.pending is not None or now < self.next_sync:
            return
        token = str(self.sequence)
        self.sequence += 1
        message = ('M10SYNC ' + token + '\n').encode('ascii')
        sent = time.monotonic()
        if stream.write(message) != len(message):
            raise RuntimeError('Incomplete M10 USB sync command write')
        self.pending = {'id': token, 'sent_monotonic_s': sent}
        self.next_sync = sent + 5

    def line(self, line):
        if not line.startswith('M10_'):
            return
        received = time.monotonic()
        kind, payload = line.split(' ', 1)
        row = json.loads(payload)
        self.write('device-private.jsonl', dict(row, record_type=kind,
                                              received_monotonic_s=received))
        if kind == 'M10_READY':
            if self.ready is not None or row.get('schedule_sha256') != self.schedule_hash:
                raise RuntimeError('M10 restarted or announced a different schedule')
            self.ready = row
        elif self.ready is None or row.get('session_id') != self.ready['session_id']:
            raise RuntimeError('M10 device records have no matching ready session')
        elif kind == 'M10_SYNC':
            if self.pending is None or row.get('id') != self.pending['id']:
                self.write('sync-unmatched.jsonl', row)
                return
            marker = dict(self.pending, received_monotonic_s=received,
                          device_elapsed_s=row['elapsed_ms'] / 1000,
                          device_ticks_ms=row['ticks_ms'], session_id=row['session_id'])
            self.write('sync.jsonl', marker)
            self.pending = None

    def close(self):
        if self.closed:
            return
        self.closed = True
        now = time.monotonic()
        self.reference['finished_monotonic_s'] = now
        self.reference['wall_clock_step_s'] = time.time() - (
            self.reference['epoch_s'] + now - self.reference['monotonic_s'])
        if self.pending is not None:
            self.write('sync-unanswered.jsonl', self.pending)
        self.write('host-clock.json', self.reference, append=False)
