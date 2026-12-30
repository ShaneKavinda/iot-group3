"""Rebuild M23 from freshly audited upstream artifacts and verify every output."""
import argparse
from pathlib import Path
import tempfile

import m20_common as common
import m23_comparison as comparison
import run_m23 as runner
from train_attacker import verify_seal


def assess(run):
    """Return a public audit with completion only after a full rebuild."""
    result = dict(milestone='M23', ok=False, milestone_complete=False, gate4_passed=False, errors=[])
    try:
        run = common.private_path(run)
        verify_seal(run / 'analysis-manifest.json')
        manifest = common.read(run / 'analysis-manifest.json')
        if manifest['source_sha256'] != runner.sources() or manifest['versions'] != runner.versions():
            raise ValueError('M23 sources or dependency versions changed')
        for name, digest in manifest['private_sha256'].items():
            if Path(name).name != name:
                raise ValueError('Invalid private artifact name')
            verify_seal(run / name)
            if common.sha(run / name) != digest:
                raise ValueError('Private artifact binding changed')
        if common.read(run / 'protocol.json') != comparison.design():
            raise ValueError('M23 protocol changed')
        dataset, costs, evaluation, bindings, audits = runner.load_inputs(manifest['m21'], manifest['m22'])
        if bindings != manifest['inputs']:
            raise ValueError('Upstream input bindings changed')
        records, public = comparison.compare(dataset, costs, evaluation)
        if (records != common.read(run / 'comparisons.json')
                or public != common.read(run / 'comparison.json')
                or audits != common.read(run / 'upstream-audits.json')):
            raise ValueError('Independent comparison or upstream audit rebuild differs')
        public_output = Path(manifest['public_output']).resolve()
        if not public_output.is_relative_to((common.ROOT / 'results').resolve()):
            raise ValueError('Public output escaped results/')
        expected = {'comparison.json', 'inference.csv', 'costs.csv'} | {
            name + '.' + ext for name in comparison.design()['required_figures']
            for ext in comparison.design()['plots']['formats']}
        if (set(manifest['public_sha256']) != expected
                or {p.name for p in public_output.iterdir()} != expected):
            raise ValueError('Missing or unexpected public artifact')
        with tempfile.TemporaryDirectory(prefix='m23-recheck-', dir=common.ROOT / 'data') as directory:
            rebuilt = runner.publish(public, records, Path(directory) / 'public')
            actual = {name: common.sha(public_output / name) for name in expected}
            if rebuilt != manifest['public_sha256'] or actual != rebuilt:
                raise ValueError('Public tables or deterministic figures differ from independent rebuild')
        if manifest['source_sha256'] != runner.sources() or manifest['versions'] != runner.versions():
            raise ValueError('M23 sources or dependency versions changed during verification')
        if any(common.sha(value['path']) != value['sha256'] for value in bindings.values()):
            raise ValueError('Upstream inputs changed during verification')
        result.update(ok=True, milestone_complete=True, gate4_passed=True,
            recordings=len(records), held_out_sessions_per_mode=2,
            figure_families=comparison.design()['required_figures'],
            dataset_manifest_sha256=bindings['dataset']['sha256'],
            input_sha256={k: v['sha256'] for k, v in bindings.items()},
            source_sha256=manifest['source_sha256'], public_sha256=rebuilt,
            analysis_git=manifest['git'], versions=manifest['versions'],
            limitations=public['limitations'])
    except (OSError, ValueError, RuntimeError, KeyError, TypeError) as error:
        # Public errors use artifact basenames/types, never raw exception paths.
        result['errors'].append(type(error).__name__ + ': M23 verification failed; inspect private evidence.')
    return result


def main(argv=None):
    """Command-line entry point."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', type=Path, required=True)
    parser.add_argument('--output', type=Path, default=common.ROOT / 'results/m23_summary.json')
    args = parser.parse_args(argv)
    result = assess(args.run)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    common.store(args.output, result)
    print(dict(ok=result['ok'], milestone_complete=result['milestone_complete'], errors=result['errors']))
    return 0 if result['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
