"""Run one bounded M05 Pico/subscriber case; private logs stay under data/.

Paho callbacks follow the existing pc/check_broker.py VERSION2 implementation.
Read a private device-config copy; never put credentials on the command line.
"""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import runpy
import ssl
import subprocess
import threading

import paho.mqtt.client as mqtt

ROOT = Path(__file__).resolve().parents[1]


def make_subscriber(config, messages, ready, failures):
    topic = config.get("MQTT_SETUP_TOPIC", "iot/group3/setup-test")
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                         client_id="m05-hardware-verifier", reconnect_on_failure=False)

    def on_connect(client, userdata, flags, reason, properties):
        if reason.is_failure:
            failures.append("Broker refused subscriber authentication/connection")
            ready.set()
        elif client.subscribe(topic)[0] != mqtt.MQTT_ERR_SUCCESS:
            failures.append("Subscription request failed")
            ready.set()

    def on_subscribe(client, userdata, mid, reasons, properties):
        if not reasons or any(reason.is_failure for reason in reasons):
            failures.append("Subscription rejected")
        ready.set()

    def on_message(client, userdata, message):
        if message.topic == topic and not message.retain:
            messages.append(message.payload.decode("utf-8", errors="replace"))

    client.on_connect = on_connect
    client.on_subscribe = on_subscribe
    client.on_message = on_message
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.minimum_version = ssl.TLSVersion.TLSv1_3
    context.load_verify_locations(cafile=str(ROOT / "broker/local/ca.crt"))
    client.tls_set_context(context)
    client.username_pw_set(config["MQTT_USERNAME"], config["MQTT_PASSWORD"])
    client.connect_timeout = 10
    client.connect(config["MQTT_HOST"], config["MQTT_PORT"], keepalive=30)
    return client


def run_pico(port, case, time_source):
    setup = "import config; "
    if time_source == "rtc-preset":
        # Set UTC explicitly; mpremote rtc --set copies PC local time instead.
        now = datetime.now(timezone.utc)
        rtc = (now.year, now.month, now.day, now.weekday(), now.hour, now.minute, now.second, 0)
        setup += f"import machine; machine.RTC().datetime({rtc!r}); "
    setup += f"config.TIME_SOURCE={time_source!r}; "
    if case == "wrong-ca":
        setup += "config.TLS_CA_FILE='certs/wrong-ca.der'; "
    elif case == "wrong-hostname":
        setup += "config.MQTT_PORT=8884; "
    setup += "import mqtt_tls; mqtt_tls.main()"
    result = subprocess.run([str(ROOT / ".venv/Scripts/mpremote.exe"), "connect", port,
                             "exec", setup], capture_output=True, text=True,
                            timeout=65, cwd=ROOT)
    return result.returncode, result.stdout + result.stderr


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", choices=("positive", "wrong-ca", "wrong-hostname"), required=True)
    parser.add_argument("--port", default="COM8")
    parser.add_argument("--device-config", type=Path, required=True)
    parser.add_argument("--time-source", choices=("ntp", "rtc-preset"), default="ntp")
    parser.add_argument("--evidence", type=Path, required=True)
    args = parser.parse_args(argv)
    args.evidence.mkdir(parents=True, exist_ok=True)
    messages, failures, ready = [], [], threading.Event()
    config = runpy.run_path(str(args.device_config))
    client = None
    report = {"pass": False, "case": args.case, "time_source": args.time_source}
    try:
        client = make_subscriber(config, messages, ready, failures)
        client.loop_start()
        if not ready.wait(12) or failures:
            raise RuntimeError("Subscriber did not reach successful SUBACK")
        print("Subscriber TLS verified, SUBACK received", flush=True)
        code, output = run_pico(args.port, args.case, args.time_source)
        (args.evidence / f"pico-{args.case}.txt").write_text(output, encoding="utf-8")
        print(output, flush=True)
        # Allow delivery to the subscriber before evaluating receipt/absence.
        threading.Event().wait(3)
        fields = dict(line[4:].split("=", 1) for line in output.splitlines()
                      if line.startswith("M04 ") and "=" in line)
        if args.case == "positive":
            passed = (fields.get("result") == "PASS" and bool(fields.get("payload"))
                      and fields["payload"] in messages)
        else:
            expected = ("not correctly signed by the trusted CA" if args.case == "wrong-ca"
                        else "does not match with the expected CN")
            passed = (fields.get("result") == "FAIL" and fields.get("category") == "tls"
                      and expected in fields.get("error", "") and not messages)
        report.update({"pass": passed and code == 0, "pico": fields,
                       "subscriber_tls_verified": True, "subscriber_suback": True,
                       "messages": messages})
    except (OSError, RuntimeError, subprocess.TimeoutExpired):
        report["error"] = "Hardware/subscriber check failed; no acceptance granted"
    finally:
        if client is not None:
            client.disconnect()
            client.loop_stop()
    (args.evidence / f"{args.case}-summary.json").write_text(json.dumps(report, indent=2) + "\n")
    (args.evidence / f"subscriber-{args.case}.txt").write_text("\n".join(messages), encoding="utf-8")
    print(json.dumps(report), flush=True)
    return 0 if report["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
