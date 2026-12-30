# M27 final deliverable review

**M27 / Gate 5 remain pending independent peer reproduction.** The user confirmed
that only one team member had the hardware and no peer reproduction was performed.
This audit records technical readiness separately; it does not invent a peer
or reinterpret the assistant's own work as independent human reproduction.

## Source-plan section 14 crosswalk

| Source-plan requirement | Delivered evidence and scope |
|---|---|
| Real pressure/temperature sensor and Pico LED | [M02 hardware record](m02_hardware_record.md), accepted [M09 physical run](M09-pi.md), [M26 preparation](M26-preparation.md) with its historical independent LED observation |
| MQTT with validated TLS server identity | [M05 validation](M05-pi.md), [pinned TLS firmware](../firmware/tls13/README.md); no verification bypass |
| PC broker/subscriber and encrypted capture | [M11 capture procedure](M11-pi.md), [M18 audit](../results/m18_summary.json), accepted M20 raw captures retained privately |
| Passive attacker and metadata-only extraction | [M24 boundaries](M24-architecture.md), canonical numeric schema and [M21 evaluation](M21-evaluation.md) |
| Independent event logs and aligned labels | [M10 clock/event procedure](M10-pi.md), accepted [M20 audit](../results/m20_summary.json); short real-sensor demo lacks calibrated onset labels and is separate |
| Baseline score/confusion matrix | [M21 audit](../results/m21_summary.json), [final report](../report/final_report.tex) |
| Padding, rate and combined defenses | [M18 integration](M18-integration.md), [acceptance](../results/m18_summary.json) |
| Per-defense held-out evaluation | M20's 32 accepted sessions and [M21 frozen evaluation](M21-evaluation.md); two held-out sessions per mode |
| Bandwidth, latency, reliability and RAM | [M22 cost accounting](M22-costs.md), [M23 comparison](M23-results.md); units, scopes, uncertainty and unavailable counters retained |
| Report architecture, methods, settings, figures and limits | [M24](M24-architecture.md), [M25 report/evidence index](M25-results-report.md), adjacent LaTeX addendum and actual figures |

The ten source-plan deliverables are accounted for. M27 adds an independent
person requirement beyond this artifact crosswalk; it remains unmet.
Optional dummy traffic, sensitivity experiments, QoS 1 and instrumented energy
measurements remain optional and no results are invented for them.

## Report build and review status

The report was compiled locally with the official
[Tectonic 0.17.0 release](https://github.com/tectonic-typesetting/tectonic/releases/tag/tectonic%400.17.0),
preserving the LaTeX workflow. Compiler/resource and isolated renderer downloads
are under ignored `data/`, not experiment dependency pins. No report source was
uploaded to a remote compilation service. Layout changes add 25 mm margins and
breakable identifiers; TeX overfull-box warnings were eliminated.

An earlier compiled 21-page build was rendered with the isolated PyMuPDF 2.3
installation. All 21 pages were visually inspected and no out-of-page text
blocks were detected. After a final M26-status paragraph update, compilation
passed again. The permission request to render/copy that latest revision was
declined; that action was not retried. Latest PDF page review and the public
PDF copy therefore remain unverified. No final PDF is delivered on the strength
of an earlier revision's page images.

The local final build command already exercised from the repository root is:

```powershell
Push-Location report
& '..\data\tools\tectonic\tectonic.exe' --untrusted --keep-logs --keep-intermediates --outdir '../data/m27_pdfbuild' final_report.tex
Pop-Location
```

The compiler is an ignored local tool, not included in a fresh checkout. Obtain
the matching official Windows release and its published digest locally before
using that command. Initial runs download required TeX resources. Tectonic
emitted a Fontconfig default-config diagnostic; the reviewed build's fonts and
pages rendered correctly. This is not a claim that the latest revision was
rendered or that all compiler stderr was empty.

## Reproduction and privacy handoff

The [unified runbook](M27-reproduction.md) covers pinned setup, local provisioning,
fresh collection, capture/application analysis, saved-data rebuilding and peer
evidence. The public checkout contains examples and reviewed artifacts, not
credentials or private experiment bundles. Authorized local handoff of raw
captures, labels, frozen models and manifests is necessary for full rebuilding.

Tracked-path checks look for raw data, broker private files, local configurations,
private keys and PCAPs. They do not prove that every text file is secret-free;
maintain staged-diff review. No peer was contacted, credentials transmitted or
new hardware experiment operated by this final audit.

## Automated gate and remaining human work

[check_m27.py](../pc/check_m27.py) reports Python/dependency checks, fresh saved-data
M23 reproduction, report source/PDF review, M26 bundle bindings, tracked private
artifact paths and handoff documentation. Its [summary](../results/m27_summary.json)
separates technical checks from peer completion. Missing/template peer records
fail closed. The pending [example](../experiments/peer_reproduction.example.json)
contains no name, successful assertion or credentials.

The final gate can pass only after another member actually collects one run
and reproduces its analysis, preserves the manifest/logs and supplies their
independent statement. If the project elects to change that requirement, it
must be an explicit, documented scope decision; none is assumed here.
The current audit also retains the latest PDF review/publication gap after the
declined action. Neither item is marked complete by this technical review.

## Validation record

Four focused tests passed for absent peer evidence, pending templates,
assistant-as-peer rejection and changed peer artifact hashes. The full host
suite ran 454 tests with 13 skips and no failures (exit code zero). Python
compilation, report source/numeric checks, Markdown references and whitespace
checks passed. The fresh M23 rebuild returned exit code zero with `ok: true`,
`milestone_complete: true` and no errors. Experiment dependency pins remain
unchanged; PDF tooling was isolated under ignored `data/`.

The final M27 audit deliberately returns exit code 1: seven technical checks
pass, while latest PDF review and independent peer reproduction remain pending.
That gate result is separate from the passing test suite. Completion stays
at 26/27 milestones; no Gate 5 pass is recorded.
