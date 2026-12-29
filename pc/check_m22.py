"""Independently rebuild M22 measurements and verify frozen analysis inputs."""
import argparse
from pathlib import Path
import tempfile
import importlib.metadata
import platform

import m20_common as common
import run_m22 as runner
from train_attacker import verify_seal


def assess(run):
    result = dict(milestone='M22', ok=False, milestone_complete=False, errors=[])
    try:
        run = common.private_path(run)
        verify_seal(run / 'analysis-manifest.json')
        verify_seal(run / 'cost-report.json')
        manifest = common.read(run / 'analysis-manifest.json')
        if (manifest['source_sha256'] != runner.sources()
                or manifest['protocol_sha256'] != common.sha(run / 'protocol.json')
                or manifest['report_sha256'] != common.sha(run / 'cost-report.json')
                or common.read(run / 'protocol.json') != runner.design()
                or manifest['state_sha256'] != common.sha(common.private_path(manifest['state']))
                or manifest['dataset_manifest_sha256'] != common.sha(common.private_path(manifest['dataset']) / 'dataset-manifest.json')
                or manifest['versions'] != dict(python=platform.python_version(), numpy=importlib.metadata.version('numpy'))):
            raise ValueError('Changed analysis sources, versions, rules or input bindings')
        saved = common.read(run / 'cost-report.json')
        with tempfile.TemporaryDirectory(prefix='m22-recheck-', dir=common.ROOT / 'data') as directory:
            regenerated = runner.analyze(manifest['state'], manifest['dataset'], Path(directory) / 'rebuilt')
            if regenerated != saved:
                raise ValueError('Independent cost rebuild differs from sealed results')
        result.update(ok=True, milestone_complete=True, recordings=len(saved['records']),
            paired_blocks=8, modes=saved['modes'], analysis_protocol=runner.design(),
            dataset_manifest_sha256=manifest['dataset_manifest_sha256'], report_sha256=manifest['report_sha256'],
            source_sha256=manifest['source_sha256'], versions=manifest['versions'], analysis_git=manifest['git'],
            limitations=['IPv4 bytes at PC capture; includes ACKs/retransmissions, not Wi-Fi airtime or Ethernet framing.',
                'Latency uses actual simulated-workload transitions, affine USB mapping and recorded clock uncertainty.',
                'Latency p95 is descriptive; no event/window bootstrap or population confidence interval.',
                'Reliability counts include full session warmup/tail; bandwidth uses the declared 600 s interval.',
                'Only accepted healthy M20 sessions; excluded attempts and M18 stress runs are not failure-rate samples.',
                'Sampled free heap does not measure transient allocation peaks.',
                'Unique delivered sensor sample IDs, explicit merge/reset-cause/crash counters may be unavailable; null means unmeasured.',
                'M22 seals current receipt files and corroborates them with M20-sealed subscriber/device logs; M20 manifests are unchanged.',
                'Payload temperatures follow the simulated workload while real BMP280 readings are sampled privately.',
                'Energy and radio power are not measured.'])
    except (OSError, ValueError, RuntimeError, KeyError, TypeError) as error:
        result['errors'].append(str(error))
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', type=Path, required=True)
    parser.add_argument('--output', type=Path, default=common.ROOT / 'results/m22_summary.json')
    args = parser.parse_args(argv)
    result = assess(args.run)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    common.store(args.output, result)
    print(dict(ok=result['ok'], milestone_complete=result['milestone_complete'], errors=result['errors']))
    return 0 if result['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
