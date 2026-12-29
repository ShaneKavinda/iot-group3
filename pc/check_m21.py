"""Reproduce frozen M21 predictions and metrics without reselecting models."""
import argparse
import json
from pathlib import Path

import joblib

from attacker_data import digest, read_json
from m21_analysis import predict, summarize
from phase4_attacker_data import MODES, ROOT
import run_m21 as runner
from train_attacker import verify_seal
from train_attacker import model_details


def assess(run):
    result = dict(milestone='M21', ok=False, milestone_complete=False, errors=[])
    try:
        run = Path(run).resolve()
        selected, dataset, protocol = runner.locked(run)
        verify_seal(run / 'score-commit.json')
        commit = read_json(run / 'score-commit.json')
        expected = dict(report_sha256=digest(run / 'test-report.json'), lock_sha256=digest(run / 'lock.json'),
            predictions_sha256=digest(run / 'test-predictions.json'),
            label_access_sha256=digest(run / 'test-label-access.json'))
        if commit != expected:
            raise ValueError('Scored artifact binding changed')
        verify_seal(run / 'test-report.json')
        verify_seal(run / 'test-predictions.json')
        verify_seal(run / 'test-label-access.json')
        ledger = runner.ACCESS_ROOT / (protocol['dataset_manifest_sha256'] + '.json')
        verify_seal(ledger)
        dataset.authorize_test(run / 'test-label-access.json')
        # Reproduce numeric predictions, not just stored success flags or metrics.
        payload = read_json(run / 'test-predictions.json')
        bundles = joblib.load(run / 'models.joblib')
        validation_reports = read_json(run / 'validation.json')
        if set(bundles) != set(MODES) or set(payload) != set(MODES):
            raise ValueError('Missing mode in frozen models or predictions')
        for mode in MODES:
            bundle, saved = bundles[mode], selected['modes'][mode]
            if (model_details(bundle) != saved['model_details']
                    or any(bundle[k] != saved[k] for k in ('primary', 'selected', 'prior', 'position'))):
                raise ValueError('Frozen mode choices differ from fitted artifacts')
            data = dataset.load_features(mode, 'test')
            if payload[mode] != dict(keys=data.keys, predictions=predict(bundle, data, protocol)):
                raise ValueError('Regenerated test predictions differ: ' + mode)
            # Validate fitting and selection evidence as well, without any refitting.
            for split in ('train', 'validation'):
                labeled = dataset.join_labels(mode, split, dataset.load_features(mode, split))
                if split == 'validation':
                    validation = summarize(labeled, predict(bundle, labeled, protocol), bundle['primary'])
                    if validation != validation_reports[mode]:
                        raise ValueError('Validation report does not reproduce: ' + mode)
        recomputed = runner.score_result(run, dataset, protocol, payload)
        if recomputed != read_json(run / 'test-report.json'):
            raise ValueError('Independent confusion counts/metrics differ from saved report')
        summaries = {}
        for mode in MODES:
            report = recomputed['modes'][mode]
            summaries[mode] = dict(primary=report['primary'],
                models={name: dict(pooled=row['pooled'], held_out_sessions=list(row['per_session'].values()))
                        for name, row in report['models'].items()},
                random_reference=report['random_reference']['pooled'])
        result.update(ok=True, milestone_complete=True, modes=summaries,
            dataset_manifest_sha256=protocol['dataset_manifest_sha256'], protocol_sha256=digest(run / 'protocol.json'),
            lock_sha256=digest(run / 'lock.json'), predictions_sha256=digest(run / 'test-predictions.json'),
            report_sha256=digest(run / 'test-report.json'), source_sha256=selected['source_sha256'],
            versions=selected['versions'], analysis_git=selected['git'],
            limitations=['Two test sessions per mode; no population confidence interval or window bootstrap.',
                         'Random-reference quantiles describe random draws, not uncertainty across sessions.',
                         'Count/timing includes packet and burst counts; schedule position is a separate control.',
                         'Simulated onset labels and PC capture proxy; no claim of general privacy.'])
    except (OSError, ValueError, RuntimeError, KeyError, TypeError) as error:
        result['errors'].append(str(error))
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', type=Path, required=True)
    parser.add_argument('--output', type=Path, default=ROOT / 'results/m21_summary.json')
    args = parser.parse_args(argv)
    result = assess(args.run)
    # The audit summary is a regenerable report, never a frozen input artifact.
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, allow_nan=False) + '\n', encoding='utf-8')
    print(dict(ok=result['ok'], milestone_complete=result['milestone_complete'], errors=result['errors']))
    return 0 if result['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
