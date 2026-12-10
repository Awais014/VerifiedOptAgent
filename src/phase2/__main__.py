"""Solve one operational brief from a UTF-8 file or standard input."""
import argparse
import json
import os
import sys
from pathlib import Path

from .pipeline import POLICIES, run
from .providers import ChatProvider, Offline


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", nargs="?", type=Path)
    parser.add_argument("--policy", choices=POLICIES, default="proposed")
    parser.add_argument("--provider", choices=["offline", "chat"], default="offline")
    parser.add_argument("--model", default=os.getenv("OPT_MODEL", "gpt-4o-2024-08-06"))
    parser.add_argument("--calibration", type=Path, default=Path(__file__).resolve().parents[2] / "results/calibration.json")
    parser.add_argument("--attempts", type=int, default=2)
    parser.add_argument("--token-budget", type=int, default=20000)
    args = parser.parse_args()
    text = args.file.read_text() if args.file else sys.stdin.read()
    if not text.strip():
        parser.error("Provide operational text in a file or on standard input.")
    provider = Offline() if args.provider == "offline" else ChatProvider(args.model, args.token_budget)
    q = None
    if args.calibration.is_file():
        fit = json.loads(args.calibration.read_text())
        if (fit["provider"] == provider.name and fit["max_attempts"] == args.attempts
                and fit["policy"] == args.policy and fit.get("token_budget") == args.token_budget):
            q = fit["threshold"]
    result = run(text, provider, POLICIES[args.policy], q, args.attempts)
    print(json.dumps({k: v.model_dump() if hasattr(v, "model_dump") else v for k, v in result.items()}, indent=2))


if __name__ == "__main__":
    main()
