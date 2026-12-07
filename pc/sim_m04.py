"""M04 simulation: run pico/mqtt_tls.py on the MicroPython Unix port.

Builds a throwaway lab (CA, broker certificates, password file and a loopback
Mosquitto broker), then runs the unchanged Pico module against it for one
positive and several negative cases. This is SIMULATION evidence only: it does
not exercise Pico W Wi-Fi, RTC/NTP, RP2040 memory or the Pico firmware's TLS
build, so it cannot complete M04 on its own.

Requires: micropython, openssl, mosquitto, mosquitto_passwd, mosquitto_sub.
"""

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
LIB_DIR = ROOT / "data" / "sim" / "mplib"  # Ignored cache for micropython-lib packages.
TOPIC = "iot/group3/setup-test"
USER = "sim-pico"
TOOL_DIRS = ("/opt/homebrew/sbin", "/opt/homebrew/bin", "/usr/local/sbin",
             "/usr/sbin", r"C:\Program Files\Mosquitto")
TOOLS = ("micropython", "openssl", "mosquitto", "mosquitto_passwd", "mosquitto_sub")


def find_tools():
    """Return {name: path} for required executables, or raise SystemExit."""
    found, missing = {}, []
    for name in TOOLS:
        path = shutil.which(name)
        if path is None:
            for folder in TOOL_DIRS:
                for candidate in (Path(folder) / name, Path(folder) / (name + ".exe")):
                    if candidate.is_file():
                        path = str(candidate)
                        break
                if path:
                    break
        if path:
            found[name] = path
        else:
            missing.append(name)
    if missing:
        raise SystemExit("Missing tools: " + ", ".join(missing))
    return found


def ensure_umqtt(tools):
    """Install umqtt.simple (source form) into LIB_DIR once; return its version."""
    source = LIB_DIR / "umqtt" / "simple.py"
    if not source.is_file():
        LIB_DIR.mkdir(parents=True, exist_ok=True)
        subprocess.run([tools["micropython"], "-m", "mip", "install", "--no-mpy",
                        "--target", str(LIB_DIR), "umqtt.simple"],
                       check=True, capture_output=True, text=True, timeout=120)
    for line in source.read_text().splitlines():
        if line.startswith("__version__"):
            return line.split("=", 1)[1].strip().strip("'\"")
    return "unknown"


def make_pki(tools, directory):
    """Create CA, unrelated CA, and valid/wrong-SAN/expired broker certificates."""
    def openssl(*args):
        subprocess.run([tools["openssl"], *args], cwd=directory, check=True,
                       capture_output=True, timeout=30)

    for ca in ("ca", "wrong-ca"):
        openssl("req", "-x509", "-newkey", "rsa:2048", "-noenc", "-days", "2",
                "-keyout", ca + ".key", "-out", ca + ".crt", "-subj", "/CN=sim-" + ca,
                "-addext", "basicConstraints=critical,CA:TRUE")
        openssl("x509", "-in", ca + ".crt", "-outform", "DER", "-out", ca + ".der")
    openssl("req", "-new", "-newkey", "rsa:2048", "-noenc", "-keyout", "broker.key",
            "-out", "broker.csr", "-subj", "/CN=localhost")
    certificates = {  # name: (SAN, validity arguments)
        "valid": ("DNS:localhost,IP:127.0.0.1", ["-days", "2"]),
        "wrong-san": ("DNS:absent-san.invalid", ["-days", "2"]),
        "expired": ("DNS:localhost,IP:127.0.0.1",
                    ["-not_before", "20200101000000Z", "-not_after", "20200102000000Z"]),
    }
    for name, (san, validity) in certificates.items():
        ext = directory / (name + ".ext")
        ext.write_text("subjectAltName={}\nextendedKeyUsage=serverAuth\n".format(san))
        openssl("x509", "-req", "-in", "broker.csr", "-CA", "ca.crt", "-CAkey", "ca.key",
                "-CAcreateserial", "-out", name + ".crt", "-extfile", ext.name, *validity)
    return list(certificates)


def free_port():
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        return reservation.getsockname()[1]


def start_broker(tools, directory, password, certificates):
    """Start Mosquitto with one TLS listener per broker certificate; return (process, ports)."""
    subprocess.run([tools["mosquitto_passwd"], "-b", "-c", "passwd", USER, password],
                   cwd=directory, check=True, capture_output=True, timeout=10)
    ports = {name: free_port() for name in certificates}
    lines = ["allow_anonymous false", "password_file passwd", "persistence false",
             "log_dest stdout", "per_listener_settings false"]
    for name, port in ports.items():
        lines += ["listener {} 127.0.0.1".format(port), "certfile {}.crt".format(name),
                  "keyfile broker.key", "tls_version tlsv1.2"]
    (directory / "mosquitto.conf").write_text("\n".join(lines) + "\n")
    log = (directory / "broker.log").open("w")
    process = subprocess.Popen([tools["mosquitto"], "-c", "mosquitto.conf"], cwd=directory,
                               stdout=log, stderr=log)
    deadline = time.monotonic() + 5
    for port in ports.values():
        while True:
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                    break
            except OSError:
                if process.poll() is not None or time.monotonic() >= deadline:
                    process.kill()
                    raise SystemExit("Simulation broker failed to start; see broker.log")
                time.sleep(0.05)
    return process, ports


def write_config(case_dir, settings):
    """Write a simulation-only config.py for the Pico module."""
    case_dir.mkdir(parents=True, exist_ok=True)
    lines = ['"""Generated by pc/sim_m04.py for one simulation case; not a lab config."""']
    lines += ["{} = {!r}".format(key, value) for key, value in settings.items()]
    (case_dir / "config.py").write_text("\n".join(lines) + "\n")


def parse_report(stdout):
    """Collect 'M04 key=value' lines printed by pico/mqtt_tls.py."""
    report = {}
    for line in stdout.splitlines():
        if line.startswith("M04 ") and "=" in line:
            key, value = line[4:].split("=", 1)
            report[key] = value
    return report


def run_case(tools, directory, name, settings, expect):
    """Run pico/mqtt_tls.py for one case and compare with the expected outcome.

    expect is "PASS" or a failure category such as "tls" or "authentication".
    A PASS additionally requires a separate subscriber to receive the exact payload.
    """
    case_dir = directory / ("case-" + name)
    write_config(case_dir, settings)
    subscriber = None
    if expect == "PASS":
        subscriber = subprocess.Popen(
            [tools["mosquitto_sub"], "-h", "127.0.0.1", "-p", str(settings["MQTT_PORT"]),
             "--cafile", str(directory / "ca.crt"), "-u", USER, "-P", settings["MQTT_PASSWORD"],
             "-t", TOPIC, "-C", "1", "-W", "15"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        time.sleep(1.0)  # Let the subscription register before publishing.
    # Run as a module from case_dir: running pico/mqtt_tls.py as a script would put
    # pico/ first on sys.path and import a developer's local pico/config.py instead.
    env = dict(os.environ, MICROPYPATH=os.pathsep.join(
        [".frozen", str(case_dir), str(ROOT / "pico"), str(LIB_DIR)]))
    result = subprocess.run([tools["micropython"], "-m", "mqtt_tls"],
                            cwd=case_dir, env=env, capture_output=True, text=True, timeout=30)
    report = parse_report(result.stdout)
    received = None
    if subscriber is not None:
        try:
            received = subscriber.communicate(timeout=20)[0].strip()
        except subprocess.TimeoutExpired:
            subscriber.kill()
    outcome = report.get("result") if report.get("result") == "PASS" else report.get("category")
    matched = outcome == expect and (expect != "PASS" or received == report.get("payload"))
    if expect == "PASS" and result.returncode != 0:
        matched = False
    leaked = settings["MQTT_PASSWORD"] in result.stdout + result.stderr
    return {
        "case": name, "expected": expect, "observed": outcome, "matched": matched and not leaked,
        "exit_code": result.returncode, "subscriber_received": received,
        "password_in_output": leaked, "report": report,
        "stderr": result.stderr.strip()[-500:],
    }


def main(argv=None):
    """Run all cases, print a summary, optionally save evidence; exit 0 if all match."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--evidence", type=Path,
                        help="save a JSON summary (must be under data/, which Git ignores)")
    args = parser.parse_args(argv)
    if args.evidence and not args.evidence.resolve().is_relative_to((ROOT / "data").resolve()):
        parser.error("--evidence must be under data/")
    tools = find_tools()
    umqtt_version = ensure_umqtt(tools)
    password = secrets.token_urlsafe(16)
    with tempfile.TemporaryDirectory(prefix="m04-sim-") as temp:
        directory = Path(temp)
        certificates = make_pki(tools, directory)
        broker, ports = start_broker(tools, directory, password, certificates)
        try:
            base = dict(
                MQTT_HOST="127.0.0.1", MQTT_PORT=ports["valid"], MQTT_CLIENT_ID="sim-pico-m04",
                MQTT_USERNAME=USER, MQTT_PASSWORD=password, MQTT_QOS=0, MQTT_SETUP_TOPIC=TOPIC,
                TLS_CA_FILE=str(directory / "ca.der"), TLS_SERVER_HOSTNAME="127.0.0.1",
                TLS_VERIFY_REQUIRED=True,
            )
            cases = [  # (name, overrides, expected outcome)
                ("valid", {}, "PASS"),
                ("wrong_ca", {"TLS_CA_FILE": str(directory / "wrong-ca.der")}, "tls"),
                ("hostname_not_in_san", {"MQTT_PORT": ports["wrong-san"]}, "tls"),
                ("expired_certificate", {"MQTT_PORT": ports["expired"]}, "tls"),
                ("wrong_password", {"MQTT_PASSWORD": password + "-wrong"}, "authentication"),
                ("verification_disabled", {"TLS_VERIFY_REQUIRED": False}, "config"),
            ]
            results = []
            for name, overrides, expect in cases:
                settings = dict(base, **overrides)
                if name == "wrong_password":
                    # The leak check must look for the real password, too.
                    settings["MQTT_PASSWORD"] = overrides["MQTT_PASSWORD"]
                results.append(run_case(tools, directory, name, settings, expect))
        finally:
            broker.terminate()
            broker.wait(timeout=5)
    for row in results:
        print("{:<24} expected={:<15} observed={:<15} {}".format(
            row["case"], row["expected"], str(row["observed"]),
            "OK" if row["matched"] else "MISMATCH"))
    valid = results[0]["report"]
    summary = {
        "kind": "M04 simulation (MicroPython Unix port; not Pico hardware evidence)",
        "utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "micropython": valid.get("firmware"), "mbedtls": valid.get("mbedtls"),
        "umqtt_simple": umqtt_version, "all_matched": all(r["matched"] for r in results),
        "cases": results,
    }
    print("Heap (Unix port, bytes): before={} connected={} after_publish={}".format(
        valid.get("heap_before_tls_bytes"), valid.get("heap_connected_bytes"),
        valid.get("heap_after_publish_bytes")))
    print("ALL CASES MATCHED" if summary["all_matched"] else "SOME CASES DID NOT MATCH")
    if args.evidence:
        args.evidence.parent.mkdir(parents=True, exist_ok=True)
        args.evidence.write_text(json.dumps(summary, indent=2) + "\n")
        print("Evidence:", args.evidence)
    return 0 if summary["all_matched"] else 1


if __name__ == "__main__":
    sys.exit(main())
