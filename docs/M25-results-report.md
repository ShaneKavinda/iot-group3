# M25 results report and evidence index

Status: **M25 complete**, 2026-12-30. The existing
[LaTeX report](../report/final_report.tex) now contains final controlled results,
costs, limitations and recorded team contributions. Its
[results addendum](../report/results_addendum.tex) is included in the Results
section. M26, M27 and Gate 5 remain open.

## Delivered report content

The report replaces final-result placeholders with the actual M21--M23 values:
32 accepted recordings; four training, two validation and two held-out sessions
per mode; 1-second sampling, three-sample filtering, 5-second publication/windows,
15-second warmup, 600-second analysis and 320-byte padding. Thresholds are
ON above 22.5 degrees Celsius and OFF below 22.0 degrees Celsius, with QoS 0.

Final primary F1 values are B0 1.0000, D1 1.0000, D2 0.3295 and D3 0.4000;
balanced accuracies are 1.0000, 1.0000, 0.5000 and 0.5000. The report retains
each validation-selected primary, full confusion counts, precision/recall/FPR,
feature-group results, both held-out session scores and reference controls.
It does not reselect models by held-out performance. D3's primary always
predicts positive; its F1 does not establish discrimination.

All-session mean paired IPv4 overhead is D1 +30.99%, D2 -18.83% and D3 +5.07%.
Costs include actual-onset median/p95 latency, sampled heap and explicit message/
event delivery denominators. The held-out tradeoff figure uses test-block costs
only, which are kept distinct from eight-session cost aggregates. Ratios of
total bytes are labeled separately from mean paired percentages.

The separate real-sensor demo retains the observed 2/2/4/15 primary positive
windows and two transitions per run. It is not pooled into controlled test
metrics. Its D1-D3 strict replay failures, 100 ns anchor differences and lack
of calibrated onset labels remain explicit. Receipt annotations are not used
as onset-accuracy labels.

The discussion covers residual schedule predictability, ineffective D1 padding,
negative D2 overhead, D3's degenerate primary, fixed-slot/queue delay, healthy-run
selection, very low sampled B0/D1 heap and missing counters. Calibration bounds
are distinguished from confidence intervals. Memory-cause explanations and
shorter-slot improvements remain hypotheses or future work. No universal
privacy, deployment failure probability, radio-airtime or battery-saving claim
is made.

## Evidence and figures

| Report content | Evidence |
|---|---|
| Actual protocol, splits and collection | [Frozen protocol](../experiments/phase4_protocol.json), [M20 audit](../results/m20_summary.json) |
| Primaries, references, confusion counts, feature groups and session scores | [M21 audit](../results/m21_summary.json), [comparison JSON](../results/m23/comparison.json) |
| Bytes, latency, clock bounds, heap and delivery | [M22 audit](../results/m22_summary.json), [accounting rules](M22-costs.md) |
| Consolidated tables/figures and independent reproduction | [M23 audit](../results/m23_summary.json), [results guide](M23-results.md) |
| Architecture and trust boundary | [M24](M24-architecture.md), [report architecture figure](../report/figures/architecture.png) |
| Real-sensor observations and verification limits | [Completed demo report](live-demo-results-20261230.md), [summary](../results/live_demo_completed_20261230/summary.json) |

All six existing M23 figure families are embedded directly in the report from
`results/m23/`, along with the completed live-demo prediction timeline. Historical
baseline and defense-verification figures remain explicitly historical. The
previous missing architecture image is replaced with a reproducible conceptual
diagram; an unavailable console screenshot placeholder is replaced with the
actual delivery-count figure and an accurate caption, not a fabricated screenshot.

## Contribution attribution

The user supplied the Git identity mappings for Kopperumdevi and Rajiv.
Attribution uses reachable commit history and milestone ownership records;
commit authorship is not an estimate of effort or a claim of sole authorship.
No private author email addresses are reproduced.

| Contributor | Recorded contribution | Example commits |
|---|---|---|
| Shane | Hardware/wiring and physical collection, integration/acceptance, final collection/results/architecture and supplied live recordings | `93e2c47`, `8e74c93`, `b8bfdaf`, `decbd45`, `bd0868d`, `fdb7d2c`; milestone physical evidence |
| Pandula / Pandu | M04 client, M08 reconnect/reconciliation, M14 controls/figures, existing report assembly | `af7d1f4`, `801d9b9`, `2a76d93`, `7dab6b0`, `be50ec9` |
| Kopperumdevi / Git author Kopupugal | M06 sensor/LED, M07 telemetry, initial partial M15 padding/tests | `97bb6c9`, `05a5908`, `3b9e9e5` |
| Rajiv | M05 TLS security checklist and wrong-SAN listener preparation | `b12d8b1` |
| Rubina / Git author rubinasultana1315 | M16 private-config deployment-test exclusion and milestone progress documentation | `c7ac24e`, `0aa7643` |

Codex/Claude assistance is disclosed separately as tooling assistance, not as
human team membership. Repository history cannot establish unrecorded work or
independent human peer review. The M27 peer-reproduction task remains open.

## Validation and build scope

From the repository root, implemented checks are:

```powershell
.venv\Scripts\python.exe pc/plot_report_architecture.py
.venv\Scripts\python.exe pc/check_m25_report.py
```

The architecture generator was run and its PNG visually inspected. Static report
checks pass: all 16 figure references resolve, 20 table/figure cross-references
resolve, environments/braces balance, and no TBD markers remain. Four primary
metric rows, four feature-group rows and six cost rows are checked directly
against the saved comparison JSON. Python syntax checks and whitespace checks
also pass. These are source/evidence checks, not a TeX renderer.

At M25 sign-off no `pdflatex`, `latexmk` or `tectonic` compiler was installed,
so that sign-off claimed source checks only. The subsequent
[M27 review](M27-deliverables.md#report-build-and-review-status) compiled the
report locally and reviewed an earlier 21-page build; latest PDF review/copy
remains unverified after the final permission request was declined. Open
`report/final_report.tex` in the team's LaTeX environment with `report/` as the
working directory; retain the adjacent addendum and relative `../results/`
figure paths. PDF build/layout review remains a final-deliverable check, not
an invented validation result. This update changes no firmware, frozen model,
measurement, private test-access ledger or original audit flags.
