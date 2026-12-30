"""Generate sealed M23 comparisons after fresh frozen-evidence audits."""
import argparse
import csv
import importlib.metadata
from pathlib import Path
import platform
import subprocess
import sys

import check_m21
import check_m22
import m20_common as common
import m23_comparison as comparison
from plot_m23 import render
from train_attacker import seal, verify_seal


def sources():
    """Hash the complete M23 implementation and reused numerical code."""
    names = ('m23_comparison.py', 'run_m23.py', 'check_m23.py', 'plot_m23.py',
             'm22_metrics.py', 'm20_common.py', 'train_attacker.py')
    paths = [common.ROOT / 'pc' / name for name in names] + [comparison.PROTOCOL]
    return {p.relative_to(common.ROOT).as_posix(): common.sha(p) for p in paths}


def versions():
    """Record the installed rendering and numerical environment."""
    return dict(python=platform.python_version(), **{name: importlib.metadata.version(name)
                for name in ('numpy', 'matplotlib', 'pillow', 'fonttools', 'contourpy')})


def load_inputs(m21, m22):
    """Freshly audit upstream evidence, returning verified private inputs."""
    m21, m22 = common.private_path(m21), common.private_path(m22)
    for folder, name in ((m21, 'test-report.json'), (m22, 'cost-report.json'),
                         (m22, 'analysis-manifest.json')):
        verify_seal(folder / name)
    audits = dict(m21=check_m21.assess(m21), m22=check_m22.assess(m22))
    for name, audit in audits.items():
        if not audit['ok'] or not audit['milestone_complete']:
            raise ValueError(name + ' audit failed: ' + '; '.join(audit['errors']))
    manifest = common.read(m22 / 'analysis-manifest.json')
    dataset_path = common.private_path(manifest['dataset']) / 'dataset-manifest.json'
    dataset_sha = common.sha(dataset_path)
    protocol21 = common.read(m21 / 'protocol.json')
    protocol22 = common.read(m22 / 'protocol.json')
    report = common.read(m22 / 'cost-report.json')
    if (any(a['dataset_manifest_sha256'] != dataset_sha for a in audits.values())
            or report['dataset_manifest_sha256'] != dataset_sha
            or protocol21['phase4_protocol_sha256'] != protocol22['phase4_protocol_sha256']):
        raise ValueError('M21/M22 dataset or phase-4 protocol mismatch')
    paths = {'dataset': dataset_path, 'm21_protocol': m21 / 'protocol.json',
             'm21_report': m21 / 'test-report.json', 'm21_lock': m21 / 'lock.json',
             'm22_protocol': m22 / 'protocol.json', 'm22_report': m22 / 'cost-report.json',
             'm22_manifest': m22 / 'analysis-manifest.json'}
    bindings = {key: dict(path=str(path), sha256=common.sha(path)) for key, path in paths.items()}
    return (common.read(dataset_path), report, common.read(m21 / 'test-report.json'),
            bindings, audits)


def publish(public, records, output):
    """Write the allowlisted public tables and figures."""
    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    common.store(output / 'comparison.json', public)
    rows = []
    for mode in comparison.MODES:
        for name, model in public['inference'][mode]['models'].items():
            for scope, metric in [('pooled', model['pooled'])] + [
                    ('session_' + str(i + 1), value) for i, value in enumerate(model['held_out_sessions'])]:
                rows.append(dict(mode=mode, detector=name, scope=scope, **{
                    key: metric[key] for key in ('precision', 'recall', 'f1', 'false_positive_rate',
                                                'balanced_accuracy', 'support', 'excluded_windows')},
                    confusion_matrix=str(metric['confusion_matrix'])))
    with (output / 'inference.csv').open('w', newline='', encoding='utf-8') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    rows = []
    for scope, modes in public['costs'].items():
        for mode, value in modes.items():
            rows.append(dict(scope=scope, mode=mode, sessions=value['sessions'],
                mean_ipv4_bytes=value['primary_ipv4_bytes']['mean'],
                mean_paired_overhead_percent=value['paired_overhead_percent']['mean'],
                ratio_of_totals_overhead_percent=value['ratio_of_totals_overhead_percent'],
                latency_median_ms=value['event_latency_ms']['median'],
                latency_p95_ms=value['event_latency_ms']['p95'],
                max_clock_uncertainty_ms=value['max_clock_uncertainty_ms'],
                minimum_sampled_free_heap_bytes=value['session_minimum_free_heap_bytes']['minimum'],
                sent=value['reliability']['sent_genuine_messages'],
                delivered=value['reliability']['delivered_unique_messages'],
                actual_events=value['reliability']['actual_events'],
                missing_events=value['reliability']['events_missing']))
    with (output / 'costs.csv').open('w', newline='', encoding='utf-8') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    render(public, records, output)
    return {p.name: common.sha(p) for p in sorted(output.iterdir())}


def analyze(m21, m22, output, public_output, invocation=None):
    """Build a new sealed run without overwriting existing evidence."""
    output = common.private_path(output)
    public_output = Path(public_output).resolve()
    if not public_output.is_relative_to((common.ROOT / 'results').resolve()):
        raise ValueError('Public M23 artifacts must stay under results/')
    if output.exists() or public_output.exists():
        raise ValueError('M23 refuses to overwrite an existing output directory')
    initial, environment = sources(), versions()
    output.mkdir(parents=True, exist_ok=False)
    common.store(output / 'protocol.json', comparison.design())
    dataset, costs, evaluation, bindings, audits = load_inputs(m21, m22)
    records, public = comparison.compare(dataset, costs, evaluation)
    common.store(output / 'comparisons.json', records)
    common.store(output / 'comparison.json', public)
    # Audits are private: their errors/provenance may contain local paths.
    common.store(output / 'upstream-audits.json', audits)
    hashes = publish(public, records, public_output)
    if sources() != initial or versions() != environment or any(
            common.sha(value['path']) != value['sha256'] for value in bindings.values()):
        raise ValueError('Sources, versions or inputs changed during comparison')
    private_hashes = {name: common.sha(output / name) for name in (
        'protocol.json', 'comparisons.json', 'comparison.json', 'upstream-audits.json')}
    revision = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=common.ROOT, text=True).strip()
    status = subprocess.check_output(['git', 'status', '--porcelain'], cwd=common.ROOT, text=True)
    manifest = dict(revision=comparison.design()['revision'],
        m21=str(common.private_path(m21)), m22=str(common.private_path(m22)),
        public_output=str(public_output), inputs=bindings, source_sha256=initial,
        versions=environment, invocation=invocation or [],
        git=dict(revision=revision, dirty=bool(status)),
        private_sha256=private_hashes, public_sha256=hashes)
    common.store(output / 'analysis-manifest.json', manifest)
    for name in (*private_hashes, 'analysis-manifest.json'):
        seal(output / name)
    return public


def main(argv=None):
    """Command-line entry point."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--m21', type=Path, required=True)
    parser.add_argument('--m22', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--public-output', type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        analyze(args.m21, args.m22, args.output, args.public_output,
                [sys.executable, 'pc/run_m23.py', *(sys.argv[1:] if argv is None else argv)])
        print('M23 comparisons generated; run check_m23.py before closing Gate 4.')
        return 0
    except (OSError, ValueError, RuntimeError, KeyError, TypeError) as error:
        parser.exit(1, 'M23 stopped; partial evidence retained: ' + str(error) + '\n')


if __name__ == '__main__':
    raise SystemExit(main())
