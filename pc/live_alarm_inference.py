"""Frozen metadata-only alarm-onset inference for a provisional live preview."""
from decimal import Decimal

import joblib
import numpy as np

from attacker_models import rule_predict, logistic_predict
from capture_tools import CaptureError
from extract_metadata import normalize
from make_windows import DIRECTIONS, FEATURE_COLUMNS, summarize, feature_schema
import m20_common as common
import run_m21


class FrozenAlarmModels:
    def __init__(self, path):
        """Verify the original M21 lock and load its fitted, unchanged bundles."""
        self.path = common.private_path(path)
        selected, _, protocol = run_m21.locked(self.path)
        phase4 = common.read(common.PROTOCOL)
        self.rules = phase4['window_rules']
        if feature_schema(self.rules)['sha256'] != protocol['feature_schema_sha256']:
            raise ValueError('Live feature schema differs from frozen training schema')
        self.bundles = joblib.load(self.path / 'models.joblib')
        if set(self.bundles) != set(run_m21.MODES):
            raise ValueError('Frozen bundles must contain all four defense modes')
        self.binding = dict(model_sha256=common.sha(self.path / 'models.joblib'),
                            lock_sha256=common.sha(self.path / 'lock.json'),
                            feature_schema_sha256=protocol['feature_schema_sha256'])
        for mode, bundle in self.bundles.items():
            if bundle['primary'] != selected['modes'][mode]['primary']:
                raise ValueError('Model primary differs from locked selection')

    def predict(self, mode, features):
        """Accept only the canonical numeric metadata columns, never labels."""
        if set(features) != set(FEATURE_COLUMNS) or mode not in self.bundles:
            raise ValueError('Unknown mode or forbidden/missing live feature column')
        matrix = np.asarray([[features[k] for k in FEATURE_COLUMNS]], dtype=float)
        if np.any(np.isinf(matrix)) or np.any(matrix < 0):
            raise ValueError('Invalid live numeric features')
        bundle = self.bundles[mode]
        values = dict(rule=int(rule_predict(bundle['selected']['rule']['config'], matrix)[0]))
        for name in ('logistic_count_timing', 'logistic_size', 'logistic_combined'):
            values[name] = int(logistic_predict(bundle['models'][name], matrix, bundle['selected'][name]['config'])[0])
        return dict(primary=bundle['primary'], predicted_transition=values[bundle['primary']], detectors=values)


class LiveWindows:
    def __init__(self, config, models, mode, grace_s=1.0, end_s=None):
        """Use observable SYN + 15 s, then the original 5 s window rules."""
        if mode not in run_m21.MODES or not 0 <= grace_s <= 10:
            raise ValueError('Select a known defense and buffering grace between 0 and 10 s')
        self.config, self.models, self.mode = config, models, mode
        self.rules = models.rules
        self.grace = Decimal(str(grace_s))
        self.width = Decimal(str(self.rules['window_s']))
        self.warmup = Decimal(str(self.rules['warmup_s']))
        self.limit = int(self.rules['analysis_s'] / self.rules['window_s'])
        if end_s is not None:
            end = Decimal(str(end_s))
            if not end.is_finite() or end < self.warmup + self.width:
                raise ValueError('Live horizon must include warmup and a complete feature window')
            self.limit = min(self.limit, int((end - self.warmup) // self.width))
        self.raw, self.emitted, self.packets = [], [], []
        self.origin = None
        self.invalid = None

    def ingest(self, raw):
        """Validate selected packets; reconnects or late arrivals invalidate preview."""
        if self.invalid:
            raise CaptureError(self.invalid)
        try:
            # Ignore an old established connection until the new observable SYN.
            if self.origin is None:
                if (raw['ip.src'] != self.config.pico_ip
                        or int(raw['tcp.flags'], 0) & 0x12 != 0x02):
                    return
                self.origin = Decimal(raw['frame.time_epoch'])
            self.raw.append(raw)
            packets, quality = normalize(self.raw, self.config)
            if (quality['flow_count'] != 1 or quality['truncated_frames'] or quality['fragmented_packets']):
                raise CaptureError('Live flow reconnected, fragmented or truncated; preview invalid')
            at = Decimal(packets[-1]['timestamp_s'])
            boundary = self.warmup + len(self.emitted) * self.width
            if self.warmup <= at < boundary:
                raise CaptureError('Packet arrived after its window was emitted; preview invalid')
            self.packets = packets
        except (ValueError, KeyError, TypeError, ArithmeticError, CaptureError) as error:
            self.invalid = str(error)
            raise CaptureError(self.invalid) from error

    def advance(self, now_epoch_s):
        """Emit completed windows after an explicit buffering grace period."""
        if self.invalid:
            raise CaptureError(self.invalid)
        if self.origin is None:
            return []
        elapsed = Decimal(str(now_epoch_s)) - self.origin - self.grace
        result = []
        while len(self.emitted) < self.limit:
            start = self.warmup + len(self.emitted) * self.width
            end = start + self.width
            if elapsed < end:
                break
            features = {}
            for direction in DIRECTIONS:
                rows = [r for r in self.packets if r['direction'] == direction
                        and start <= Decimal(r['timestamp_s']) < end]
                features.update({direction + '_' + key: value for key, value in
                    summarize(rows, Decimal(str(self.rules['burst_gap_s']))).items()})
            prediction = self.models.predict(self.mode, features)
            row = dict(window_id=len(self.emitted), start_s=float(start), end_s=float(end),
                       mode=self.mode, provisional=True, features=features, **prediction)
            self.emitted.append(row)
            result.append(row)
        return result

    def reconcile(self, packets):
        """Compare emitted features with the final independent packet capture."""
        if self.invalid or not self.emitted:
            raise CaptureError(self.invalid or 'No completed prediction windows')
        if (not packets or len({r['flow_id'] for r in packets}) != 1
                or Decimal(packets[0]['timestamp_s']) != 0
                or packets[0]['direction'] != 'pico_to_broker'
                or int(packets[0]['tcp_flags']) & 0x12 != 0x02):
            raise CaptureError('Final capture has no matching single-flow SYN anchor')
        for predicted in self.emitted:
            start, end = Decimal(str(predicted['start_s'])), Decimal(str(predicted['end_s']))
            if Decimal(packets[-1]['timestamp_s']) < end:
                raise CaptureError('Final evidence does not span an emitted window')
            features = {}
            for direction in DIRECTIONS:
                rows = [r for r in packets if r['direction'] == direction
                        and start <= Decimal(r['timestamp_s']) < end]
                features.update({direction + '_' + key: value for key, value in
                    summarize(rows, Decimal(str(self.rules['burst_gap_s']))).items()})
            if predicted['features'] != features:
                raise CaptureError('Live features differ from independently captured final metadata')
            rebuilt = self.models.predict(self.mode, features)
            if any(predicted[key] != value for key, value in rebuilt.items()):
                raise CaptureError('Frozen prediction does not reproduce')
        return len(self.emitted)
