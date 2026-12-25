"""Private M12 onset labels; never imported by the metadata feature generator."""
from decimal import Decimal
import json
from pathlib import Path

from m10_evidence import assess


def label_windows(events, session_id, epoch_origin, start, protocol):
    origin = Decimal(str(epoch_origin))
    if not origin.is_finite():
        raise ValueError('Capture epoch origin must be finite seconds')
    width = Decimal(str(protocol['window_s']))
    count = protocol['analysis_s'] // protocol['window_s']
    end = start + count * width
    labels = [{'window_id': i, 'label': 0, 'ambiguous': False} for i in range(count)]
    seen = set()
    for event in events:
        if (event['session_id'] != session_id or event['transition'] not in ('activated', 'cleared')
                or event['event_id'] in seen):
            raise ValueError('Mixed sessions, duplicate event IDs, or invalid transition')
        seen.add(event['event_id'])
        onset = Decimal(str(event['onset_epoch_s'])) - origin
        uncertainty = Decimal(str(event['uncertainty_s']))
        if (not onset.is_finite() or not uncertainty.is_finite()
                or not 0 <= uncertainty <= Decimal(str(protocol['max_uncertainty_s']))):
            raise ValueError('Invalid onset or clock uncertainty exceeds label tolerance')
        low, high = onset - uncertainty, onset + uncertainty
        if start <= onset < end:
            labels[int((onset - start) // width)]['label'] = 1
        # A closed interval touching an edge allows an onset in the next window.
        # Exact onsets with zero uncertainty always follow the half-open rule.
        crosses = uncertainty > 0 and any(low < start + i * width <= high for i in range(count + 1))
        if crosses:
            for i, row in enumerate(labels):
                left, right = start + i * width, start + (i + 1) * width
                if low < right and high >= left:
                    row['ambiguous'] = True
    for row in labels:
        if row['ambiguous']:
            row['label'] = None
    return labels


def load_aligned_events(session, quality, start, protocol):
    session = Path(session)
    # Recompute M10 evidence; do not trust a stale events.jsonl or success flag.
    report = assess(session)
    if not report['ok']:
        raise ValueError('M10 audit failed: ' + '; '.join(report['errors']))
    private = session / 'events_private'
    reference = json.loads((private / 'host-clock.json').read_text(encoding='utf-8'))
    mapping = report['clock_mapping']
    epoch_intercept = (reference['epoch_s'] - reference['monotonic_s']
                       + mapping['intercept_monotonic_s'])
    first = epoch_intercept + mapping['slope'] * mapping['first_device_s']
    last = epoch_intercept + mapping['slope'] * mapping['last_device_s']
    origin = Decimal(str(quality['capture_epoch_origin_s']))
    # Require interpolation with uncertainty margins, never extrapolate the USB map.
    margin = Decimal(str(mapping['uncertainty_s']))
    if (Decimal(str(first)) + margin > origin + start
            or Decimal(str(last)) - margin < origin + start + protocol['analysis_s']):
        raise ValueError('USB clock markers do not bracket the observable analysis interval')
    return report


def prevalence(labels):
    positive = sum(row['label'] == 1 for row in labels)
    negative = sum(row['label'] == 0 for row in labels)
    return {'positive': positive, 'negative': negative,
            'ambiguous_excluded': sum(row['ambiguous'] for row in labels),
            'included': positive + negative,
            'positive_fraction': positive / (positive + negative) if positive + negative else None}
