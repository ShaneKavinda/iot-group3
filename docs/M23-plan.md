# M23 plan: reproducible privacy and cost comparisons

Status: **M23 complete**, 2026-12-30; **Gate 4 passed**. See
[results and reproduction](M23-results.md) and the
[independent audit](../results/m23_summary.json).

The initial assessment found consolidated comparisons pending and no M23
analyzer, checker, tests, protocol or result artifacts. Saved M21/M22 evidence
was available. Implementation subsequently followed this plan, freshly audited
both upstream analyses and independently reproduced every comparison and figure.

## Scope and evidence

Use the frozen M20 dataset, `data/m21_analysis_v1/` and
`data/m22_analysis_v2/`. Preserve their manifests, models, predictions, seals
and test-access ledger. No model selection, refitting, firmware changes or new
hardware collection is required. Existing pinned analysis dependencies suffice.

Requirements come from [M23 in the tracker](implementation_milestones.md#m23---produce-reproducible-comparison-results)
and [Phase 4 / Gate 4](iot_inference_defense_implementation_plan.md).
Reuse the contracts documented in [M21-evaluation.md](M21-evaluation.md),
[M22-costs.md](M22-costs.md), `pc/check_m21.py`, `pc/check_m22.py`,
`experiments/m21_protocol.json` and `experiments/m22_protocol.json`.

## Implementation sequence

1. **Declare comparison rules in `experiments/m23_protocol.json`.** Record
   input hashes, B0/D1/D2/D3 ordering, metric definitions, output schemas,
   scopes, units, missing-value handling and deterministic plot settings.
   Identify this as a post-evaluation synthesis, not a prospective experiment.
   Define privacy gain as B0 minus defense held-out F1 and balanced accuracy,
   expressed as percentage-point reductions. Retain signed results; increased
   attacker performance is negative gain. Keep the validation-selected primary
   detector for each mode and report every existing feature group and reference.
   Do not choose a better-looking detector after observing test results.

2. **Implement input validation and comparisons in `pc/m23_comparison.py`.**
   Verify seals and common M20 dataset/protocol provenance, and require fresh
   passing M21/M22 audits rather than trusting saved success flags. Reuse their
   read-only analysis checks without changing upstream source bindings.
   Join private per-session records by accepted dataset identity, mode, block,
   split and schedule hash; reject duplicates, missing modes, mismatches and
   incomplete matched blocks. Use private keyed records for joins, never the
   anonymous public per-session arrays. Validate identities against manifests.

3. **Keep comparison populations explicit.** Inference covers two held-out
   sessions per mode; the main cost summary covers eight accepted sessions per
   mode. Produce both the all-session cost summary and a held-out-only cost
   view for directly aligned privacy/cost plots. Recompute held-out overhead
   against B0 within each matching test block. Label every table/figure with
   its population and measurement interval. Retain M22's 600-second IPv4 byte
   accounting, full-session reliability/heap scope and calibrated latency rules.
   Report mean paired overhead separately from ratio-of-total-bytes overhead.

4. **Build `pc/run_m23.py` and plotting helpers.** Create a new private output
   directory, refusing overwrites, containing the protocol, normalized session
   comparisons, aggregate report and sealed analysis manifest. Record Git
   revision and dirty state, source/input/output hashes, Python and dependency
   versions, and exact invocation. Generate public JSON/CSV tables and PNG/SVG
   figures under `results/m23/`, excluding private paths, identifiers, labels,
   raw timestamps and per-event records. Generate:
   - Inference metrics for selected primaries, feature groups and controls,
     with both held-out session values and pooled confusion counts.
   - IPv4 bytes and paired overhead, preserving negative values.
   - Latency empirical distributions and median/p95 in milliseconds, with
     clock uncertainty explicitly distinguished from statistical confidence.
   - Sampled free-heap minima in bytes and reliability counts/denominators,
     displaying unavailable counters as unmeasured rather than zero.
   - Held-out privacy gain versus overhead and latency tradeoff figures.

5. **Implement `pc/check_m23.py`.** Independently rebuild numeric comparisons
   from verified upstream artifacts in a temporary private directory, check
   all provenance bindings, recompute public tables and regenerate figures.
   Verify plotted numeric data, labels, units and required output coverage;
   require byte-identical figure hashes only where deterministic metadata and
   the recorded rendering environment permit it. Emit `results/m23_summary.json`
   with errors, coverage, provenance and explicit completion/Gate 4 status.
   Fail closed on missing measurements required for a claimed comparison;
   preserve legitimate upstream nulls and their explanations.

6. **Test and run the saved-data workflow.** Add `tests/test_m23.py` using
   synthetic artifacts for joins, scope isolation, primary-detector retention,
   signed gain, paired overhead, latency distributions, nulls and denominators.
   Cover provenance tampering, missing/duplicate sessions, changed upstream
   data, overwrite refusal, public-output privacy and headless figure creation.
   Test the checker against deliberately altered outputs. Run syntax checks,
   focused tests and the full host suite, then generate the actual comparison
   and independently rebuild it from saved manifests. Retain failed attempts.

7. **Document findings and close only on evidence.** Add `docs/M23-results.md`
   with implemented CLI commands, tables, figure links, analysis revision,
   reproduction instructions and limitations. Update README and the tracker
   with audit links only after all exit criteria pass. M25 remains responsible
   for incorporating these artifacts into the final report.

## Interpretation and exit criteria

Explain D1's unchanged observed inference despite extra bytes, D2's negative
overhead with delayed alerts, and D3's always-positive primary: F1 alone does
not establish discrimination. Include majority, random and schedule-position
controls. Only two held-out sessions per mode are available: show both and
avoid window/event bootstrap confidence intervals or population claims.
PC captures are an observer proxy; workload onsets are simulated. Sampled heap
does not establish allocation peaks, accepted healthy runs do not establish
deployment failure rates, and energy is unmeasured. Preserve clock bounds.

M23 and Gate 4 pass only when all five required metric families and tradeoff
figures exist, every number traces to verified evidence, an independent rebuild
passes, public artifacts disclose no private evidence, and limitations and
missing measurements are visible. These criteria passed for the saved v4 run;
the linked audit, rather than this plan alone, supplies completion evidence.
