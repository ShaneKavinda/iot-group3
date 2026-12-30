"""Prepare a recorded-evidence demonstration without operating hardware."""
import argparse
import html
import os
from pathlib import Path
import re
import shutil

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

from check_m09 import assess, fields
from train_attacker import verify_seal
import m20_common as common


def physical_evidence(run, output):
    """Freshly audit the accepted real-sensor recording and plot its own logs."""
    audit = assess(run)
    if not audit['ok']:
        raise ValueError('Recorded physical-system audit failed; cannot prepare accepted demo')
    observation = audit['alarm']['independent_led_observation']
    if not observation['led_on'] or not observation['led_off_after_on']:
        raise ValueError('Independent physical LED observation required')
    samples = fields((run / 'device.log').read_text(encoding='utf-8').splitlines(), 'elapsed_s=')
    settings = common.read(run / 'manifest.json')
    fig, axes = plt.subplots(2, 1, figsize=(11, 5), sharex=True)
    t = [float(s['elapsed_s']) for s in samples]
    axes[0].plot(t, [float(s['proc_temp_c']) for s in samples], label='processed real temperature')
    axes[0].axhline(settings['on_c'], color='#b64223', linestyle='--', label='ON threshold')
    axes[0].axhline(settings['off_c'], color='#247645', linestyle=':', label='OFF threshold')
    axes[0].set_ylabel('Temperature (deg C)')
    axes[0].legend(fontsize=8)
    axes[1].step(t, [int(s['led_state']) for s in samples], where='post')
    axes[1].set(xlabel='Device elapsed seconds (historical real-sensor recording)',
                ylabel='Logged LED command', yticks=[0, 1], yticklabels=['OFF', 'ON'])
    fig.suptitle('Accepted physical system: real sensor, local threshold/LED, verified TLS subscriber')
    fig.tight_layout()
    fig.savefig(output / 'physical-system.png', dpi=140, metadata={'Software':'M26'})
    plt.close(fig)
    reconciled = next(iter(audit['reconciliation'].values()))
    public = dict(fresh_application_audit_ok=True, independent_led_on_then_off=True,
        historical_observation_date=observation['recorded_utc'][:10],
        valid_samples=audit['sample_count'], sensor_span_s=audit['sample_span_s'],
        telemetry_receipts=audit['telemetry_received'], alarm_receipts=len(audit['alarm']['received_event_ids']),
        returned_attempts=reconciled['attempted'], receipts=len(reconciled['received']),
        minimum_sampled_heap_bytes=audit['min_sampled_free_heap_bytes'],
        tls_subscriber_evidence_verified=True)
    return public, audit


def comparison_evidence(run):
    """Verify bindings to the already audited M23 presentation artifacts."""
    verify_seal(run / 'analysis-manifest.json')
    manifest = common.read(run / 'analysis-manifest.json')
    for name, digest in manifest['private_sha256'].items():
        if Path(name).name != name:
            raise ValueError('Invalid private artifact name')
        verify_seal(run / name)
        if common.sha(run / name) != digest:
            raise ValueError('M23 private binding changed')
    public = Path(manifest['public_output']).resolve()
    if not public.is_relative_to(common.ROOT / 'results'):
        raise ValueError('M23 public artifacts escaped results/')
    for name, digest in manifest['public_sha256'].items():
        if Path(name).name != name or common.sha(public / name) != digest:
            raise ValueError('M23 public artifact changed')
    saved_audit = common.read(common.ROOT / 'results/m23_summary.json')
    if (not saved_audit['ok'] or not saved_audit['gate4_passed']
            or saved_audit['public_sha256'] != manifest['public_sha256']):
        raise ValueError('M23 independent audit and artifact bindings disagree')
    return common.read(public / 'comparison.json'), manifest, public


def presentation(report, output):
    """Write a local HTML presentation with speaker notes and no external assets."""
    def table(headers, data):
        return '<table><tr>' + ''.join('<th>' + html.escape(v) + '</th>' for v in headers) + '</tr>' + ''.join(
            '<tr>' + ''.join('<td>' + html.escape(str(v)) + '</td>' for v in row) + '</tr>' for row in data) + '</table>'
    def image(name, alt):
        return '<img src="' + name + '" alt="' + html.escape(alt) + '">'
    physical = report['physical_system']
    inference = report['controlled']['inference']
    costs = report['controlled']['costs']['all']
    modes = ('B0', 'D1', 'D2', 'D3')
    scores = [[m, inference[m]['primary'], format(inference[m]['models'][inference[m]['primary']]['pooled']['f1'], '.4f'),
               format(inference[m]['models'][inference[m]['primary']]['pooled']['balanced_accuracy'], '.4f')] for m in modes]
    cost_rows = [[m, format(costs[m]['paired_overhead_percent']['mean'], '+.2f') + '%',
                  format(costs[m]['event_latency_ms']['p95'], '.2f'),
                  costs[m]['session_minimum_free_heap_bytes']['minimum']] for m in modes]
    pages = [
        ('What the system demonstrates', '<p>Real Pico W + BMP280 sensing, local LED alarms and verified MQTT/TLS; '
         'metadata-only inference and its privacy/cost tradeoffs.</p>' + image('assets/architecture.png', 'Architecture and private evaluator boundary'),
         '0:00-0:45. Identify trusted endpoints and distinguish payload confidentiality from metadata privacy.'),
        ('Recorded physical-system demonstration', '<p>Historical physical observation: ' + physical['historical_observation_date'] +
         '. This page is saved evidence, not a new live board run.</p>' + image('physical-system.png', 'Real temperature and LED commands') +
         table(['Samples / span (s)', 'Telemetry', 'Alarms', 'Receipts / attempts', 'Independent LED observation'],
               [[str(physical['valid_samples']) + ' / ' + str(physical['sensor_span_s']), physical['telemetry_receipts'],
                 physical['alarm_receipts'], str(physical['receipts']) + ' / ' + str(physical['returned_attempts']), 'ON then OFF confirmed']]),
         '0:45-2:00. Explain filtering and hysteresis. LED commands are supported by the saved human observation; TLS receipt IDs reconcile.'),
        ('What the attacker sees', '<p>The predictor receives 20 numeric traffic features, not sensor values, '
         'MQTT plaintext, USB logs, receipt timestamps or test labels. It predicts activation OR clearing onset per 5-second window, not continuous alarm state.</p>'
         '<p>Controlled evaluation: 32 accepted recordings; 4 train, 2 validation, 2 test sessions per mode. '
         'Physical networking and LED are real; scheduled temperature input drives controlled alarm onsets.</p>',
         '2:00-2:45. Separate privileged evaluator truth from attacker inputs. PC capture is an on-path proxy, not a radio monitor.'),
        ('Frozen held-out inference', table(['Mode', 'Selected primary', 'F1', 'Balanced accuracy'], scores) +
         image('assets/inference.png', 'Held-out inference and separate reference controls'),
         '2:45-4:00. D1 is ineffective against the selected attacker. D3 primary always predicts positive. Schedule-position leakage persists; no universal privacy claim.'),
        ('Costs of the defenses', table(['Mode', 'Mean paired IPv4 overhead', 'Onset p95 (ms)', 'Min sampled heap (bytes)'], cost_rows) +
         image('assets/bytes_overhead.png', 'All-session and held-out byte scopes'),
         '4:00-5:00. Table uses all 8 accepted sessions per mode. Explain negative D2 overhead and delayed alarm delivery. Bytes are not battery measurements; sampled heap is not peak allocation.'),
        ('Matched privacy/delay tradeoff', image('assets/tradeoffs.png', 'Two held-out blocks per mode: privacy and cost tradeoffs') +
         '<p>This figure uses held-out blocks only. Its cost population differs from the preceding all-session table.</p>',
         '5:00-5:45. Keep the two cost populations distinct. Only two held-out sessions per mode; clock bounds are not confidence intervals.'),
        ('Recent real-sensor demo: supplementary', image('assets/live-predictions.png', 'Recent real-sensor prediction patterns and strict replay statuses') +
         '<p>Primary positive windows: B0 2/15, D1 2/15, D2 4/15, D3 15/15; two logged transitions per run. '
         'All captures pass; D1-D3 strict replay retains 100 ns anchor differences. No calibrated onset accuracy is claimed.</p>',
         '5:45-6:45. D3 over-triggers most clearly; D2 also has surplus positive windows. Receipt annotations are not onset labels. Do not describe this page as a fully verified live predictor.'),
        ('Recovery and conclusion', '<p>Use the saved-evidence route if the bench is unavailable. For a live attempt, use Stop and restore, '
         'wait for cleanup and keep incomplete logs. Never bypass TLS or overwrite rejected evidence.</p>'
         '<p>D1 leaves tested inference intact; D2/D3 trade lower tested discrimination for delivery delay. '
         'No universal privacy, deployment reliability or battery-saving claim.</p>'
         '<p><a href="demo-script.md">Timed presenter script</a> | <a href="recovery.md">Recovery checklist</a> | '
         '<a href="summary.json">Preparation evidence</a></p>',
         '6:45-7:30. State outstanding peer reproduction and PDF layout work. Preparing this deck does not attest a new live presentation or create a video.')]
    sections = ''.join('<section><h1>' + html.escape(title) + '</h1>' + content +
                       '<details><summary>Speaker notes</summary><p>' + html.escape(notes) + '</p></details></section>'
                       for title, content, notes in pages)
    document = '''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>M26 recorded-evidence demonstration</title><style>
body{font:18px system-ui,sans-serif;background:#f3f6f9;color:#142d40;margin:0}main{max-width:1150px;margin:auto;padding:28px}
nav{position:sticky;top:0;background:#142d40;color:white;padding:12px;display:flex;gap:18px;align-items:center}
button{font:inherit;padding:5px 18px}h1{font-size:30px}img{display:block;max-width:100%;max-height:510px;margin:12px auto;object-fit:contain}
table{border-collapse:collapse;width:100%;font-size:16px}th,td{border:1px solid #aebfca;padding:8px;text-align:left}
details{margin-top:16px;font-size:16px}a{color:#145c94}section{padding-bottom:30px}[hidden]{display:none}
@media print{nav{display:none}section[hidden]{display:block}section{break-after:page}details{display:block}}
</style><nav><button onclick="showSlide(current-1)">Previous</button><span id="position" aria-live="polite"></span>
<button onclick="showSlide(current+1)">Next</button><span>Saved evidence; no hardware is controlled</span></nav><main>''' + sections + '''</main>
<script>const slides=[...document.querySelectorAll('section')];let current=0;function showSlide(n){current=Math.max(0,Math.min(slides.length-1,n));
slides.forEach((s,i)=>s.hidden=i!==current);document.getElementById('position').textContent=`${current+1} / ${slides.length}`;}
document.addEventListener('keydown',e=>{if(e.key==='ArrowRight')showSlide(current+1);if(e.key==='ArrowLeft')showSlide(current-1);});showSlide(0);</script></html>'''
    (output / 'index.html').write_text(document, encoding='utf-8')
    return len(pages)


def prepare(physical, comparison, output, private):
    """Create new evidence directories and retain original acceptance flags."""
    physical, comparison, private = map(common.private_path, (physical, comparison, private))
    output = Path(output).resolve()
    if not output.is_relative_to(common.ROOT / 'results'):
        raise ValueError('Presentation output must stay under results/')
    if output.exists() or private.exists():
        raise ValueError('Refusing to overwrite an existing demonstration preparation')
    docs = {'demo-script.md': common.ROOT / 'docs/M26-demo-script.md',
            'recovery.md': common.ROOT / 'docs/M26-recovery.md'}
    if not all(p.is_file() for p in docs.values()):
        raise ValueError('Presenter script and recovery checklist are required')
    control, manifest, public_comparison = comparison_evidence(comparison)
    physical_names = ('device.log', 'receipts.jsonl', 'subscriber.log', 'manifest.json', 'led-observation.json')
    physical_hashes = {name: common.sha(physical / name) for name in physical_names}
    # Verify the existing supplementary collection's public bindings without
    # changing any of its failed strict replay flags.
    live_root = common.ROOT / 'results/live_demo_completed_20261230'
    live_manifest = common.read(common.ROOT / 'data/live_demo_completed_analysis_v2/analysis-manifest.json')
    for name in ('summary.json', 'prediction_timeline.png'):
        if common.sha(live_root / name) != live_manifest['public_sha256'][name]:
            raise ValueError('Supplementary live-demo artifact changed')
    output.mkdir(parents=True)
    private.mkdir(parents=True)
    (output / 'assets').mkdir()
    physical_summary, fresh_audit = physical_evidence(physical, output)
    common.store(private / 'physical-audit.json', fresh_audit)
    for name in ('inference.png', 'tradeoffs.png', 'bytes_overhead.png'):
        shutil.copyfile(public_comparison / name, output / 'assets' / name)
    shutil.copyfile(common.ROOT / 'report/figures/architecture.png', output / 'assets/architecture.png')
    shutil.copyfile(live_root / 'prediction_timeline.png', output / 'assets/live-predictions.png')
    for target, source in docs.items():
        def relocate(match):
            href = match[1]
            if '://' in href or href.startswith('#'):
                return match.group()
            path, separator, fragment = href.partition('#')
            relative = os.path.relpath((source.parent / path).resolve(), output).replace(os.sep, '/')
            return '](' + relative + (separator + fragment if separator else '') + ')'
        text = re.sub(r'\]\(([^)]+)\)', relocate, source.read_text(encoding='utf-8'))
        (output / target).write_text(text, encoding='utf-8')
    report = dict(milestone='M26', milestone_complete=True, prepared=True,
        route='Recorded accepted physical evidence + controlled comparison + saved presenter script',
        new_hardware_test=False, new_presentation_performed=False, video_created=False,
        physical_system=physical_summary, controlled=control,
        checks=dict(physical_application_fresh_audit=True, m23_saved_artifact_bindings=True,
                    presenter_script_saved=True, recovery_steps_saved=True),
        limitations=['M23 independent audit is saved evidence; M26 checks its bound public artifacts, not a fresh model/cost rebuild.',
            'Physical LED observation belongs to the accepted historical session, not the recent four-mode demo.',
            'Recent D1-D3 strict live replay failures remain unchanged; supplementary slides are explicitly qualified.',
            'No new video, live presentation, onset accuracy or physical LED observation is claimed.',
            'M27 peer reproduction and Gate 5 remain open.'])
    report['slides'] = presentation(report, output)
    common.store(output / 'summary.json', report)
    if physical_hashes != {name: common.sha(physical / name) for name in physical_names}:
        raise ValueError('Physical evidence changed during preparation')
    assets = {p.relative_to(output).as_posix(): common.sha(p) for p in output.rglob('*') if p.is_file()}
    common.store(private / 'preparation-manifest.json', dict(
        physical_run=str(physical), comparison_run=str(comparison), physical_sha256=physical_hashes,
        m23_manifest_sha256=common.sha(comparison / 'analysis-manifest.json'),
        m23_public_sha256=manifest['public_sha256'], public_sha256=assets,
        source_sha256=common.sha(Path(__file__))))
    print(dict(prepared=True, slides=report['slides'], physical_audit=True, video_created=False))
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--physical-run', type=Path, default=common.ROOT / 'data/experiments/20261224T124825_253556Z')
    parser.add_argument('--comparison-run', type=Path, default=common.ROOT / 'data/m23_analysis_v4')
    parser.add_argument('--output', type=Path, default=common.ROOT / 'results/m26')
    parser.add_argument('--private-output', type=Path, default=common.ROOT / 'data/m26_preparation_v1')
    args = parser.parse_args(argv)
    prepare(args.physical_run, args.comparison_run, args.output, args.private_output)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
