# Demonstration recovery checklist

Use the [recorded-evidence presentation](../results/m26/index.html) whenever
the live bench cannot meet its checks. These steps do not authorize bypassing
TLS checks, inventing observations or editing old runs into acceptance.

## Before starting

Use provisioned local credentials, the actual Pico port and capture interface,
and the network carrying Pico/broker traffic. Close other serial tools. Have
the offline presentation available first. Confirm the selected thresholds can
be crossed by warming and passive cooling in the current room. Use the same
320-byte target for the frozen D1/D3 models.

## Serial port busy or board absent

1. If a run is active, use **Stop and restore** and wait for cleanup.
2. Close Thonny, mpremote or any other serial monitor, then Refresh the port
   list. Only reconnect USB after the existing runner has stopped or has
   explicitly reported cleanup failure.
3. If the board cannot be reached, keep the failed run and use the recorded
   presentation. A new successful connection requires a fresh run directory.

## Wrong capture IP, interface or empty capture

Compare the Pico IP printed in Device with **Capture setup / Pico IPv4 address**.
The earlier empty startup attempt used a different address and was correctly
rejected. Select the local interface carrying that flow and ensure the broker
address/port matches the subscriber configuration. Stop/restore the failed
attempt and start a fresh run after correction. Do not edit an old capture's
endpoint metadata or interpret zero matching packets as privacy success.

## Broker, certificate, authentication or clock failure

Inspect Setup, Broker and Subscriber diagnostics. Check the provisioned broker
service, CA file, matching certificate SAN, configured credentials and UTC time
using the existing [M05 procedure](M05-pi.md). A timeout or unreachable endpoint
does not validate a TLS rejection test. Restore normal network/time conditions
before retrying. Do not disable hostname/CA verification, add a plaintext
listener, lower the TLS requirement or expose credentials on the presentation.
If the problem persists, use recorded evidence rather than changing security
settings during the demonstration.

## Sensor never crosses or clears the threshold

Check valid temperature samples and the processed reading rather than a single
raw sample. The moving average and hysteresis affect transitions. Release the
sensor and allow cooling; if room temperature prevents clearing, stop/restore
and choose reachable thresholds for a new run. Do not tick a physical LED
observation that did not occur. Historical LED observations cannot be attached
to a new session. The accepted physical recording supplies the fallback.

## Capture finishes sampling but verification is still running

Wait for the receipt-drain period and cleanup to finish. Pressing Stop after
the sample span but before finalization leaves the run stopped/incomplete.
Retain it; do not set `recording_complete` or replay flags manually. Choose the
recorded route if presentation time is limited. Setup, receipt drain and
verification add time beyond the selected sample duration.

## Live predictions become invalid or final strict replay fails

A reconnect, late packet, queue overflow or failed capture invalidates live
preview evidence. Do not treat subsequent silence as a reliable negative
prediction. Finish cleanup and retain the error/partial files. The recent
D1-D3 100 ns SYN-anchor failures remain strict failures even though separate
diagnostic feature/prediction checks match. Show that limitation explicitly;
do not add an unexplained timestamp tolerance during the demo. Continue using
accepted M09 physical evidence and M23 recorded comparisons.

## Failed publish, missed slot, queue overflow or low heap

Explain the logged behavior rather than hiding it. B0/D1 do not replay failed
immediate alarms; D2/D3 have an eight-event drop-oldest FIFO and can miss slots.
Returned QoS 0 calls are not receipt acknowledgements. Preserve losses, failed
messages and heap minima in the run. Do not change padding targets or refit
the frozen models to make a run look better. Use recorded measurements if the
device cannot sustain the selected settings.

## Cleanup or configuration restoration fails

Stop further experiments. Keep the dated run directory and its private
configuration backup; never publish that backup. Follow the restoration logic
in [run_m09.py](../pc/run_m09.py) with the correct session-specific backup and
port, then verify the board's saved configuration before another run. Do not
copy a guessed configuration, overwrite another session or clear the model
test-access ledger. Use recorded evidence until recovery is confirmed.

No step here claims that a recovery was physically executed for M26 preparation.
After any correction, retain the failed attempt and collect a new run.
