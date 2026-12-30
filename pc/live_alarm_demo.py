"""Open the real-sensor demo console with frozen live attack predictions enabled."""
import argparse
from pathlib import Path
import tkinter as tk

from experiment_control import ROOT
from live_alarm_inference import FrozenAlarmModels


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--models', type=Path, default=ROOT / 'data/m21_analysis_v1')
    parser.add_argument('--duration-s', type=int, default=90,
                        help='Capture duration per demo mode in seconds (minimum 25; default 90)')
    parser.add_argument('--check-models', action='store_true', help='Verify frozen artifacts without starting hardware or a GUI')
    args = parser.parse_args(argv)
    if args.duration_s < 25:
        parser.error('--duration-s must be at least 25 seconds')
    if args.check_models:
        models = FrozenAlarmModels(args.models)
        print(dict(verified=True, binding=models.binding,
                   primaries={mode: bundle['primary'] for mode, bundle in models.bundles.items()}))
        return 0
    from experiment_gui import ExperimentApp
    root = tk.Tk()
    root.title('Live alarm inference demo')
    ExperimentApp(root, live_demo=True, model_run=args.models, duration_s=args.duration_s)
    root.mainloop()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
