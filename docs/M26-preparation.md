# M26 recorded-evidence demonstration preparation

Status: **M26 complete**, 2026-12-30. Open the
[eight-slide presentation](../results/m26/index.html), with its
[timed script](M26-demo-script.md), [recovery checklist](M26-recovery.md) and
[preparation summary](../results/m26/summary.json).

## Accepted route and evidence

M26 permits a live or recorded demonstration and asks for a saved script/video.
The prepared route presents accepted recorded evidence with a saved narration
script. It requires no new board run, video or PDF compiler. No new presentation
session, video recording or physical observation is claimed by this preparation.

| Criterion | Delivered evidence |
|---|---|
| Real sensor, threshold processing, LED alarm and TLS subscriber receipt | Fresh application audit of the accepted M09 physical recording passes. Its own sensor/LED plot is included. The saved session-specific human statement confirms ON then OFF. There are 602 valid samples over 601.001 seconds, 120 telemetry messages, 10 alarms and 130 matching receipts/attempts. |
| Baseline inference and required padding/rate comparisons | Slides show the accepted M23 inference, byte and held-out tradeoff figures for B0/D1/D2/D3. Final scores, actual units, mode-specific delivery policies and distinct cost populations are stated. |
| Saved script/video and recovery steps | Eight-slide local HTML deck with speaker notes, a timed approximately 7.5-minute script, copied local assets and detailed recovery checklist. The script alternative is supplied; no video is asserted. |

The physical-system recording, controlled comparison and recent real-sensor
demo are three different evidence sources. The accepted physical recording's
LED observation is not attributed to the recent collection. The controlled
study uses simulated alarm-driving inputs with real sensor/network hardware.
The supplementary recent demo remains qualified: D1-D3 strict replay fails
on 100 ns SYN-anchor differences even though relative features/predictions
reproduce. No flags are changed and no onset-accuracy metric is invented.

The recorded-evidence route does not depend on accepting that supplementary
live predictor. This resolves M26 preparation using already accepted physical
and controlled evidence; it does not repair or waive the live replay issue.
M27 still needs independent peer reproduction and final deliverable review.

## Preparation checks and provenance

[prepare_m26.py](../pc/prepare_m26.py) freshly runs the M09 application audit,
requires its independent LED observation, checks M23's sealed private/public
artifact bindings against its saved independent audit and verifies the selected
supplementary public artifacts. It does not rerun M21 model scoring or M22 raw
cost analysis; their independent audits are previously recorded evidence.

The public deck, speaker script, recovery checklist, figures and summary are
under `results/m26/`. Local assets load without external network requests.
`data/m26_preparation_v1/` privately retains the fresh physical audit and input,
output and preparation-source hashes. Original run files and old audit flags
remain unchanged. Existing output directories cannot be overwritten.

Validation covers Python compilation, four focused tests, bundle/source hashes,
HTML asset references, relocated Markdown links and public-text checks for the
physical-session identifier and absolute workspace path. The generated physical
plot was visually inspected. Tests reject a failed physical audit, altered M23
public artifacts and output overwrites, and check eight offline presentation
sections with explicit limitations. Automated checks do not claim a browser
rendering test or a new human-led presentation.

The full host suite ran 450 tests with 13 skips and no failures (exit code zero),
including the four focused M26 tests. All 130 publish-call returns were also
corroborated directly against the accepted physical recording's device log.

See the [presenter script](M26-demo-script.md#rebuild-the-preparation) for the
implemented command and options. To run focused tests:

```powershell
.venv\Scripts\python.exe -m unittest discover -s tests -p test_m26.py -q
```

M26 is demonstration preparation, not peer reproduction or final publication.
M27 and Gate 5 remain open. The subsequent [M27 report review](M27-deliverables.md#report-build-and-review-status)
compiled the source, but latest PDF review/publication remains pending after a
declined action; it is separate from this prepared HTML demonstration.
