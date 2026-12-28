"""Copy to ignored config.py; later firmware imports that local module.

These are placeholders and initial experiment defaults, not verified hardware
settings. Never copy real credentials back into this tracked example.
"""

WIFI_SSID = "REPLACE_WITH_LAB_SSID"
WIFI_PASSWORD = "REPLACE_WITH_WIFI_PASSWORD"
WIFI_POWER_SAVE = False  # False selects WLAN.PM_NONE for repeatable bench timing.

MQTT_HOST = "broker.example.invalid"  # Must match the broker certificate SAN.
MQTT_PORT = 8883
MQTT_CLIENT_ID = "pico-w-sensor-01"
MQTT_USERNAME = "REPLACE_WITH_MQTT_USERNAME"
MQTT_PASSWORD = "REPLACE_WITH_MQTT_PASSWORD"
MQTT_TOPIC = "iot/group3/sensor"
MQTT_QOS = 0
TLS_CA_FILE = "certs/ca.der"  # Path on the Pico; confirm encoding in M04.
TLS_SERVER_HOSTNAME = MQTT_HOST
TLS_VERIFY_REQUIRED = True  # Client must enforce this and reject invalid peers.
MQTT_SETUP_TOPIC = "iot/group3/setup-test"  # M04 test publish; separate from telemetry.
TIME_SOURCE = "ntp"  # "ntp" (ntptime, UTC) or "rtc-preset" (e.g. mpremote rtc --set).

# Confirm sensor model, address, and GPIO wiring in M02 before setting these.
SENSOR_MODEL = None
I2C_ID = None  # Hardware bus number (0 for the recorded GPIO0/GPIO1 wiring).
I2C_ADDRESS = None  # Sensor address observed by scan (e.g. 0x76).
I2C_SDA_PIN = None
I2C_SCL_PIN = None

SAMPLING_MS = 1000  # Sampling interval in milliseconds.
FILTER_WINDOW = 3  # Samples; choose 1 (off) or 3-5 (moving average).
EXPERIMENT_SCHEDULE_FILE = None  # M10 runner temporarily enables a stored schedule.
EXPERIMENT_SCHEDULE_SHA256 = None  # Exact uploaded schedule bytes; never MQTT fields.
TEMP_MIN_C = -40.0  # Inclusive sensor-validity bounds in degrees Celsius.
TEMP_MAX_C = 85.0
PRESSURE_MIN_PA = 30000.0  # Inclusive sensor-validity bounds in pascals.
PRESSURE_MAX_PA = 110000.0
# Require TEMP_MIN_C < ALARM_CLEAR_C < ALARM_THRESHOLD_C < TEMP_MAX_C.
ALARM_THRESHOLD_C = 30.0  # Alarm activates above this temperature in degrees Celsius.
ALARM_CLEAR_C = 28.0  # Alarm clears below this temperature in degrees Celsius.
LED_PIN = "LED"  # Pico W on-board LED board pin name.
CHECK_BROKER_AT_BOOT = False  # Optional plain-TCP diagnostic; not TLS verification.
PUBLISH_ENABLED = True  # Enable M07 B0 telemetry after M05 TLS provisioning.
PUBLISH_MS = 5000  # Publish interval; the slot length in D2/D3.
RECONNECT_ENABLED = True  # M08: reconnect after a failed publish (one try per publish slot).
WATCHDOG_MS = None  # M08: e.g. 8000 to reset a hung board; RP2040 max is about 8388 ms.
# B0 natural sizes and extra alarm messages; D1 pads MQTT application payloads;
# D2 sends one message every PUBLISH_MS (a multiple of SAMPLING_MS), alarms included.
# D3 combines D2 slots/queue policy with D1 padding, using the same target below.
DEFENSE_MODE = "B0"
# M15: fits measured B0 alarms (241-247 B) plus pad-field overhead and headroom.
# Overflow refuses the publish; raise this shared target instead of truncating.
PADDING_TARGET_BYTES = 320
