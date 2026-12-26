"""Bounded training-only M13 models and fixed-seed reference predictions."""
import warnings

import numpy as np
from sklearn.dummy import DummyClassifier
from sklearn.exceptions import ConvergenceWarning
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from attacker_data import FEATURE_COLUMNS, GROUPS
from attacker_metrics import distribution, rank, report


def project(matrix, group):
    matrix = np.asarray(matrix, dtype=float)
    if matrix.ndim != 2 or matrix.shape[1] != len(FEATURE_COLUMNS):
        raise ValueError('Changed canonical feature dimensions')
    return matrix[:, [FEATURE_COLUMNS.index(c) for c in GROUPS[group]]]


def rule_scores(matrix):
    matrix = project(matrix, 'combined')
    def directions(suffix):
        return matrix[:, [i for i, c in enumerate(FEATURE_COLUMNS) if c.endswith('_' + suffix)]]

    return dict(count=directions('packet_count').sum(axis=1),
                length=np.nan_to_num(directions('ip_length_max_bytes'), nan=0).max(axis=1),
                burst=np.nan_to_num(directions('burst_max_packets'), nan=0).max(axis=1))


def rule_predict(config, matrix):
    if config['kind'] == 'constant':
        return np.full(len(matrix), config['value'], dtype=int)
    return (rule_scores(matrix)[config['score']] >= config['threshold']).astype(int)


def fit_logistic(matrix, labels, group, strength):
    pipeline = Pipeline([
        ('imputer', SimpleImputer(strategy='median', keep_empty_features=True)),
        ('scaler', StandardScaler()),
        ('logistic', LogisticRegression(C=strength, solver='lbfgs', max_iter=2000,
                                        tol=1e-4, class_weight=None)),
    ])
    with warnings.catch_warnings():
        warnings.simplefilter('error', ConvergenceWarning)
        pipeline.fit(project(matrix, group), labels)
    return pipeline


def logistic_predict(model, matrix, config):
    values = project(matrix, config['group'])
    width = len(GROUPS[config['group']])
    if (model.n_features_in_ != width
            or model.named_steps['logistic'].n_features_in_ != width):
        raise ValueError('Fitted feature dimensions changed')
    return (model.predict_proba(values)[:, 1] >= config['cutoff']).astype(int)


def select_models(training, validation, protocol):
    for data in (training, validation):
        if set(data.labels.tolist()) != {0, 1}:
            raise ValueError('Training and validation require both binary classes')
    table, selected, models = [], {}, {}

    def score(name, config, predicted):
        result = report(validation.labels, predicted, validation.keys, validation.excluded)
        row = dict(model=name, config=config, candidate_order=len(table), metrics=result)
        table.append(row)
        if name not in selected or rank(result) > rank(selected[name]['metrics']):
            selected[name] = row
            return True
        return False

    for family in protocol['rule_order']:
        cuts = sorted(set(rule_scores(training.matrix)[family].tolist()), reverse=True)
        for cut in cuts:
            config = dict(kind='threshold', score=family, threshold=cut)
            score('rule', config, rule_predict(config, validation.matrix))
    for value in (1, 0):
        config = dict(kind='constant', value=value)
        score('rule', config, rule_predict(config, validation.matrix))
    for group in GROUPS:
        name = 'logistic_' + group
        for strength in protocol['C']:
            model = fit_logistic(training.matrix, training.labels, group, strength)
            for cutoff in protocol['cutoffs']:
                config = dict(group=group, C=strength, cutoff=cutoff, features=GROUPS[group])
                if score(name, config, logistic_predict(model, validation.matrix, config)):
                    models[name] = model
    primary = max(protocol['primary_candidates'], key=lambda n: rank(selected[n]['metrics']))
    majority = DummyClassifier(strategy='most_frequent').fit(training.matrix, training.labels)
    models['majority'] = majority
    prior = float(np.mean(training.labels))
    bundle = dict(models=models, selected=selected, primary=primary, prior=prior)
    return bundle, table


def permutation_check(training, validation, config, seeds):
    rows = []
    assignments = sorted({key['assignment_id'] for key in training.keys})
    for seed in seeds:
        rng = np.random.default_rng(seed)
        shuffled = training.labels.copy()
        for assignment in assignments:
            mask = np.asarray([k['assignment_id'] == assignment for k in training.keys])
            shuffled[mask] = rng.permutation(shuffled[mask])
        model = fit_logistic(training.matrix, shuffled, config['group'], config['C'])
        predicted = logistic_predict(model, validation.matrix, config)
        rows.append(dict(seed=seed, metrics=report(validation.labels, predicted,
                                                  validation.keys, validation.excluded)))
    return dict(seeds=seeds, draws=rows, summary=distribution([r['metrics'] for r in rows]))


def predictions(bundle, matrix, protocol):
    # This boundary deliberately receives no labels, identifiers or provenance.
    result = {'rule': rule_predict(bundle['selected']['rule']['config'], matrix)}
    for name in ('logistic_count_timing', 'logistic_size', 'logistic_combined'):
        result[name] = logistic_predict(bundle['models'][name], matrix, bundle['selected'][name]['config'])
    result['majority'] = bundle['models']['majority'].predict(matrix).astype(int)
    for seed in range(protocol['random_seeds']['start'], protocol['random_seeds']['stop_exclusive']):
        result['random_' + str(seed)] = (
            np.random.default_rng(seed).random(len(matrix)) < bundle['prior']).astype(int)
    return result
