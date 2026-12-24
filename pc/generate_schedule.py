"""Create a stored, seeded M10 schedule; the Pico replays its explicit steps."""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import random

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('m10_workload_schema', ROOT / 'pico/experiment_workload.py')
schema = importlib.util.module_from_spec(spec)
spec.loader.exec_module(schema)
validate_schedule = schema.validate_schedule


def generate(seed, duration_s=600, episodes=15, on_c=22.5, off_c=22.0):
    if (type(seed) is not int or not 0 <= seed <= 4294967295
            or type(duration_s) is not int or type(episodes) is not int
            or not 1 <= episodes <= 100 or duration_s // episodes < 24):
        raise ValueError('Use a uint32 seed, 1..100 episodes and >=24 s per episode')
    rng = random.Random(seed)
    document = {'schema_version': 1, 'seed': seed, 'analysis_ms': duration_s * 1000,
                'warmup_ms': 15000, 'total_ms': duration_s * 1000 + 20000,
                'sampling_ms': 1000, 'filter_window': 3,
                'on_c': on_c, 'off_c': off_c, 'high_c': on_c + 1, 'low_c': off_c - 1,
                'steps': [{'at_ms': 0, 'temp_c': off_c - 1, 'transition': None, 'step_id': 0}]}
    width_s = duration_s // episodes
    for episode in range(episodes):
        start = 15000 + (episode * width_s + rng.randint(2, 5)) * 1000
        clear = start + rng.randint(8, 12) * 1000
        for transition, at_ms, value in (('activated', start, on_c + 1), ('cleared', clear, off_c - 1)):
            document['steps'].append({'at_ms': at_ms, 'temp_c': value,
                                      'transition': transition, 'step_id': len(document['steps'])})
    validate_schedule(document)
    return document


def encode(document):
    validate_schedule(document)
    return json.dumps(document, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('utf-8')


def load(path):
    path = Path(path)
    if path.stat().st_size > 65536:
        raise ValueError('M10 schedule exceeds the 64 KiB limit')
    document = json.loads(path.read_text(encoding='utf-8'))
    validate_schedule(document)
    return document


def save(document, path):
    path = Path(path).resolve()
    if not path.is_relative_to((ROOT / 'data').resolve()):
        raise ValueError('Store private schedules under repository data/')
    path.parent.mkdir(parents=True, exist_ok=True)
    data = encode(document)
    with path.open('xb') as output:
        output.write(data)
    return hashlib.sha256(data).hexdigest()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--seed', type=int, required=True)
    parser.add_argument('--duration-s', type=int, default=600, help='Analysis interval, seconds')
    parser.add_argument('--episodes', type=int, default=15)
    parser.add_argument('--on-c', type=float, default=22.5)
    parser.add_argument('--off-c', type=float, default=22.0)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        document = generate(args.seed, args.duration_s, args.episodes, args.on_c, args.off_c)
        digest = save(document, args.output)
    except (ValueError, OSError) as error:
        parser.error(str(error))
    print('Saved schedule_sha256=' + digest + ' total_duration_s=' + str(document['total_ms'] // 1000))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
