"""Compare solving accuracy on the paper-era NL4Opt and IndustryOR public test splits."""
import argparse
import hashlib
import json
import math
import subprocess
from pathlib import Path

from .run import save
from src.phase2.pipeline import POLICIES, run
from src.phase2.providers import Offline

REVISION = "f46b2c5bcf749d8188b04a8e3a6c57dbfdf94dd3"
PAPER = "https://proceedings.iclr.cc/paper_files/paper/2025/hash/fbe6dd68b0cf2b1d43b458d2b8ca31b0-Abstract-Conference.html"
SPLITS = {
    "NL4Opt": ("e8465346b46ca52ded085fcce7c43557b164577a921a0fd1ad2da1d6ef388073", .93),
    "IndustryOR": ("883f51b09b499bf2f3b8cd424cc8a91b3477c26de7c5de61f5193439a14ba1b0", .46),
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path, help="Clone of github.com/antgroup/LLMOPT containing the pinned revision")
    args = parser.parse_args()
    fit = json.loads(Path("results/calibration.json").read_text())
    if fit["provider"] != Offline.name:
        raise ValueError("Run the offline experiments to fit the offline policy first.")
    result = {"upstream_revision": REVISION, "paper_table": 1, "paper_url": PAPER,
              "base_result_source": "reported by authors for LLMOPT Qwen1.5-14B",
              "our_provider": Offline.name, "datasets": {}}
    for name, (checksum, published) in SPLITS.items():
        path = f"data/testset/testset_{name}.jsonl"
        data = subprocess.check_output(["git", "-C", str(args.checkout), "show", f"{REVISION}:{path}"])
        if hashlib.sha256(data).hexdigest() != checksum:
            raise ValueError(f"Checksum mismatch for {path}")
        outcomes = []
        for line in data.splitlines():
            item = json.loads(line)
            out = run(item["question"], Offline(), POLICIES["proposed"], fit["threshold"], fit["max_attempts"])
            solved = out["solver"]
            obj = solved.objective_value if solved and solved.success else None
            target = item["ground_truth"]
            correct = obj is not None and isinstance(target, (int, float)) and math.isclose(obj, target, abs_tol=.005)
            outcomes.append({"id": item["id"], "objective": obj, "correct": correct, "action": out["action"]})
        result["datasets"][name] = {"file": path, "sha256": checksum, "n": len(outcomes),
                                    "paper_solving_accuracy": published,
                                    "our_solving_accuracy": sum(r["correct"] for r in outcomes) / len(outcomes),
                                    "cases": outcomes}
    save(Path("results/E2-public.json"), result)


if __name__ == "__main__":
    main()
