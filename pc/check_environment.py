"""Report PC dependency/tool versions without connecting to hardware or a broker."""

import argparse
import importlib
import importlib.metadata
import json
from pathlib import Path
import platform
import shutil
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
MODULES = {
    "paho-mqtt": "paho.mqtt.client",
    "pyserial": "serial",
    "mpremote": "mpremote",
    "numpy": "numpy",
    "pandas": "pandas",
    "scikit-learn": "sklearn",
    "matplotlib": "matplotlib",
}
TOOLS = {
    "git": ["git", "--version"],
    "openssl": ["openssl", "version"],
    "mosquitto": ["mosquitto", "-h"],
    "tshark": ["tshark", "--version"],
}


def tool_version(command):
    if shutil.which(command[0]) is None:
        return {"available": False, "detail": "not found on PATH"}
    try:
        result = subprocess.run(
            command, capture_output=True, text=True, errors="replace", timeout=10
        )
        lines = (result.stdout + "\n" + result.stderr).strip().splitlines()
        return {
            "available": result.returncode == 0,
            "detail": lines[0] if lines else "no version output",
            "returncode": result.returncode,
        }
    except (OSError, subprocess.TimeoutExpired) as error:
        return {"available": False, "detail": str(error)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--require-lab-tools", action="store_true",
        help="also fail if Git, OpenSSL, Mosquitto, or TShark is unavailable",
    )
    args = parser.parse_args()
    dependencies = {}
    problems = []
    if sys.version_info[:2] != (3, 14):
        problems.append("Use the documented CPython 3.14 environment.")

    for line in (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        name, expected = line.split("==", 1)
        try:
            version = importlib.metadata.version(name)
            importlib.import_module(MODULES[name])
            dependencies[name] = {"version": version, "expected": expected}
            if version != expected:
                problems.append(f"{name}: expected {expected}, found {version}")
        except (ImportError, OSError) as error:
            dependencies[name] = {"error": str(error), "expected": expected}
            problems.append(f"{name}: missing or cannot be imported")

    tools = {name: tool_version(command) for name, command in TOOLS.items()}
    if args.require_lab_tools:
        problems.extend(f"{name}: unavailable" for name, info in tools.items()
                        if not info["available"])
    print(json.dumps({
        "python": platform.python_version(),
        "platform": platform.platform(),
        "virtual_environment": sys.prefix != sys.base_prefix,
        "dependencies": dependencies,
        "tools": tools,
        "problems": problems,
        "ok": not problems,
    }, indent=2))
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
