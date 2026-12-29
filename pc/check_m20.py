"""Independently rebuild M20 evidence and fail closed on missing or altered data."""
import argparse
from pathlib import Path
import tempfile

from build_phase4_dataset import build
import m20_common as common


def assess(state_path, dataset):
    result = dict(milestone='M20', ok=False, milestone_complete=False, errors=[])
    try:
        dataset = common.private_path(dataset)
        saved = common.read(dataset / 'dataset-manifest.json')
        with tempfile.TemporaryDirectory(prefix='m20-recheck-', dir=common.ROOT / 'data') as directory:
            common.private_path(directory)
            regenerated = build(state_path, Path(directory) / 'rebuilt')
            if saved != regenerated:
                raise ValueError('Dataset manifest differs from independent source rebuild')
            for entry in saved['records']:
                for key in ('features', 'labels'):
                    path = (dataset / entry[key]).resolve()
                    if not path.is_relative_to(dataset) or common.sha(path) != entry[key + '_sha256']:
                        raise ValueError('Dataset artifact changed or escaped its directory')
                schema = common.read((dataset / entry['features']).parent / 'feature-schema.json')
                if schema != common.read(common.PROTOCOL)['feature_schema']:
                    raise ValueError('Dataset feature whitelist/schema changed')
        result.update(ok=True, milestone_complete=True, accepted_recordings=len(saved['records']),
            protocol_sha256=saved['protocol_sha256'], reservations_sha256=saved['reservations_sha256'],
            dataset_manifest_sha256=common.sha(dataset / 'dataset-manifest.json'),
            limitations=['Labels and split metadata remain private; no model training or final scoring performed.',
                         'LED evidence is logged commands; sampled heap does not measure transient allocation peaks.'])
    except (OSError, ValueError, RuntimeError, KeyError, TypeError) as error:
        result['errors'].append(str(error))
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state', type=Path, required=True)
    parser.add_argument('--dataset', type=Path, required=True)
    parser.add_argument('--output', type=Path, default=common.ROOT / 'results/m20_summary.json')
    args = parser.parse_args(argv)
    report = assess(args.state, args.dataset)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    common.store(args.output, report)
    print(report)
    return 0 if report['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
