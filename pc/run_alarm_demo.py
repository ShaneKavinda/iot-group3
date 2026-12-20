"""Choose fixed alarm thresholds for one Pico run without changing config.py."""
import argparse
import math
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', default='COM8')
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--on-c', type=float, help='Alarm activation temperature, degrees C')
    mode.add_argument('--ambient-offset-c', type=float,
                      help='Activation above five untouched ambient readings, degrees C')
    parser.add_argument('--off-c', type=float, help='Alarm clearing temperature, degrees C')
    parser.add_argument('--hysteresis-c', type=float,
                        help='ON minus OFF in ambient mode, degrees C (default 0.5)')
    parser.add_argument('--samples', type=int, default=180,
                        help='Run length in samples (default 180; 3 min at 1000 ms sampling)')
    parser.add_argument('--local-only', action='store_true',
                        help='Sensor/LED demonstration without MQTT; RAM-only override')
    args = parser.parse_args(argv)
    if args.samples <= 0:
        parser.error('--samples must be positive')
    values = (args.on_c, args.off_c, args.ambient_offset_c, args.hysteresis_c)
    if any(value is not None and not math.isfinite(value) for value in values):
        parser.error('Temperatures and offsets must be finite numbers')
    if args.on_c is not None:
        if args.off_c is None or args.off_c >= args.on_c:
            parser.error('Manual mode requires --off-c less than --on-c')
        if args.hysteresis_c is not None:
            parser.error('--hysteresis-c is only used with --ambient-offset-c')
    else:
        if args.off_c is not None:
            parser.error('--off-c is only used with --on-c')
        if args.hysteresis_c is None:
            args.hysteresis_c = 0.5
        if not 0 < args.hysteresis_c < args.ambient_offset_c:
            parser.error('Require --ambient-offset-c > --hysteresis-c > 0')
    return args


def device_code(args):
    source = (ROOT / 'pico/alarm_demo.py').read_text(encoding='utf-8')
    hysteresis = args.hysteresis_c if args.hysteresis_c is not None else 0.5
    return source + (
        '\nrun(on_c={!r}, off_c={!r}, ambient_offset_c={!r}, hysteresis_c={!r}, '
        'max_samples={!r}, local_only={!r})\n'.format(
            args.on_c, args.off_c, args.ambient_offset_c, hysteresis,
            args.samples, args.local_only))


def main(argv=None):
    args = parse_args(argv)
    command = [sys.executable, '-m', 'mpremote', 'connect', args.port, 'exec']
    result_code = 1
    try:
        print('Temporary alarm run; saved thresholds stay unchanged.', flush=True)
        if args.ambient_offset_c is not None:
            print('Keep the sensor untouched during the five-sample calibration.', flush=True)
        result_code = subprocess.run(command + [device_code(args)], check=False).returncode
    except KeyboardInterrupt:
        result_code = 130
    except OSError as error:
        print('Alarm demo failed: {}'.format(error), file=sys.stderr)
    finally:
        try:
            # mpremote's raw soft reset reloads config.py, even after Ctrl+C.
            cleanup = subprocess.run(command + [
                "import config,machine; machine.Pin(config.LED_PIN,machine.Pin.OUT).value(0); "
                "print('ALARM_DEMO defaults_reloaded=true on_c={} off_c={}'.format("
                "config.ALARM_THRESHOLD_C,config.ALARM_CLEAR_C))"],
                capture_output=True, text=True, timeout=15, check=False)
            if cleanup.returncode:
                raise RuntimeError('Board did not acknowledge cleanup')
            print(cleanup.stdout.strip())
        except (OSError, RuntimeError, subprocess.TimeoutExpired) as error:
            print('Could not confirm cleanup: {}. Reconnect the board before continuing.'.format(error),
                  file=sys.stderr)
            result_code = 1
    return result_code


if __name__ == '__main__':
    raise SystemExit(main())
