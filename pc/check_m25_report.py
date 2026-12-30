"""Check report source structure, artifact references and final numeric tables."""
from pathlib import Path
import re

import m20_common as common


def check():
    """Static source/evidence checks; does not claim to compile or render TeX."""
    root = common.ROOT / 'report'
    main = (root / 'final_report.tex').read_text(encoding='utf-8')
    addendum = (root / 'results_addendum.tex').read_text(encoding='utf-8')
    source = main.replace(r'\input{results_addendum}', addendum)
    source = re.sub(r'(?<!\\)%[^\n]*', '', source)
    body = source.split(r'\begin{document}', 1)[1]
    images = re.findall(r'\\(?:includegraphics(?:\[[^]]*\])?|figureorspace)\{([^}]+)\}', body)
    missing = [name for name in images if not (root / name).is_file()]
    if missing:
        raise ValueError('Missing report figures: ' + str(missing))
    labels = re.findall(r'\\label\{([^}]+)\}', source)
    refs = re.findall(r'\\ref\{([^}]+)\}', source)
    if len(labels) != len(set(labels)) or set(refs) - set(labels):
        raise ValueError('Duplicate labels or unresolved figure/table references')
    stack = []
    for token in re.finditer(r'\\(begin|end)\{([^}]+)\}', source):
        if token[1] == 'begin':
            stack.append(token[2])
        elif not stack or stack.pop() != token[2]:
            raise ValueError('Unbalanced TeX environment: ' + token.group())
    if stack or 'tbd' in source.lower() or 'TO COMPLETE' in source:
        raise ValueError('Unfinished or unbalanced report source')
    depth = 0
    for brace in re.findall(r'(?<!\\)[{}]', source):
        depth += 1 if brace == '{' else -1
        if depth < 0:
            raise ValueError('Unbalanced TeX braces')
    if depth:
        raise ValueError('Unbalanced TeX braces')
    data = common.read(common.ROOT / 'results/m23/comparison.json')
    metrics = source.split('label{tab:final-inference}')[1].split(r'\end{table}')[0]
    groups = source.split('label{tab:final-features}')[1].split(r'\end{table}')[0]
    for mode, value in data['inference'].items():
        primary = value['models'][value['primary']]['pooled']
        expected = mode + ' & ' + ' & '.join(format(primary[k], '.4f') for k in (
            'precision', 'recall', 'f1', 'false_positive_rate', 'balanced_accuracy'))
        if expected not in metrics:
            raise ValueError('Incorrect final primary row: ' + mode)
        expected = mode + ' & ' + ' & '.join(format(value['models'][k]['pooled']['f1'], '.4f')
            for k in ('logistic_count_timing', 'logistic_size', 'logistic_combined'))
        if expected not in groups:
            raise ValueError('Incorrect feature-group row: ' + mode)
    costs = data['costs']['all']
    modes = ('B0', 'D1', 'D2', 'D3')
    expected_rows = {
        'Returned messages / session': [str(costs[m]['reliability']['sent_genuine_messages'] // costs[m]['sessions']) for m in modes],
        'Mean outbound IPv4 bytes': [format(costs[m]['primary_ipv4_bytes']['mean'], ',.0f') for m in modes],
        'Median onset latency (ms)': [format(costs[m]['event_latency_ms']['median'], ',.2f') for m in modes],
        'Onset latency p95 (ms)': [format(costs[m]['event_latency_ms']['p95'], ',.2f') for m in modes],
        'Minimum sampled heap (bytes)': [format(costs[m]['session_minimum_free_heap_bytes']['minimum'], ',.0f') for m in modes],
        'Mean paired change (': [format(costs[m]['paired_overhead_percent']['mean'], '+.2f') if m != 'B0' else '0.00' for m in modes]}
    table = source.split('label{tab:final-overhead}')[1].split(r'\end{table}')[0]
    for key, values in expected_rows.items():
        line = next(line for line in table.splitlines() if key in line)
        actual = [v.strip().replace('$', '').replace('\\', '').strip() for v in line.split('&')[1:]]
        if actual != values:
            raise ValueError('Incorrect cost row: ' + key)
    for name in ('Shane', 'Pandula', 'Kopperumdevi', 'Rajiv', 'Rubina'):
        if name not in source:
            raise ValueError('Missing contribution attribution: ' + name)
    return dict(ok=True, figures=len(images), references=len(refs),
                final_primary_rows=4, feature_group_rows=4, cost_rows=len(expected_rows),
                validation='Static source/evidence checks only; TeX compilation not performed')


if __name__ == '__main__':
    print(check())
