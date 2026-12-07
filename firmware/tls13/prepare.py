"""Add upstream TLS 1.3/PSA sources omitted by MicroPython's default source list."""
from pathlib import Path
import re
import subprocess


def main():
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    if commit != "0fd6c573ea815774668bbb16b8e197c8822368b2":
        raise SystemExit("Unexpected MicroPython source revision")
    library = Path("lib/mbedtls/library")
    # Use the pinned upstream CMake list for PSA implementations, not copies.
    upstream = (library / "CMakeLists.txt").read_text()
    names = re.findall(r"^    (psa_[a-z0-9_]+\.c)$", upstream, re.MULTILINE)
    if len(names) < 10:
        raise SystemExit("Could not identify upstream PSA source list")
    names += [file.name for file in library.glob("ssl_tls13*.c")] + ["hkdf.c"]
    for name in names:
        if not (library / name).is_file():
            raise SystemExit(f"Missing upstream source: {name}")
    cmake = Path("extmod/extmod.cmake")
    text = cmake.read_text()
    marker = "    # M05: include upstream TLS 1.3 and PSA implementations.\n"
    anchor = "    if(NOT MBEDTLS_CONFIG_FILE)\n"
    if marker not in text:
        if text.count(anchor) != 1:
            raise SystemExit("Unexpected upstream CMake layout")
        addition = marker + "    target_sources(micropy_lib_mbedtls INTERFACE\n"
        addition += "".join("        ${MICROPY_LIB_MBEDTLS_DIR}/library/" + name + "\n"
                            for name in sorted(set(names)))
        addition += "    )\n\n"
        cmake.write_text(text.replace(anchor, addition + anchor, 1))


if __name__ == "__main__":
    main()
