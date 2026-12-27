"""Summarize M15 D1 padding evidence without claiming a new hardware capture.

Distinguishes MQTT application payload bytes from observed TLS/IP wire lengths
using published B0 measurements and host-verified padded encodings.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]


def load_defense():
    spec = importlib.util.spec_from_file_location(
        "defense", ROOT / "pico" / "defense.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def sample(kind="telemetry"):
    message = {
        "schema_version": 1,
        "device_id": "pico-w-sensor-01",
        "session_id": "0123456789abcdef",
        "seq": 12,
        "kind": kind,
        "temp_c": 23.52,
        "pressure_pa": 100123.5,
        "alarm": kind == "alarm",
    }
    if kind == "alarm":
        message["event_id"] = "0123456789abcdef-e000001"
        message["event_state"] = "active"
    return message


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build_summary(defense, target=None):
    target = defense.validate_padding_target(
        defense.DEFAULT_PADDING_TARGET_BYTES if target is None else target)
    natural = {
        kind: len(defense.encode_payload(sample(kind), mode="B0"))
        for kind in ("telemetry", "alarm")}
    padded = {
        kind: len(defense.encode_payload(
            sample(kind), mode="D1", padding_target_bytes=target))
        for kind in ("telemetry", "alarm")}
    # Published physical B0 evidence (M07 receipts / M14 review); not regenerated.
    published_b0 = {
        "application_payload_bytes": {
            "telemetry_range": [175, 185],
            "alarm_range": [241, 247],
            "source": "docs/M07-pi.md and docs/phase2_validation.md",
        },
        "observed_ipv4_length_bytes": {
            "telemetry_typical": 343,
            "alarm_typical": 407,
            "merged_telemetry_plus_alarm": 747,
            "source": "docs/phase2_validation.md",
        },
    }
    return {
        "milestone": "M15",
        "defense_mode": "D1",
        "recorded_run_evidence": None,
        "validation_scope": "Host encoding only; D1 device heap and wire measurements pending.",
        "padding_target_bytes": target,
        "overflow_policy": (
            "Refuse the publish when the empty-pad encoding already exceeds "
            "PADDING_TARGET_BYTES; increase the shared target instead of truncating."),
        "publication_timing": "Unchanged B0 schedule: periodic telemetry plus immediate alarm publishes.",
        "host_encoded_application_bytes": {
            "b0_natural": natural,
            "d1_padded": padded,
        },
        "published_b0_wire_vs_application": published_b0,
        "interpretation": (
            "D1 equalizes MQTT application payload length. Equal application "
            "sizes do not guarantee identical IP/TCP/TLS frame lengths; M14 "
            "already measured ~160 B of non-application overhead on B0."),
        "subscriber_parsing": "Optional string field pad is accepted; B0 messages without pad remain valid.",
        "heap_note": (
            "The final payload is exactly padding_target_bytes; serialization, "
            "UTF-8 prefix, filler and concatenation also allocate temporary buffers. "
            "M08 free_heap_bytes samples do not measure transient allocation peaks. "
            "No new hardware heap claim is made by host encoding checks."),
        "sources": {
            "pico/defense.py": file_sha256(ROOT / "pico" / "defense.py"),
            "pico/telemetry.py": file_sha256(ROOT / "pico" / "telemetry.py"),
            "pico/config.example.py": file_sha256(ROOT / "pico" / "config.example.py"),
            "pc/subscribe_telemetry.py": file_sha256(ROOT / "pc" / "subscribe_telemetry.py"),
            "pc/run_m09.py": file_sha256(ROOT / "pc" / "run_m09.py"),
            "pc/m15_evidence.py": file_sha256(ROOT / "pc" / "m15_evidence.py"),
            "pc/extract_metadata.py": file_sha256(ROOT / "pc" / "extract_metadata.py"),
        },
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output", type=Path,
        default=ROOT / "results" / "m15_summary.json")
    parser.add_argument('--b0-run', type=Path, help='Recorded B0 run directory with M11 export')
    parser.add_argument('--d1-run', type=Path, help='Recorded D1 run directory with M11 export')
    parser.add_argument('--padding-target-bytes', type=int, default=None)
    args = parser.parse_args(argv)
    if (args.b0_run is None) != (args.d1_run is None):
        parser.error('Supply both --b0-run and --d1-run')
    defense = load_defense()
    try:
        summary = build_summary(defense, args.padding_target_bytes)
        if args.b0_run is not None:
            from m15_evidence import compare_runs
            from capture_tools import CaptureError
            try:
                summary['recorded_run_evidence'] = compare_runs(
                    args.b0_run, args.d1_run, summary['padding_target_bytes'])
            except CaptureError as error:
                raise ValueError(str(error)) from error
            summary['validation_scope'] = 'Host encoding and supplied recorded-run evidence audited.'
    except (OSError, ValueError, KeyError, TypeError) as error:
        print('M15 evidence failed: ' + str(error), file=sys.stderr)
        return 1
    if summary["host_encoded_application_bytes"]["d1_padded"]["telemetry"] != summary[
            "padding_target_bytes"]:
        raise SystemExit("D1 telemetry payload did not meet the padding target")
    if summary["host_encoded_application_bytes"]["d1_padded"]["alarm"] != summary[
            "padding_target_bytes"]:
        raise SystemExit("D1 alarm payload did not meet the padding target")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
