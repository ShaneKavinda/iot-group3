"""M11 verified Wireshark CLI helpers and validated IPv4 flow selection."""
from dataclasses import dataclass
import ipaddress
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
HIDDEN = subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0


class CaptureError(RuntimeError):
    """Capture or analysis is incomplete; never interpret this as zero traffic."""


def tool_path(name, directory=''):
    found = (str(Path(directory) / (name + ('.exe' if os.name == 'nt' else '')))
             if directory else shutil.which(name))
    if not found and os.name == 'nt':
        found = str(Path(r'C:\Program Files\Wireshark') / (name + '.exe'))
    if not found or not Path(found).is_file():
        raise CaptureError('Locate the Wireshark installation containing ' + name)
    return str(Path(found).resolve())


def run_tool(command, env=None, timeout_s=60):
    try:
        result = subprocess.run(command, capture_output=True, text=True, encoding='utf-8',
                                errors='replace', timeout=timeout_s, env=env, creationflags=HIDDEN)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise CaptureError('Wireshark tool failed or timed out') from error
    if result.returncode:
        raise CaptureError('Wireshark tool returned exit ' + str(result.returncode))
    return result.stdout


def isolated_environment(directory):
    env = os.environ.copy()
    env.pop('SSLKEYLOGFILE', None)
    env['WIRESHARK_CONFIG_DIR'] = str(directory)
    return env


@dataclass(frozen=True)
class CaptureConfig:
    interface: str
    pico_ip: str
    broker_ip: str
    broker_port: int = 8883
    wireshark_dir: str = ''

    def validate(self, require_interface=True):
        try:
            addresses = [ipaddress.IPv4Address(value) for value in (self.pico_ip, self.broker_ip)]
        except ipaddress.AddressValueError as error:
            raise CaptureError('M11 currently supports explicit IPv4 addresses only') from error
        if addresses[0] == addresses[1] or any(ip.is_unspecified or ip.is_multicast for ip in addresses):
            raise CaptureError('Select distinct unicast Pico and broker IPv4 addresses')
        if type(self.broker_port) is not int or not 1 <= self.broker_port <= 65535:
            raise CaptureError('Broker capture port must be 1..65535')
        if require_interface and (not self.interface.strip() or self.interface.startswith('rpcap:')):
            raise CaptureError('Select a local capture interface')
        for name in ('tshark', 'editcap') + (('dumpcap',) if require_interface else ()):
            tool_path(name, self.wireshark_dir)

        # IPv4Address rejects filter-language characters; retain canonical spelling.
        if any(str(ip) != value for ip, value in zip(addresses, (self.pico_ip, self.broker_ip))):
            raise CaptureError('Use canonical IPv4 address spelling')

    def validate_client(self, path):
        try:
            mqtt = json.loads(Path(path).read_text(encoding='utf-8-sig'))['mqtt']
            host = mqtt['host']
            addresses = {entry[4][0] for entry in socket.getaddrinfo(host, mqtt['port'], socket.AF_INET)}
            if self.broker_ip not in addresses or mqtt['port'] != self.broker_port:
                raise CaptureError('Capture broker address/port differs from the PC client')
        except (OSError, KeyError, TypeError, ValueError) as error:
            raise CaptureError('Cannot validate capture endpoints against the PC client config') from error

    def capture_filter(self):
        return f'tcp and host {self.pico_ip} and host {self.broker_ip} and port {self.broker_port}'

    def display_filter(self):
        return (f'tcp && ((ip.src == {self.pico_ip} && ip.dst == {self.broker_ip} '
                f'&& tcp.dstport == {self.broker_port}) || (ip.src == {self.broker_ip} '
                f'&& ip.dst == {self.pico_ip} && tcp.srcport == {self.broker_port}))')


def list_interfaces(directory=''):
    output = run_tool([tool_path('dumpcap', directory), '-D'], timeout_s=15)
    return [line for line in output.splitlines() if line.split('.', 1)[0].isdigit()]
