"""Publish diagrams from saved alarm-delivery evaluation artifacts."""
import argparse
import json
from pathlib import Path
import shutil

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt


def render(evaluation, output):
    evaluation, output = Path(evaluation), Path(output)
    report = json.loads((evaluation / 'metrics.json').read_text())
    output.mkdir(parents=True, exist_ok=False)
    for session in report['per_session']:
        shutil.copyfile(evaluation / (session + '-timeline.png'), output / (session + '-timeline.png'))
    names = [('rule', 'Frozen packet-length rule'), ('logistic', 'Frozen logistic regression'),
             ('majority', 'Majority-class reference')]
    fig, axes = plt.subplots(1, 3, figsize=(12, 4.8), constrained_layout=True)
    maximum = max(max(row) for name, _ in names for row in report['metrics'][name]['confusion_matrix'])
    for ax, (name, title) in zip(axes, names):
        result = report['metrics'][name]
        matrix = result['confusion_matrix']
        ax.imshow(matrix, cmap='Blues', vmin=0, vmax=max(1, maximum))
        for row in range(2):
            for column in range(2):
                ax.text(column, row, str(matrix[row][column]), ha='center', va='center',
                        fontsize=18, color='white' if matrix[row][column] > maximum / 2 else '#17202a')
        ax.set_xticks([0, 1], ['No alarm', 'Alarm'])
        ax.set_yticks([0, 1], ['No alarm', 'Alarm'])
        ax.set_xlabel('Predicted window label')
        ax.set_ylabel('Recorded delivery-window label')
        ax.set_title(title + '\nF1 = {:.3f}'.format(result['f1']))
    fig.suptitle('Physical alarm-delivery proof of concept: {} windows, {} physical session(s)'.format(
        report['windows'], report['physical_sessions']))
    fig.savefig(output / 'confusion-matrices.png', dpi=180, bbox_inches='tight')
    plt.close(fig)
    return output


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--evaluation', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args(argv)
    print(render(args.evaluation, args.output))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
