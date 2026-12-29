# M21 plan: evaluate a knowledgeable attacker per defense

Status: **M21 complete**, 2026-12-29. The staged evaluation and independent
[audit](../results/m21_summary.json) passed for all four modes. See
[M21-evaluation.md](M21-evaluation.md) for commands, evidence and limits.
M20 is complete. Use the accepted private dataset
`data/phase4_dataset_v1/` and the unchanged
[phase-4 protocol](../experiments/phase4_protocol.json). M21 evaluates event
inference from observable traffic metadata; it does not recover encrypted
payloads. No new recordings, defense modes or window sizes are required.

1. **Bind the analysis to accepted M20 evidence.** Add a phase-4 dataset adapter
   in `pc/phase4_attacker_data.py`. Verify the dataset manifest against
   [M20 acceptance](../results/m20_summary.json), feature/label hashes and frozen
   schema. Preserve four training, two validation and two test sessions per mode,
   paired blocks and split isolation. Read only the feature whitelist as model
   inputs; session IDs, window IDs, schedules and provenance remain join or
   evaluation metadata. Exclude ambiguous windows using the existing labels.

2. **Freeze a small analysis protocol before selection.** Write
   `experiments/m21_protocol.json` with dataset/schema hashes, explicit feature
   groups, candidate order, seeds, metric conventions and selection rules.
   Reuse M13's threshold detector, logistic regression, bounded C/cutoff grid,
   training-only imputation/scaling and validation ranking. Train separate
   models for B0, D1, D2 and D3; use the same search budget for each mode.
   Compare count/timing, size and combined groups using the existing M13
   definitions. Label the first group **count/timing**: it includes packet and
   burst counts, so it is not strictly timing-only. Retain the existing rule
   detector as a combined reference and choose each mode's primary model using
   validation data only. Do not select defenses or tune models using test scores.

3. **Implement staged evaluation in `pc/run_m21.py`.** Adapt the M13
   select → freeze → predict → score workflow without weakening its B0-only
   loader or changing historical results. Reuse compatible helpers from
   `attacker_models.py` and `attacker_metrics.py`; keep phase-specific dataset
   checks separate. Freeze all four modes' model choices, preprocessing,
   thresholds, source hashes and installed versions before any test scoring.
   Generate test predictions without reading test labels; allow labels only in
   the final scorer. Persist an access record so later selection attempts on
   this dataset cannot silently retune after test-label access. Existing M20
   label-integrity checks are provenance checks, not model selection inputs.

4. **Report matched models and reference baselines.** For every mode, score the
   rule detector and all three logistic feature groups, plus training-derived
   majority, fixed-seed random and M14 schedule-position references. Reuse
   `review_baseline.py`'s training-derived schedule-position method, with no
   private realized schedule supplied to the reference. Keep this reference
   separate from the metadata attackers. Save pooled and per-session confusion
   matrices, precision, recall, F1, false-positive rate, balanced accuracy,
   prevalence and ambiguity exclusions under one set of metric conventions.
   Report both held-out sessions per mode; two sessions do not support strong
   uncertainty claims. Do not bootstrap individual correlated windows. Keep
   paired block identities for later comparisons and distinguish random-draw
   variability from uncertainty across independent recordings. Retain weak or
   ineffective defense results without retuning to obtain an expected outcome.

5. **Save reproducible evidence and audit it.** Keep models, selection records,
   predictions and detailed reports in a new private `data/m21_analysis_v1/`
   directory. Add `pc/check_m21.py` to verify dataset bindings, split isolation,
   feature groups, frozen choices, prediction hashes and independently
   recomputed metrics. Write `results/m21_summary.json` and a concise
   `docs/M21-evaluation.md` with actual commands, result locations and limits.
   Do not expose private labels or credentials in tracked summaries.

**Validation:** add `tests/test_m21.py` covering all four modes, cross-mode and
cross-split leakage, forbidden columns, ambiguous-window exclusion,
training-only preprocessing, deterministic selection/references, stage order,
test-label access guards, tampered artifacts and known confusion-count results.
Use synthetic fixtures first, then run the accepted dataset through the staged
workflow and independent audit. Do not regenerate or reseal M20 evidence.

**Exit:** all four modes have separately trained, frozen attackers and held-out
reports for the three feature groups and declared references; provenance and
metric reproduction pass `check_m21.py`. Only then close M21. Bandwidth,
latency, heap and reliability accounting remains M22; consolidated tradeoff
plots and privacy-gain interpretation remain M23.
