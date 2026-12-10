"""Render the offline E4 budget and risk/coverage measurements from saved results."""
import json
from pathlib import Path

import matplotlib.pyplot as plt
from matplotlib.ticker import PercentFormatter

ROOT = Path("results")


def main():
    points = json.loads((ROOT / "compute-sweep.json").read_text())
    curves = json.loads((ROOT / "E4.json").read_text())["runs"]["proposed/4015"]["risk_coverage"]
    fig, axes = plt.subplots(1, 2, figsize=(9, 3.6), layout="constrained")
    styles = [("proposed", "Verified", "o", "#125f77", "-"), ("best_of_n", "Best of N", "x", "#aa5525", "--"),
              ("debugger", "Solver feedback", "s", "#56438a", ":")]
    for policy, label, marker, color, style in styles:
        rows = [r for r in points if r["policy"] == policy]
        axes[0].plot([r["attempt_cap"] for r in rows], [r["semantic_accuracy"] for r in rows],
                     marker=marker, color=color, linestyle=style, label=label)
    axes[0].set(xlabel="Maximum generations per case", ylabel="Exact formulation accuracy",
                xticks=[1, 2, 3], ylim=(.55, .80), title="Formulation under a shared budget")
    axes[0].legend(frameon=False)
    x = [str(row["alpha"]) for row in curves]
    axes[1].plot(x, [r["coverage"] for r in curves], marker="o", color="#125f77", label="Accepted share")
    axes[1].plot(x, [r["risk"] for r in curves], marker="s", color="#aa5525", label="Error among accepted")
    axes[1].set(xlabel="Calibration alpha", ylim=(-.05, .82), title="Selective execution")
    axes[1].legend(frameon=False)
    for ax in axes:
        ax.yaxis.set_major_formatter(PercentFormatter(1))
        ax.grid(axis="y", alpha=.2)
        ax.spines[["right", "top"]].set_visible(False)
    fig.savefig(ROOT / "comparison.png", dpi=170)
    plt.close(fig)


if __name__ == "__main__":
    main()
