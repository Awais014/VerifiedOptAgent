"""Exercise the offline Phase 2 workflow on the five original free-form Phase 1 prompts."""
import json
from pathlib import Path

from experiments.run import save
from src.phase2.pipeline import POLICIES, run
from src.phase2.providers import Offline


if __name__ == "__main__":
    calibration = json.loads(Path("results/calibration.json").read_text())
    if calibration["provider"] != Offline.name:
        raise ValueError("Regenerate the offline calibration before running the transfer check.")
    inputs = json.loads(Path("data/opsor_bench.json").read_text())
    outcomes = []
    for item in inputs:
        res = run(item["natural_language_text"], Offline(), POLICIES["proposed"], calibration["threshold"])
        outcomes.append({"id": item["id"], "action": res["action"], "candidate": res["model"] is not None,
                         "trace": res["trace"]})
    save(Path("results/phase1-transfer.json"), outcomes)
