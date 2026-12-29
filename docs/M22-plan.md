# M22 plan: measure bandwidth, latency, memory and reliability

Status: **M22 complete**, 2026-12-29. All 32 accepted sessions passed the
[independent cost audit](../results/m22_summary.json). Commands, observations
and limits are in [M22-costs.md](M22-costs.md). No new hardware runs or changes
to M19–M21 evidence were required.

1. **Declare accounting rules in `experiments/m22_protocol.json`.** Primary
   bandwidth is Pico-to-broker IPv4 total length over the frozen half-open
   interval `[first Pico SYN + 15 s, +615 s)`. Count all selected outbound
   packets, including TCP ACKs and retransmissions. Also retain whole-capture
   totals, explicitly including connection setup/closure. Neither is Wi-Fi
   airtime, Ethernet bytes or measured energy.

2. **Implement `pc/m22_metrics.py` and `pc/run_m22.py`.** Verify M20's acceptance,
   state, dataset and accepted manifest hashes; freshly re-extract each capture
   using existing checks without modifying original evidence. Reproduce the
   accepted feature hashes, then calculate per-session bytes and matched B0
   overhead within each of the eight schedule blocks. Preserve negative
   overhead. Keep both mean paired percentages and ratio-of-total-bytes
   percentages, with explicit denominators.

3. **Measure actual-onset latency.** Reuse M10's affine USB device/PC mapping
   and recorded host clock uncertainty. Join actual threshold transition IDs
   to subscriber receipt timestamps, not planned schedule times. For onsets in
   the primary interval, save each latency, its uncertainty interval, median
   and linear p95 in milliseconds. Keep receipt attribution even when arrival
   falls after the interval. Preserve small negative estimates within clock
   uncertainty; reject timestamps inconsistent beyond the recorded bound.

4. **Account for whole-session reliability and sampled heap.** Reconcile unique
   publication IDs, call-returned/failed sends and delivered messages. Count
   real sensor samples, valid samples, reading-bearing delivered messages,
   alarms, missing/duplicate events, queue drops, stale telemetry and missed
   slots. Report reconnects and detected workload restarts; distinguish missing
   reset-cause/merge instrumentation from observed event-ID accounting. Distinct
   delivered sample counts remain null because receipts have no sample IDs.
   Sampled free heap is not transient peak allocation. M18 stress runs remain
   separate; accepted healthy runs do not estimate general failure rates.

5. **Seal and independently reproduce the analysis.** Compare every receipt's
   timestamp/identity with the M20-sealed subscriber log and payload length with
   the device publication log. M20 omitted receipt-file hashes; seal their
   current bytes in M22 without rewriting historical manifests. Save per-session
   results, latency observations, input/source/version hashes and paired records
   in `data/m22_analysis_v1/`. Add `pc/check_m22.py` to independently rebuild,
   verify artifact bindings and compare results. Publish aggregate evidence in
   `results/m22_summary.json` and commands/limitations in `docs/M22-costs.md`.

**Validation:** synthetic tests cover packet direction/layer/boundaries,
retransmission inclusion, calibrated latency and p95, clock uncertainty,
duplicate/missing receipt IDs, evidence tampering, sampled heap, counter scopes,
paired baseline isolation and negative overhead. Run relevant/full host tests,
then analyze all 32 real recordings and independently reproduce the result.

**Exit:** all 32 accepted sessions have traceable cost records, eight paired
blocks per mode, and a passing independent audit. Only then close M22.
Privacy-gain comparisons, combined tradeoff figures and Gate 4 remain M23.
