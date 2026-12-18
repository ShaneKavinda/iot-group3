"""M08: reconcile what the Pico tried to send with what the PC received.

Inputs:
  --device    Pico serial output saved to a text file (M07/M08 log lines).
  --receipts  JSON-lines receipt log written by pc/subscribe_telemetry.py.

For each session it reports which sequence numbers were received, which the
Pico itself reported as failed, which were sent but never arrived (QoS 0 can
lose a message silently when the connection breaks), and which arrived
without a matching device line. Device connection events explain the gaps.
"""
import argparse
import json
from pathlib import Path
import re
import sys

PAIR = re.compile(r"(\w+)=(\S+)")


def parse_device_log(lines):
    """Return {session: {"attempted": set, "failed": set}} and connection events."""
    sessions, events = {}, []
    for line in lines:
        fields = dict(PAIR.findall(line))
        session = fields.get("session_id")
        if line.startswith("M07 publish_attempt") and session and "seq" in fields:
            sessions.setdefault(session, {"attempted": set(), "failed": set()})
            sessions[session]["attempted"].add(int(fields["seq"]))
        elif line.startswith("M07 publish_result=failed") and session and "seq" in fields:
            sessions.setdefault(session, {"attempted": set(), "failed": set()})
            sessions[session]["failed"].add(int(fields["seq"]))
        elif line.startswith(("M08 connection=", "M08 reconnect=", "M08 publisher=")):
            events.append(line.strip())
    return sessions, events


def parse_receipts(lines):
    """Return ({session: [seq, ...]}, invalid_count, subscriber_events)."""
    received, invalid, events = {}, 0, []
    for line in lines:
        if not line.strip():
            continue
        record = json.loads(line)
        if "event" in record:
            events.append("{} {}".format(record["received_at_utc"], record["event"]))
        elif record.get("valid"):
            received.setdefault(record["session_id"], []).append(record["seq"])
        else:
            invalid += 1
    return received, invalid, events


def reconcile(device_sessions, received):
    """Compare per session; every set is a sorted list of seq numbers."""
    report = {}
    for session in sorted(set(device_sessions) | set(received)):
        attempted = device_sessions.get(session, {}).get("attempted", set())
        failed = device_sessions.get(session, {}).get("failed", set())
        got = received.get(session, [])
        got_set = set(got)
        report[session] = {
            "attempted": len(attempted),
            "received": sorted(got_set & attempted),
            "failed_on_device": sorted(failed - got_set),
            "lost_after_send": sorted(attempted - failed - got_set),
            "unexpected": sorted(got_set - attempted),
            "duplicates": sorted({seq for seq in got if got.count(seq) > 1}),
        }
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--device", type=Path, required=True)
    parser.add_argument("--receipts", type=Path, required=True)
    args = parser.parse_args(argv)
    device_sessions, device_events = parse_device_log(
        args.device.read_text(encoding="utf-8", errors="replace").splitlines())
    received, invalid, subscriber_events = parse_receipts(
        args.receipts.read_text(encoding="utf-8").splitlines())
    report = reconcile(device_sessions, received)
    for session, row in report.items():
        print("session={} attempted={} received={} failed_on_device={} "
              "lost_after_send={} unexpected={} duplicates={}".format(
                  session, row["attempted"], len(row["received"]),
                  row["failed_on_device"], row["lost_after_send"],
                  row["unexpected"], row["duplicates"]))
    print("invalid_receipts={}".format(invalid))
    for line in device_events:
        print("device_event: " + line)
    for line in subscriber_events:
        print("subscriber_event: " + line)
    complete = all(not row["lost_after_send"] and not row["unexpected"]
                   for row in report.values())
    print("RESULT all_messages_accounted_for={}".format(complete))
    return 0


if __name__ == "__main__":
    sys.exit(main())
