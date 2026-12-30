# M26 presenter script: recorded evidence with optional live sensing

Status: demonstration preparation complete, 2026-12-30. This is a saved
presentation script, not a claim that a new presentation or video was recorded.
The recorded-evidence route covers M26 without requiring a new live run.
The source plan permits a live/recorded demonstration and the milestone asks
for a saved script/video; this package supplies the script and evidence deck.

Open [the eight-slide presentation](index.html) in a browser.
It uses local assets, makes no network requests and controls no hardware.
Use Next/Previous or the left/right arrow keys. Expand Speaker notes for
the narration. Allow about 7.5 minutes, plus questions. No PDF build is needed.

## Before presenting

- Confirm the deck, all images, [preparation summary](summary.json)
  and [recovery checklist](../../docs/M26-recovery.md) are available locally.
- Keep raw device/subscriber/configuration logs private. Share the prepared
  public bundle, not passwords, private keys or identifying raw captures.
- State that this is a presentation of recorded measurements. Do not describe
  historical LED observation or TLS handshakes as newly performed tests.
- For an optional live insert, connect the provisioned Pico, close other serial
  monitors, confirm reachable thresholds and use the [live guide](../../docs/live-alarm-demo.md).
  A fresh run is not required for the saved-evidence demonstration.

## Timed narration

| Time / slide | Presenter action and wording |
|---|---|
| 0:00-0:45 / 1 | Identify Pico W, BMP280, local LED, Wi-Fi/LAN, PC broker/subscriber and metadata capture. Explain that TLS protects payloads, while timing and lengths can still leak activity. The broker and evaluator are trusted endpoints. |
| 0:45-2:00 / 2 | Show the accepted physical recording: temperature crossing thresholds and LED command trace. Say: "This historical run has 602 valid samples over 601.001 seconds, 120 telemetry messages and 10 alarm messages. All 130 attempts arrived over verified TLS. A saved session-specific human statement confirms LED ON then OFF." The plot uses that same run, not the later demo's sensor trace. |
| 2:00-2:45 / 3 | Explain the observer boundary: 20 numeric traffic features; no plaintext, USB logs, receipt times or private test labels as predictor inputs. Controlled runs use simulated alarm-driving temperature with real hardware/networking. The classifier predicts activation OR clearing onset per window, not continuous alarm state. |
| 2:45-4:00 / 4 | Present frozen held-out results: B0/D1 primary F1 1.0000 and balanced accuracy 1.0000; D2 F1 0.3295 and balanced accuracy 0.5000; D3 F1 0.4000 and balanced accuracy 0.5000. D3's primary always predicts positive. D1 did not defeat the selected attacker. Separate schedule-position predictability and only two held-out sessions per mode limit the claim. |
| 4:00-5:00 / 5 | Compare all-session costs: mean paired IPv4 overhead D1 +30.99%, D2 -18.83%, D3 +5.07%; D2/D3 onset-latency p95 about 5.03 seconds. Explain padding, alarm replacement of telemetry in fixed slots, bounded FIFO/drop-oldest, failed slots/reconnects and the delivery-delay cost. All 240 events per mode arrived in the accepted healthy set; that is not a general reliability guarantee. |
| 5:00-5:45 / 6 | Show the held-out-only tradeoff plot. Say: "This plot uses two test blocks per mode, unlike the preceding eight-session cost table." Bytes do not measure energy, sampled heap does not measure allocation peaks, and clock bounds are not statistical confidence intervals. |
| 5:45-6:45 / 7 | Show the supplementary real-sensor demo: 15 windows per mode, two transitions per run; primary positives B0 2, D1 2, D2 4, D3 15. D3 over-triggers most clearly; D2 also produces surplus positives. All captures pass and all relative features/predictions reproduce, but D1-D3 strict replay retains 100 ns anchor differences. No onset F1 or latency is claimed without calibrated clocks. |
| 6:45-7:30 / 8 | Explain recovery: stop/restore on a live failure, retain rejected evidence and fall back to these recorded results. Conclude that defenses have measurable privacy/delay/cost tradeoffs for this workload; there is no universal privacy or battery-saving claim. M27 peer reproduction remains outstanding. |

## Optional live insert (approximately 2-3 minutes plus setup)

From the repository root:

```powershell
.venv\Scripts\python.exe pc/live_alarm_demo.py --check-models
.venv\Scripts\python.exe pc/live_alarm_demo.py --duration-s 90
```

Choose B0 and the actual capture endpoints. Use ON 22.5 / OFF 22.0 degrees
Celsius only if ambient conditions allow both crossings. Wait for the first
window (about 21 seconds after the observed Pico SYN, plus processing/setup),
warm the sensor until LED ON, then release it until OFF. Show Device,
Subscriber and Live predictions separately. Preserve incomplete runs if cooling
does not finish; do not claim a missing LED observation. Allow automatic cleanup
and receipt drain to finish rather than pressing Stop as soon as sampling ends.

The saved controlled comparison already covers D1 padding and D2 fixed-rate
sending, plus D3 combined mode. Re-running all four modes is optional. Do not
retune the frozen model or erase its ledger to improve the demonstration.

## Evidence and scope

[Preparation evidence](summary.json) records the fresh M09
application audit and bindings to M23's already independently audited public
artifacts. It does not claim another M21/M22/M23 rebuild. The physical run's
LED observation is historical and belongs to that session only. The recent
four-mode collection supplies supplementary inference patterns, not a replacement
for that physical-observer evidence or the accepted controlled evaluation.

The strict replay failures are outside the chosen recorded-evidence route's
acceptance: they remain visible and unchanged. M26 preparation uses the accepted
M09 physical evidence and accepted M23 comparison. This does not mark the
supplementary live predictor fully verified or waive its errors. See
[architecture](../../docs/M24-architecture.md), [controlled results](../../docs/M23-results.md) and
[real-sensor results](../../docs/live-demo-results-20261230.md).

## Rebuild the preparation

```powershell
.venv\Scripts\python.exe pc/prepare_m26.py
```

Run once from the repository root; existing outputs are refused. For another
preparation, use new `--output results/NEW_NAME` and
`--private-output data/NEW_NAME` directories. Defaults bind the documented
accepted physical recording and saved M23 analysis. The generated bundle
contains the script, recovery checklist, local images and speaker notes.
No video is created and no new hardware run or presenter session is attested.
