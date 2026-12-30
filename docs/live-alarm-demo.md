# Real-sensor live alarm inference demo

This console reuses the frozen M21 models for B0, D1, D2 and D3 while a new
physical sensor run is captured. It neither retrains models nor changes the
M20-M23 datasets, predictions, test-access ledger or evidence seals.

The model predicts whether an **activation or clearing onset occurred in a
five-second traffic window**. A positive prediction is not the current alarm
state, a decoded MQTT alarm or a measured confidence score. Training used
simulated workloads; accuracy on real warming/cooling events is unmeasured.

## Start the console

Use the provisioned Pico, local TLS broker/client configuration and the existing
Windows environment. Close other serial monitors before starting:

```powershell
.venv\Scripts\python.exe pc/live_alarm_demo.py --check-models
.venv\Scripts\python.exe pc/live_alarm_demo.py --duration-s 90
```

The first command only verifies the frozen model artifacts and prints the
selected primaries; it does not start hardware. The second opens the existing
experiment console with packet capture and live predictions selected. Optional
`--models PATH` selects another preserved, valid M21 analysis directory.

1. Select **real-demo**, the connected Pico port (currently COM8), and **B0**.
   Keep source upload enabled. In **Capture setup**, select the interface and
   current Pico/broker IPv4 addresses carrying the experiment traffic. Existing
   `pc/config.local.json` capture settings are loaded when available. The live
   launcher defaults to 90 seconds per mode; `--duration-s` overrides it.
2. Set reachable ON/OFF thresholds in degrees Celsius. Defaults are ON 22.5 °C
   and OFF 22.0 °C. Room temperature must allow cooling below OFF; choose
   thresholds accordingly. The existing runner restores the saved configuration
   after completion or cancellation.
3. Use the **90-second live-demo default**: six minutes of capture across four
   modes, plus provisioning, the existing 15-second receipt drain per run and
   cleanup. It yields 15 five-second inference windows per mode after warmup.
   Leave time for warming/cooling between modes. `--duration-s 60` provides a
   faster alternative with nine windows per mode; the minimum is 25 seconds.
   Use `--duration-s 632` for the original 600-second analysis coverage. The
   ordinary experiment console retains its original 632-second default.
   A short demo is not a replacement controlled evaluation or full M09
   acceptance recording; those thresholds and original results are unchanged.
4. Click **Start experiment**, select **Live predictions**, and wait for the
   first window. Timing is anchored to the observed Pico TCP SYN, followed by
   15 seconds of warmup. Each five-second window is displayed after a one-second
   buffering grace, so the first prediction is approximately 21 seconds after
   that SYN, plus processing delay. Setup time occurs before the SYN.
   Prediction windows stop at the selected capture horizon; receipt-drain and
   cleanup time do not add quiet windows to the demo's results.
5. Warm the BMP280 until the LED turns ON, then release it to cool until OFF.
   Compare **Live predictions** with the real device/subscriber logs and your
   physical LED observation. USB/MQTT logs are displayed separately and are
   never inputs to the attacker. Holding the alarm ON does not create an onset
   in every subsequent window.
6. Finish or use **Stop and restore**. Stopping early retains provisional
   evidence and does not claim successful capture verification. Record the
   independent LED observation using the existing controls when applicable.
7. Repeat with **D1**, **D2** and **D3**, using a fresh run each time and the
   same thresholds. Keep the trained 320-byte padding target for D1/D3.

The console shows the mode's validation-selected primary prediction and the
rule/count-timing/size/combined detector outputs. B0/D1 use the selected rule;
D2 uses combined logistic regression. D3's selected rule always predicts a
transition: show that limitation rather than presenting it as successful alarm
detection. D1 was ineffective against the selected attacker in the original
evaluation. D2/D3 can delay legitimate subscriber alerts by their fixed slots;
this is distinct from the inference window and buffering delay.

## Capture and verification

`pc/live_alarm_capture.py` starts a second filtered, metadata-only TShark stream
before the Pico boot, alongside the existing canonical packet capture. The
installed TShark manual (`C:/Program Files/Wireshark/tshark.html`, option `-l`)
documents flushing output after every packet; the exporter reuses the project's
approved field list and isolated, keylog-free Wireshark configuration.
See also the [official TShark manual](https://www.wireshark.org/docs/man-pages/tshark.html).
The extra PC capture/processing is demo overhead, not a replication of the
original benchmark's host load.

The live feature extractor uses the original metadata normalization, feature
statistics, ACK/retransmission inclusion, half-open windows and trained
imputation/scaling/thresholds. It passes only canonical numeric features to
the frozen models. No private schedule, label, sensor value, payload, identifier
or USB timing enters prediction. It does not generate schedule-position or
random-reference predictions for the live demo.

All live outputs are **provisional**. A reconnect, malformed/truncated packet,
late arrival into an emitted window, queue overflow or failed capture invalidates
the preview; silence or missing evidence must not be presented as reliable
negative detection. Complete silence before a new SYN produces no predictions.
After cleanup, the run's independently captured metadata must pass M11 checks,
have the same SYN anchor and reproduce every emitted feature vector and frozen
prediction. Only then is `metadata_replay_verified` true. This verification is
not a physical LED observation, an accuracy score or a new M23 result.

Each dated `data/experiments/<run>/live-demo/` directory retains raw whitelisted
metadata, provisional predictions and features, TShark diagnostics and a summary
with model bindings, capture/output hashes, errors and replay status. These
artifacts are private; no raw demo data is added to public M23 results.

## Validation status

Synthetic/runtime tests cover window boundaries, buffering grace, idle
windows, SYN gating, retransmissions, late arrivals, reconnects, the metadata-only
model boundary, capture failure/overflow, process cleanup and final replay.
A real subprocess producer exercises streaming pipes and threads without a
network interface or Pico. A short-run regression verifies the 90-second
inference horizon emits exactly 15 windows and excludes the cleanup tail.
All four detectors reproduced all 960 saved held-out
feature-window predictions without refitting or reading test labels.
The full host suite ran 442 tests with 13 skips and no failures (exit code zero).
A hidden GUI smoke check verified the enabled capture/prediction controls and
the new display pane without starting an experiment. M23's frozen source
bindings remain unchanged.

```powershell
.venv\Scripts\python.exe -m unittest discover -s tests -p test_live_alarm_demo.py -q
.venv\Scripts\python.exe -m unittest discover -s tests -q
```

Physical warming/cooling recordings are now documented in the
[completed-collection report](live-demo-results-20261230.md). All four new
captures pass quality checks and all 60 feature/prediction windows reproduce.
D1-D3 retain failed strict replay flags due to 100 ns SYN-anchor differences.
Real-onset accuracy remains unmeasured without a calibrated device/PC clock.
M26 is not closed by these partial demonstration results.
