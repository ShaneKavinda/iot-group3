"""Final deliverable audit; absent human peer reproduction keeps Gate 5 closed."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

import m20_common as common
import run_m23
from check_m25_report import check as report_check


def peer_check(path):
    """Validate an actual peer's evidence record; never manufacture one."""
    if path is None:
        return dict(ok=False, status='not_performed',
                    reason='User confirmed hardware was available to only one member; no independent peer reproduction reported.')
    record = common.read(common.private_path(path))
    if record.get('status') != 'completed':
        return dict(ok=False, status='not_performed', reason='Peer evidence is a template or incomplete record.')
    operator = record.get('operator')
    if not isinstance(operator, str) or not operator.strip() or operator.lower() in ('codex', 'claude', 'assistant', 'ai'):
        raise ValueError('A named human peer is required; assistant work is not peer reproduction')
    for key in ('independent_team_member', 'secrets_provisioned_locally', 'collection_performed', 'analysis_reproduced'):
        if record.get(key) is not True:
            raise ValueError('Independent physical collection and analysis with local secrets must be attested')
    if not record.get('statement') or not record.get('commands'):
        raise ValueError('Peer statement and actual commands are required')
    for key in ('run_manifest', 'collection_log', 'analysis_log'):
        target = common.private_path(record[key])
        if common.sha(target) != record['artifact_sha256'][key]:
            raise ValueError('Peer artifact hash mismatch: ' + key)
    run = common.private_path(record['run_manifest']).parent
    session = common.read(run / 'session.json')
    if (session['status'] != 'captured' or not session.get('capture_enabled') or not session.get('m11_ok')
            or not common.read(run / 'summary.json')['ok'] or not common.read(run / 'pcaps/quality-report.json')['ok']):
        raise ValueError('Peer run and analysis must pass their declared checks')
    return dict(ok=True, status='completed', operator=operator,
                record_sha256=common.sha(path), artifact_sha256=record['artifact_sha256'])


def check(peer=None):
    """Separate technical readiness from the independent-person requirement."""
    result = dict(milestone='M27', technical_checks_ok=False, milestone_complete=False,
                  gate5_passed=False, blockers=[], checks={})
    try:
        environment = subprocess.run([sys.executable, str(common.ROOT / 'pc/check_environment.py')],
                                     capture_output=True, text=True, check=False)
        info = json.loads(environment.stdout)
        result['checks']['pinned_environment'] = environment.returncode == 0 and info['ok']
        pip = subprocess.run([sys.executable, '-m', 'pip', 'check'], capture_output=True, text=True, check=False)
        result['checks']['dependency_consistency'] = pip.returncode == 0
        result['checks']['report_source'] = report_check()['ok']
        final = common.read(common.ROOT / 'data/m27_m23_audit.json')
        result['checks']['fresh_m23_rebuild'] = bool(final['ok'] and final['gate4_passed']
                                                   and final['source_sha256'] == run_m23.sources())
        prepared = common.read(common.ROOT / 'data/m26_preparation_v1/preparation-manifest.json')
        result['checks']['demo_bundle'] = all(common.sha(common.ROOT / 'results/m26' / name) == digest
                                              for name, digest in prepared['public_sha256'].items())
        tracked = subprocess.check_output(['git', 'ls-files', 'data/*', 'broker/local/*',
            'pico/config.py', 'pc/config.local.json', 'broker/mosquitto.local.conf',
            '*.key', '*.pcap', '*.pcapng'], cwd=common.ROOT, text=True).splitlines()
        result['checks']['no_tracked_private_artifact_paths'] = not tracked
        pdf_review = common.ROOT / 'data/m27_pdf_review.json'
        if pdf_review.exists():
            review = common.read(pdf_review)
            pdf = common.ROOT / 'output/pdf/final_report.pdf'
            result['checks']['report_pdf_review'] = bool(review['visual_review_passed']
                and review['pages_reviewed'] == review['pages'] and common.sha(pdf) == review['pdf_sha256']
                and all(common.sha(common.ROOT / name) == digest for name, digest in review['source_sha256'].items()))
        else:
            result['checks']['report_pdf_review'] = False
        result['checks']['handoff_documents'] = all((common.ROOT / p).is_file() for p in (
            'docs/M27-reproduction.md', 'docs/M27-deliverables.md', 'experiments/peer_reproduction.example.json'))
        result['technical_checks_ok'] = all(result['checks'].values())
        result['blockers'].extend(key for key, passed in result['checks'].items() if not passed)
        result['peer_reproduction'] = peer_check(peer)
        if not result['peer_reproduction']['ok']:
            result['blockers'].append('Independent human peer reproduction not performed')
        result['milestone_complete'] = result['technical_checks_ok'] and result['peer_reproduction']['ok']
        result['gate5_passed'] = result['milestone_complete']
        result['scope'] = 'Agent technical checks are not independent team-member reproduction.'
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        result['blockers'].append(type(error).__name__ + ': final audit could not complete; inspect local evidence')
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--peer-record', type=Path)
    parser.add_argument('--output', type=Path, default=common.ROOT / 'results/m27_summary.json')
    args = parser.parse_args(argv)
    result = check(args.peer_record)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    common.store(args.output, result)
    print(dict(technical_checks_ok=result['technical_checks_ok'],
               milestone_complete=result['milestone_complete'], blockers=result['blockers']))
    return 0 if result['milestone_complete'] else 2 if result['technical_checks_ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
