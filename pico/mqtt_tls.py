# pico/mqtt_tls.py — M04: verified MQTT/TLS test publish from the Pico W.
#
# Connects with a TLS context that REQUIRES the broker certificate to chain to
# the lab CA and to match config.MQTT_HOST (umqtt.simple passes the host as
# server_hostname). Logs in, publishes one unique setup message, and reports
# free heap before and during the live TLS connection.
#
# Runs on the Pico W (sys.platform == "rp2") and on the MicroPython Unix port
# for simulation (pc/sim_m04.py). Wi-Fi and RTC synchronisation only run on
# the Pico; the Unix port uses the host clock and network.
import binascii
import errno
import gc
import os
import sys
import time
import ssl
from umqtt import simple as umqtt_simple
from umqtt.simple import MQTTClient, MQTTException
import config

ON_PICO = sys.platform == "rp2"
MIN_VALID_YEAR = 2026  # A clock earlier than this cannot be trusted for certificate dates.
DEFAULT_SETUP_TOPIC = "iot/group3/setup-test"
CONNECT_TIMEOUT_S = 10  # Bounds TCP connect, TLS handshake and CONNACK reads (seconds).


class ConfigError(Exception):
    pass


class ClockError(Exception):
    pass


def report(key, value):
    """Print one machine-readable result line: 'M04 key=value'."""
    print("M04 {}={}".format(key, value))


def heap_free():
    """Return free MicroPython heap in bytes after a collection."""
    gc.collect()
    return gc.mem_free()


def sync_time():
    """Make the RTC trustworthy (UTC) before certificate date checks.

    Pico: config.TIME_SOURCE "ntp" (default) runs ntptime.settime(), which sets
    the RTC to UTC; "rtc-preset" trusts a clock already set, e.g. with
    `mpremote rtc --set` (that copies PC *local* time). Unix port: host clock.
    """
    if ON_PICO:
        source = getattr(config, "TIME_SOURCE", "ntp")
        if source == "ntp":
            import ntptime
            try:
                ntptime.settime()
            except Exception as error:
                raise ClockError("NTP clock synchronization failed: {}".format(error))
        elif source != "rtc-preset":
            raise ConfigError("TIME_SOURCE must be 'ntp' or 'rtc-preset'")
    else:
        source = "host-clock"
    now = time.gmtime()
    report("time_source", source)
    report("utc_time", "{:04d}-{:02d}-{:02d}T{:02d}:{:02d}:{:02d}Z".format(*now[:6]))
    if now[0] < MIN_VALID_YEAR:
        raise ClockError("Clock year {} is not trustworthy for certificate dates".format(now[0]))


def make_tls_context():
    """Return a client SSLContext that requires a CA-signed broker certificate.

    The MicroPython ssl wrapper defaults new contexts to CERT_NONE, which
    accepts any certificate; CERT_REQUIRED is therefore set explicitly.
    """
    if config.TLS_VERIFY_REQUIRED is not True:
        raise ConfigError("TLS_VERIFY_REQUIRED must be True; verification cannot be disabled")
    if config.TLS_SERVER_HOSTNAME != config.MQTT_HOST:
        # umqtt.simple always verifies against the host it connects to.
        raise ConfigError("TLS_SERVER_HOSTNAME must equal MQTT_HOST")
    try:
        with open(config.TLS_CA_FILE, "rb"):
            pass
    except OSError:
        raise ConfigError("Cannot read TLS_CA_FILE {!r}; provision the lab CA on the device".format(
            config.TLS_CA_FILE))
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.verify_mode = ssl.CERT_REQUIRED
    ctx.load_verify_locations(cafile=config.TLS_CA_FILE)
    return ctx


def make_client():
    """Return an MQTTClient configured for authenticated, verified TLS."""
    if ON_PICO and config.MQTT_HOST in ("127.0.0.1", "localhost"):
        raise ConfigError("MQTT_HOST must be the broker PC's LAN address, not loopback")
    if not config.MQTT_USERNAME or not config.MQTT_PASSWORD:
        raise ConfigError("MQTT username and password are required")
    return MQTTClient(config.MQTT_CLIENT_ID, config.MQTT_HOST, port=config.MQTT_PORT,
                      user=config.MQTT_USERNAME, password=config.MQTT_PASSWORD,
                      ssl=make_tls_context())


def publish_test_message(client):
    """Publish one unique setup message and return its payload bytes."""
    if config.MQTT_QOS not in (0, 1):
        raise ConfigError("umqtt.simple publish supports QoS 0 or 1")
    topic = getattr(config, "MQTT_SETUP_TOPIC", DEFAULT_SETUP_TOPIC)
    nonce = binascii.hexlify(os.urandom(4)).decode()
    payload = "M04 {} {}".format(config.MQTT_CLIENT_ID, nonce).encode()
    client.publish(topic.encode(), payload, qos=config.MQTT_QOS)
    report("topic", topic)
    report("payload", payload.decode())
    return payload


def classify_error(error):
    """Map a connection exception to a short failure category."""
    if isinstance(error, ConfigError):
        return "config"
    if isinstance(error, MQTTException):
        # CONNACK 4 = bad username/password, 5 = not authorised (MQTT 3.1.1).
        return "authentication" if error.args and error.args[0] in (4, 5) else "mqtt"
    if isinstance(error, ValueError):
        return "tls"  # Observed: certificate verification failures raise ValueError.
    if isinstance(error, ClockError):
        return "time"
    if isinstance(error, OSError):
        code = error.args[0] if error.args else 0
        if code == errno.ETIMEDOUT:
            return "timeout"
        return "tls" if isinstance(code, int) and code < 0 else "connection"
    return "other"


def report_versions():
    """Record firmware, MQTT client and TLS library versions."""
    report("platform", sys.platform)
    report("firmware", sys.version)
    report("umqtt_simple", getattr(umqtt_simple, "__version__", "unknown"))
    try:
        import tls
        report("mbedtls", getattr(tls, "MBEDTLS_VERSION", "unknown"))
    except ImportError:
        report("mbedtls", "unknown")


def main():
    """Run the M04 exchange; return True only if the publish completed.

    Heap values are bytes of free MicroPython heap; on the Unix port they
    describe the simulator, not the Pico.
    """
    client = None
    try:
        report_versions()
        if ON_PICO:
            import wifi
            wifi.connect_to_lab_wifi()
        sync_time()
        report("host", "{}:{}".format(config.MQTT_HOST, config.MQTT_PORT))
        report("heap_before_tls_bytes", heap_free())
        client = make_client()
        client.connect(timeout=CONNECT_TIMEOUT_S)  # TCP + TLS verify + MQTT login
        report("tls_verified_and_authenticated", True)
        report("heap_connected_bytes", heap_free())
        publish_test_message(client)
        report("heap_after_publish_bytes", heap_free())
        client.disconnect()
        client = None
        report("result", "PASS")
        return True
    except Exception as error:  # Report every failure as a categorised result.
        report("result", "FAIL")
        report("category", classify_error(error))
        report("error", "{}: {}".format(type(error).__name__, str(error).strip()))
        return False
    finally:
        if client is not None and client.sock is not None:
            client.sock.close()


if __name__ == "__main__":
    sys.exit(0 if main() else 1)
