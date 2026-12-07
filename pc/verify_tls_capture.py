"""M05 offline TLS evidence checks; never decrypt or export attacker features.

TShark 5.0 reference: https://www.wireshark.org/docs/man-pages/tshark.html
Uses -Y/-T fields and -z follow,tcp,raw (per-direction TCP reassembly).
"""
import argparse
import ipaddress
import json
from pathlib import Path
import re
import shutil
import struct
import subprocess
import tempfile


class CaptureError(Exception):
    """Capture evidence is invalid or insufficient; acceptance must stop."""


def run_tshark(executable, capture, *arguments):
    """Keep tool failures distinct from a successful zero-match result."""
    try:
        result = subprocess.run([str(executable), "-n", "-r", str(capture), *arguments],
                                capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise CaptureError("TShark could not complete the analysis") from error
    if result.returncode:
        # Filters can include a private username; do not echo command/stderr.
        raise CaptureError(f"TShark analysis failed (exit {result.returncode})")
    return result.stdout


def read_markers(config_path, payload_log):
    config = json.loads(Path(config_path).read_text(encoding="utf-8-sig"))["mqtt"]
    output = Path(payload_log).read_text(encoding="utf-8-sig")
    fields = dict(line[4:].split("=", 1) for line in output.splitlines()
                  if line.startswith("M04 ") and "=" in line)
    if fields.get("result") != "PASS":
        raise CaptureError("Payload log must contain a successful Pico publish")
    parts = fields.get("payload", "").split()
    if len(parts) != 3 or parts[0] != "M04" or not re.fullmatch(r"[0-9a-f]{8}", parts[2]):
        raise CaptureError("Payload log has no valid M04 client ID/nonce")
    return {"topic": fields.get("topic", ""), "MQTT protocol name": "MQTT",
            "payload prefix": "M04 ", "payload nonce": parts[2],
            "client ID": parts[1], "MQTT username": config.get("username", "")}


def stream_bytes(output):
    """Join raw TCP chunks separately by direction, never across directions."""
    streams = [bytearray(), bytearray()]
    for line in output.splitlines():
        if re.fullmatch(r"\t?[0-9A-Fa-f]+", line):
            raw = line.lstrip("\t")
            if len(raw) % 2:
                raise CaptureError("Malformed TShark raw TCP output")
            streams[line.startswith("\t")].extend(bytes.fromhex(raw))
    if not any(streams):
        raise CaptureError("No TCP payload was available for stream search")
    return streams


def search_capture(executable, capture, markers):
    if not markers or any(not isinstance(value, str) or not value.strip()
                          for value in markers.values()):
        raise CaptureError("All plaintext search inputs must be nonempty strings")
    stream_ids = run_tshark(executable, capture, "-Y", "tcp", "-T", "fields",
                            "-e", "tcp.stream").split()
    if not stream_ids or any(not value.isdigit() for value in stream_ids):
        raise CaptureError("Capture has no valid TCP streams")
    streams = []
    for stream_id in sorted(set(stream_ids), key=int):
        streams.extend(stream_bytes(run_tshark(
            executable, capture, "-q", "-z", f"follow,tcp,raw,{stream_id}")))
    counts = {}
    for label, marker in markers.items():
        encoded = marker.encode("utf-8")
        hex_bytes = ":".join(f"{byte:02x}" for byte in encoded)
        frames = run_tshark(executable, capture, "-Y", f"frame contains {hex_bytes}",
                             "-T", "fields", "-e", "frame.number")
        counts[label] = {"frames": len(frames.splitlines()),
                         "stream_occurrences": sum(s.count(encoded) for s in streams)}
    return counts


def write_control(path, markers):
    """Offline pcap fixture with known markers and a marker split across TCP."""
    # Documentation-only address ranges; these packets are never transmitted.
    source = ipaddress.IPv4Address("192.0.2.1").packed
    target = ipaddress.IPv4Address("192.0.2.2").packed

    def packet(reverse, sequence, acknowledgement, flags, payload=b""):
        src, dst = (target, source) if reverse else (source, target)
        ports = (8883, 40000) if reverse else (40000, 8883)
        tcp = struct.pack("!HHIIBBHHH", *ports, sequence, acknowledgement,
                          0x50, flags, 8192, 0, 0) + payload
        ip = struct.pack("!BBHHHBBH4s4s", 0x45, 0, 20 + len(tcp), 0,
                         0, 64, 6, 0, src, dst)
        # Checksums deliberately zero in this synthetic, offline parsing control.
        return ip + tcp

    first = b"|".join(value.encode() for value in markers.values()) + b"|m05-control-"
    second = b"split-marker|"
    packets = [packet(False, 100, 0, 2), packet(True, 200, 101, 0x12),
               packet(False, 101, 201, 0x10), packet(False, 101, 201, 0x18, first),
               packet(False, 101 + len(first), 201, 0x18, second)]
    with Path(path).open("wb") as handle:
        # Classic pcap, little endian, LINKTYPE_RAW (101).
        handle.write(struct.pack("<IHHIIII", 0xA1B2C3D4, 2, 4, 0, 0, 65535, 101))
        for index, data in enumerate(packets):
            handle.write(struct.pack("<IIII", 1, index * 1000, len(data), len(data)))
            handle.write(data)


def check_control(executable, markers):
    if not markers or any(not isinstance(value, str) or not value.strip()
                          for value in markers.values()):
        raise CaptureError("All plaintext search inputs must be nonempty strings")
    split_label = "synthetic split marker"
    control_markers = {**markers, split_label: "m05-control-split-marker"}
    with tempfile.TemporaryDirectory(prefix="m05-control-") as directory:
        capture = Path(directory) / "control.pcap"
        write_control(capture, markers)
        counts = search_capture(executable, capture, control_markers)
    if any(value["stream_occurrences"] < 1 for value in counts.values()):
        raise CaptureError("Synthetic positive control failed to find a marker")
    if counts[split_label]["frames"] != 0:
        raise CaptureError("Synthetic control did not exercise a split TCP marker")
    return counts


def verify_capture(executable, capture, pico_ip, broker_ip, markers):
    pico_ip = str(ipaddress.IPv4Address(pico_ip))
    broker_ip = str(ipaddress.IPv4Address(broker_ip))
    control = check_control(executable, markers)
    rows = run_tshark(executable, capture, "-T", "fields", "-e", "ip.src",
                      "-e", "ip.dst", "-e", "tcp.srcport", "-e", "tcp.dstport",
                      "-e", "tcp.stream").splitlines()
    if not rows:
        raise CaptureError("Capture is empty")
    streams = set()
    for row in rows:
        values = row.split("\t")
        if len(values) != 5:
            raise CaptureError("Capture contains a frame outside the expected IPv4 TCP flow")
        src, dst, sport, dport, stream_id = values
        forward = src == pico_ip and dst == broker_ip and dport == "8883"
        reverse = src == broker_ip and dst == pico_ip and sport == "8883"
        if not (forward or reverse) or not stream_id.isdigit():
            raise CaptureError("Capture includes traffic outside the Pico/broker flow")
        streams.add(stream_id)
    if len(streams) != 1:
        raise CaptureError("Expected exactly one TCP conversation")

    def count(display_filter):
        output = run_tshark(executable, capture, "-Y", display_filter,
                            "-T", "fields", "-e", "frame.number")
        return len(output.splitlines())

    counts = {"client_hello": count("tls.handshake.type == 1"),
              "server_hello": count("tls.handshake.type == 2"),
              # TShark reports TLS 1.3 encrypted outer records as opaque_type.
              "application_data": count("tls.record.content_type == 23 or tls.record.opaque_type == 23"),
              "mqtt": count("mqtt"),
              "truncated_frames": count("frame.cap_len < frame.len"),
              "missing_segments": count("tcp.analysis.lost_segment")}
    if (not all(counts[key] for key in ("client_hello", "server_hello", "application_data"))
            or any(counts[key] for key in ("mqtt", "truncated_frames", "missing_segments"))):
        raise CaptureError("TLS/capture integrity checks failed: " + json.dumps(counts))
    versions = run_tshark(executable, capture, "-Y", "tls.handshake.type == 2",
                          "-T", "fields", "-e", "tls.handshake.version",
                          "-e", "tls.handshake.extensions.supported_version")
    negotiated = "TLS 1.3" if "0x0304" in versions else "TLS 1.2" if "0x0303" in versions else None
    if negotiated != "TLS 1.3":
        raise CaptureError("M05 requires a negotiated TLS 1.3 ServerHello")
    searches = search_capture(executable, capture, markers)
    if any(any(value.values()) for value in searches.values()):
        raise CaptureError("Plaintext marker found; inspect private evidence")
    certificate_control = search_capture(executable, capture, {"CA name": "iot-group3-ca"})
    return {"pass": True, "pico_ip": pico_ip, "broker_ip": broker_ip,
            "tls_version": negotiated, "frames": len(rows), "counts": counts,
            "plaintext_search": searches, "synthetic_positive_control": control,
            "certificate_control": certificate_control}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture", type=Path, required=True)
    parser.add_argument("--pico-ip", required=True)
    parser.add_argument("--broker-ip", required=True)
    parser.add_argument("--config", type=Path, default=Path("pc/config.local.json"))
    parser.add_argument("--payload-log", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--tshark", default=shutil.which("tshark") or
                        r"C:\Program Files\Wireshark\tshark.exe")
    args = parser.parse_args(argv)
    try:
        markers = read_markers(args.config, args.payload_log)
        report = verify_capture(args.tshark, args.capture, args.pico_ip,
                                args.broker_ip, markers)
    except (CaptureError, OSError, ValueError, KeyError) as error:
        # Never leave a stale PASS report when a later analysis fails.
        report = {"pass": False, "error": str(error) if isinstance(error, CaptureError)
                  else "Invalid or unreadable capture inputs"}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report))
    return 0 if report["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
