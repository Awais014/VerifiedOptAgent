"""Use E4 at one, two and three candidate generations to measure the offline compute trade-off."""
import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from .run import execute, save


def main():
    points = []
    with TemporaryDirectory() as work:
        for cap in (1, 2, 3):
            out = Path(work) / str(cap)
            args = argparse.Namespace(experiment="E4", split="test", provider="offline", model="", alpha=.05,
                                      token_budget=20000, attempts=cap, output=out, logs=out)
            execute(args)
            report = json.loads((out / "E4.json").read_text())
            for label, row in report["runs"].items():
                points.append({"attempt_cap": cap, "policy": label.split("/")[0], **{
                    k: row[k] for k in ("semantic_accuracy", "coverage", "accepted_error_rate",
                                        "mean_generations", "mean_solver_calls", "mean_tokens")}})
    save(Path("results/compute-sweep.json"), points)


if __name__ == "__main__":
    main()
