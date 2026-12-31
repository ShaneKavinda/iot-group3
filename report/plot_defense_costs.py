"""Render the report's cost overview from the saved M23 aggregate results."""

import csv
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt


def load_costs(root):
    """Read the four all-session mode summaries."""
    with (root / "results" / "m23" / "costs.csv").open(newline="") as source:
        rows = [row for row in csv.DictReader(source) if row["scope"] == "all"]
    assert [row["mode"] for row in rows] == ["B0", "D1", "D2", "D3"]
    assert all(int(row["sessions"]) == 8 for row in rows)
    return rows


def plot_costs(rows, output):
    """Save traffic overhead and onset latency with explicit units."""
    labels = ["B0\nBaseline", "D1\nPadding", "D2\nFixed rate", "D3\nCombined"]
    colors = ["#64748b", "#2563eb", "#d97706", "#0f766e"]
    overhead = [float(row["mean_paired_overhead_percent"]) for row in rows]
    median = [float(row["latency_median_ms"]) / 1000 for row in rows]
    p95 = [float(row["latency_p95_ms"]) / 1000 for row in rows]
    fig, axes = plt.subplots(1, 2, figsize=(10, 4.3))
    axes[0].bar(range(4), overhead, color=colors, width=0.6)
    axes[0].axhline(0, color="#334155", linewidth=0.8)
    axes[0].set(title="Traffic cost relative to B0", ylabel="Mean paired IPv4 overhead (%)",
                ylim=(-27, 41))
    for index, value in enumerate(overhead):
        axes[0].text(index, value + (1.5 if value >= 0 else -1.5),
                     f"{value:+.2f}%", ha="center",
                     va="bottom" if value >= 0 else "top", fontsize=10)
    x = list(range(4))
    axes[1].bar([i - 0.18 for i in x], median, width=0.36,
                color=colors, label="Median")
    axes[1].bar([i + 0.18 for i in x], p95, width=0.36,
                color=colors, alpha=0.4, hatch="//", label="95th percentile")
    for index in x:
        for offset, value in [(-0.18, median[index]), (0.18, p95[index])]:
            axes[1].text(index + offset, value + 0.09, f"{value:.2f}",
                         ha="center", va="bottom", fontsize=8, rotation=90)
    axes[1].set(title="Alarm onset-to-receipt delay", ylabel="Latency (s)", ylim=(0, 6.7))
    axes[1].legend(frameon=False, loc="upper left")
    for axis in axes:
        axis.set_xticks(x, labels)
        axis.spines[["top", "right"]].set_visible(False)
        axis.grid(axis="y", alpha=0.18)
        axis.set_axisbelow(True)
    fig.suptitle("Defense costs: eight controlled sessions per mode", fontsize=13)
    fig.tight_layout()
    fig.savefig(output, dpi=220, bbox_inches="tight")
    plt.close(fig)


if __name__ == "__main__":
    report = Path(__file__).resolve().parent
    plot_costs(load_costs(report.parent), report / "figures" / "defense-costs.png")
