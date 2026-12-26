"""One M13 confusion-count reporting path for models and reference draws."""
import numpy as np
from sklearn.metrics import confusion_matrix, precision_recall_fscore_support

METRICS = ('precision', 'recall', 'f1', 'false_positive_rate', 'balanced_accuracy')


def metrics(actual, predicted, excluded=0):
    actual, predicted = np.asarray(actual), np.asarray(predicted)
    if (actual.ndim != 1 or actual.shape != predicted.shape
            or not np.isin(actual, [0, 1]).all() or not np.isin(predicted, [0, 1]).all()):
        raise ValueError('Metrics require matching binary vectors')
    if len(actual):
        tn, fp, fn, tp = [int(v) for v in confusion_matrix(actual, predicted, labels=[0, 1]).ravel()]
        precision, recall, f1, _ = precision_recall_fscore_support(
            actual, predicted, average='binary', zero_division=0)
    else:
        tn = fp = fn = tp = 0
        precision = recall = f1 = 0.0
    positive, negative = tp + fn, tn + fp
    return dict(class_order=[0, 1], confusion_matrix=[[tn, fp], [fn, tp]],
                support=len(actual), positive=positive, negative=negative,
                prevalence=positive / len(actual) if len(actual) else None,
                excluded_windows=int(excluded), precision=float(precision),
                recall=float(recall) if positive else None, f1=float(f1),
                false_positive_rate=fp / negative if negative else None,
                balanced_accuracy=(tp / positive + tn / negative) / 2 if positive and negative else None,
                flags=dict(undefined_precision=tp + fp == 0, undefined_f1=2 * tp + fp + fn == 0,
                           no_positive_support=positive == 0, no_negative_support=negative == 0))


def report(actual, predicted, keys, excluded):
    if len(keys) != len(actual):
        raise ValueError('Metric provenance length mismatch')
    actual, predicted = np.asarray(actual), np.asarray(predicted)
    sessions = {}
    for assignment in sorted(excluded):
        mask = np.asarray([k['assignment_id'] == assignment for k in keys], dtype=bool)
        sessions[assignment] = metrics(actual[mask], predicted[mask], excluded[assignment])
    if {k['assignment_id'] for k in keys} - set(excluded):
        raise ValueError('Missing session exclusion accounting')
    return dict(pooled=metrics(actual, predicted, sum(excluded.values())), per_session=sessions)


def rank(result):
    pooled = result['pooled']
    if pooled['balanced_accuracy'] is None:
        raise ValueError('Selection requires both binary classes')
    return pooled['f1'], pooled['balanced_accuracy'], -pooled['false_positive_rate']


def distribution(reports):
    def summarize(rows):
        result = {}
        for name in METRICS:
            values = [row[name] for row in rows if row[name] is not None]
            if not values:
                result[name] = dict(mean=None, median=None, p05=None, p95=None, defined=0)
            else:
                p05, median, p95 = np.quantile(values, [.05, .5, .95], method='linear')
                result[name] = dict(mean=float(np.mean(values)), median=float(median),
                                    p05=float(p05), p95=float(p95), defined=len(values))
        return result

    if not reports:
        raise ValueError('Empty reference distribution')
    return dict(draws=len(reports), quantile_method='linear',
                pooled=summarize([r['pooled'] for r in reports]),
                per_session={key: summarize([r['per_session'][key] for r in reports])
                             for key in reports[0]['per_session']})


def comparison(primary, majority, random):
    def beats(candidate, reference, random_means):
        return all(candidate[m] is not None and reference[m] is not None
                   and random_means[m]['mean'] is not None
                   and candidate[m] > reference[m] and candidate[m] > random_means[m]['mean']
                   for m in ('f1', 'balanced_accuracy'))

    sessions = {key: beats(value, majority['per_session'][key], random['per_session'][key])
                for key, value in primary['per_session'].items()}
    pooled = beats(primary['pooled'], majority['pooled'], random['pooled'])
    tail = primary['pooled']['f1'] > random['pooled']['f1']['p95']
    return dict(pooled_exceeds_references=pooled, per_session_exceeds_references=sessions,
                pooled_f1_exceeds_random_p95=tail,
                numerical_rule_passed=pooled and tail and all(sessions.values()),
                gate_2='pending_M14_signal_and_timeline_review')
