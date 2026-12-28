# Experiment GUI

Launch `run_experiments.cmd` on Windows, or run this from the repository root:

```powershell
.\.venv\Scripts\python.exe pc/experiment_gui.py
```

The desktop application uses Python's bundled Tkinter and the existing project
dependencies. It runs B0, D1 or D2 with a real Pico W/BMP280, 1000 ms sampling,
5000 ms publication, and MQTT QoS 0. Select the serial port, Mosquitto executable,
broker configuration, PC configuration, duration in seconds, and alarm activation
and clearing thresholds in degrees C. The default 632 s capture allows more than
600 s between the first and last periodic receipt. Short setup trials down to
10 s are allowed, but do not pass the M09 duration requirement.

Select **Defense** independently of **Workload**. B0 is the default; D1 pads each
MQTT application payload to **D1 payload target (bytes)**, default 320 bytes,
while retaining the periodic and immediate-alarm schedule. D2 sends one message every
5 s and holds alarms for the next slot ([M16](M16-pi.md)); it ignores the target. The selected mode
and target are recorded in the session and deployment manifest and temporarily
override the saved board settings. See [M15](M15-pi.md) for paired-run validation.

## First use

Use the provisioned board, firmware, CA, Wi-Fi/MQTT credentials, broker
certificates/password file, and firewall configuration from M05/M08. The GUI
uses the local `broker/mosquitto.local.conf` and `pc/config.local.json` files by
default. The board must already contain its own `config.py` and public CA file;
follow the [repository setup](../README.md#local-configuration-and-secrets) and
[M09 bench settings](M09-pi.md#reproduce-the-capture). The runner requires
publication/reconnect enabled, the 1 s/5 s intervals, required TLS verification,
matching broker hostname, and persistent watchdog disabled. Choose thresholds
above ambient temperature and within the configured sensor bounds.

Close other serial monitors. Leave **Start a local broker** selected to let the
GUI own the broker process. If Mosquitto is already running, uncheck this option;
the TLS client still checks it before starting the Pico, while that broker's
server log remains managed externally.

## Run and stop

1. Select **Start experiment**. A new run folder is created automatically.
2. The GUI starts Mosquitto and checks an authenticated, verified TLS MQTT
   publish/subscribe exchange on the setup topic.
3. If source upload is selected, the nine application sources are copied from
   `pico/` to the board. The board's credentials and CA remain provisioned. The
   runner verifies deployed hashes, backs up the board configuration, and stages
   the chosen alarm thresholds, defense mode and padding target for this run.
4. The PC subscriber starts before the Pico's fresh hardware boot. Observe live
   device, subscriber, broker, and setup logs in their tabs. Warm the sensor until
   the LED turns ON, then release it to cool until OFF.
5. After the requested sample span, the runner interrupts the board, lets the
   subscriber drain for 15 s, restores the exact backed-up configuration with a
   hash check, commands the LED OFF, and stops its subscriber and managed broker.
6. Enter the observer's name, confirm the LED states actually observed, and select
   **Save observation and audit**. The report is saved as `summary.json`.

**Stop and restore** requests an early stop and retains the partial logs. Closing
the window during a run requests the same cleanup and waits before exiting.
An in-progress setup operation can take up to its subprocess timeout to return;
configuration restoration then runs without cancellation. If restoration fails,
the GUI reports failure; retain `config.before.private.py` for recovery using the
M09 procedure. A stopped or failed capture does not establish M09 acceptance.

The GUI's capture status and the M09 audit are separate: successful capture still
needs the independent observer record and every audit criterion. The GUI never
checks milestone boxes automatically. Starting another run resets the LED
confirmation boxes and creates a separate folder.

For repeatable M10 runs, select **scheduled**, set seed/episodes and analysis
duration, or browse to a stored schedule for replay. This adds warm-up/tail time
and saves private event and clock-alignment evidence. The GUI uses the M10 audit
for scheduled runs and disables the physical LED observation form; see the
[M10 procedure](M10-pi.md). A passing software audit is distinct from M10's
physical replay acceptance. Scheduled-workload acceptance is independent of the
M11 packet-capture audit.

For M16 burst/overflow/recovery acceptance, select **m16-stress**, **D2**,
**420 s**, source upload, **Start a local broker**, and packet capture. Leave the
replay path empty. This fixed profile automatically injects simulated temperature
steps and a 2 s loop stall, stops its owned broker at about 115 s and restarts it
at about 305 s, then drains the alarm queue. The v2 profile spaces offline steps
12 s apart to accommodate measured 5 s connect timeouts. Seed/Episodes are ignored. The normal
recorder still stops on publish failure; only this explicit profile tolerates
the expected outage and uses its dedicated audit/capture policy. Follow the
[M16 collection and combined-acceptance procedure](M16-pi.md#reproduce-and-finish-physical-checks).

The **Workload** dropdown starts in **real-demo** on each launch. Select
**scheduled** explicitly for replay: selecting a file alone does not change the
mode. A replay file with real-demo mode now produces a setup error before any
broker or device operation; clear the file to run a physical warming/cooling demo.

M11 capture is now available through **Capture Pico/broker packets** and the
**Capture setup** tab. Select the Wireshark interface and explicit Pico/broker
IPv4 addresses; the broker endpoint must match the PC configuration. The GUI
checks readiness before boot, keeps capture through drain/cleanup, and reports
M11 acceptance separately from the M09/M10 application audit. See the
[capture/export guide](M11-pi.md) for private files, whitelist and quality checks.

For M12, follow the [GUI collection checklist](M12-pi.md#gui-collection-checklist).
Use **scheduled**, a **600 s** analysis duration, each reserved replay schedule,
and M11 capture together. Collect and review two pilots, freeze the protocol,
then collect four training, two validation and two test sessions from the frozen
plan. Record each assignment's new run folder in the private bindings JSON.
Both M10 and M11 must pass per run; final M12 acceptance comes from the audited
dataset build, rather than a GUI status or the synthetic host tests.

## Automatic files

Run directories use UTC date/time with microseconds, for example
`data/experiments/20261224T142530_123456Z/`. **Open log folder** opens the current
directory in Windows Explorer. The on-screen log view is bounded; disk logs
retain the complete captured output.

| File | Contents |
|---|---|
| `session.json`, `experiment.jsonl` | Setup, lifecycle status, errors, start/end timestamps |
| `broker.log`, `broker-startup.log` | Managed broker file log and captured startup stdout/stderr |
| `broker.runtime.private.conf` | Per-run broker configuration with a direct file log in this folder |
| `broker-check.log`, `broker-check.json` | PC TLS/MQTT readiness check and result |
| `deployment.log` | Source upload output, when enabled |
| `device.log`, `device-environment.txt`, `manifest.json` | Pico output, firmware/TLS settings, source hashes and temporary thresholds |
| `subscriber.log`, `receipts.jsonl` | Decoded subscriber output, receipt timestamps and IDs |
| `config.before.private.py`, `config.run.private.py` | Original and temporary board configuration; contain credentials |
| `led-observation.json` | Explicit observer confirmation tied to the device session |
| `summary.json` | M09 audit, including missing evidence for incomplete runs |

Files appear as their corresponding stage runs; early failures retain only the
artifacts collected up to that point. All these files stay under the gitignored
`data/` directory. The GUI does not change the original broker configuration.
Relative broker certificate/password paths continue to resolve from the repository
root. Use a single broker configuration without `include_dir` or daemon mode so
the GUI can capture all broker logs and manage its process.

## Validation and API references

Host tests cover run-state handling, process failure/timeout/cancellation, logging,
and configuration cleanup. Three desktop smoke tests passed, and an isolated
loopback check passed with the installed Mosquitto 2.1.4, required TLS 1.3, the
PC client, and live broker file logging. No new physical Pico run was performed.
Desktop smoke tests are opt-in:

```powershell
$env:IOT_GUI_TESTS = '1'
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_experiment_gui.py -v
```

Run the isolated broker check with installed OpenSSL and Mosquitto tools:

```powershell
$env:MQTT_INTEGRATION_TESTS = '1'
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_pc_broker_integration.py -k gui_managed -v
```

These tests use simulated device output and do not establish physical acceptance.
The GUI follows the Python 3.14 [Tkinter event/threading model](https://docs.python.org/3.14/library/tkinter.html#threading-model):
device/process work runs in a worker thread, with queued updates read by Tk's
main loop. Broker logging follows the official
[Mosquitto configuration reference](https://mosquitto.org/man/mosquitto-conf-5.html).
