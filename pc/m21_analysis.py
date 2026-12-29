"""M21 schedule-position control and one reporting path for all detectors."""
import numpy as np

from attacker_metrics import distribution, metrics, report
from attacker_models import predictions


def fit_position(training, validation, windows):
    """Adapt M14 position_reference, fitting before any test observations.

    Retain its positive distinct rates, descending cutoffs and F1-only ranking.
    Ambiguous training windows contribute neither a positive nor a denominator.
    """
    positives, counts = np.zeros(windows), np.zeros(windows)
    for key, value in zip(training.keys, training.labels):
        i = key['window_id']
        positives[i] += value
        counts[i] += 1
    if np.any(counts == 0):
        raise ValueError('Position reference lacks eligible training labels at a window position')
    rates = positives / counts
    cuts = sorted({float(r) for r in rates if r > 0}, reverse=True)
    if not cuts:
        raise ValueError('Position reference needs positive training labels')
    def score(cut):
        guesses = np.asarray([int(rates[k['window_id']] >= cut) for k in validation.keys])
        return metrics(validation.labels, guesses)['f1']
    cutoff = max(cuts, key=score)
    return dict(rates=rates.tolist(), cutoff=cutoff,
                method='M14 training-position rates; validation F1; descending-cutoff tie order')


def position_predict(control, keys):
    return np.asarray([int(control['rates'][key['window_id']] >= control['cutoff']) for key in keys])


def predict(bundle, data, protocol):
    result = predictions(bundle, data.matrix, protocol)
    # Identifiers go only to this separate schedule control, never traffic models.
    result['schedule_position'] = position_predict(bundle['position'], data.keys)
    return {name: values.tolist() for name, values in result.items()}


def summarize(data, values, primary):
    models, random = {}, []
    for name, predicted in values.items():
        result = report(data.labels, predicted, data.keys, data.excluded)
        if name.startswith('random_'):
            random.append(dict(seed=int(name.removeprefix('random_')), metrics=result))
        else:
            models[name] = result
    return dict(primary=primary, models=models, random_draws=random,
                random_reference=distribution([r['metrics'] for r in random]),
                uncertainty='Two independent held-out sessions per mode; no window bootstrap. '
                            'Random quantiles describe reference draws, not a population confidence interval.')
