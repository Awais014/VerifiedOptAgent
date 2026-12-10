"""Reproduce E1–E6. Run from the repository root with python -m experiments.run."""
import argparse
import csv
import gzip
import hashlib
import io
import json
import os
import platform
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean, stdev

import numpy
import pydantic
import scipy

from data.phase2 import SEED, cases
from src.phase2.audit import calibrate, row_keys, signature, wl_digest
from src.phase2.pipeline import POLICIES, run
from src.phase2.providers import ChatProvider, Offline
from src.tools.solver_runner import SolverRunnerTool
from .controls import Challenge

EXPERIMENTS = {
    "E1": ("direct",), "E2": ("debugger",), "E3": ("proposed",),
    "E4": ("debugger", "proposed", "best_of_n"),
    "E5": ("proposed", "without_verification", "without_calibration", "without_retry"),
    "E6": ("direct", "debugger", "proposed", "best_of_n"),
}
ACCEPT = "ACCEPT_AND_EXECUTE"


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, allow_nan=False) + "\n")


def archived_rows(path, rows):
    stream = io.StringIO()
    writer = csv.DictWriter(stream, fieldnames=rows[0].keys())
    writer.writeheader()
    writer.writerows(rows)
    path.write_bytes(gzip.compress(stream.getvalue().encode(), mtime=0))


def fit(calibration, policy, generator, attempts, alpha):
    groups = defaultdict(list)
    for case in calibration:
        result = run(case.text, Challenge(generator(), case.variant), POLICIES[policy], None, attempts)
        if result["solver"] and result["solver"].success and signature(result["model"]) == signature(case.gold):
            groups[case.group].append(result["score"])
    maxima = {g: max(v) for g, v in groups.items()}
    return {"threshold": calibrate(list(maxima.values()), alpha) if maxima else None,
            "group_maxima": maxima, "eligible_groups": len(maxima), "alpha": alpha}


def score(case, result, reference):
    model, solved = result["model"], result["solver"]
    exact = model is not None and signature(model) == signature(case.gold)
    optimal = bool(reference.success and solved and solved.success and
                   abs(reference.objective_value - solved.objective_value) <= 1e-6)
    success = bool(solved and solved.success)
    rows = Counter(row_keys(model)) if model else Counter()
    gold = Counter(row_keys(case.gold))
    matched = sum((rows & gold).values())
    accepted = result["action"] == ACCEPT
    correct_execution = bool(exact and optimal)
    if model is None:
        failure = "no_candidate"
    elif not exact:
        failure = "missing_row" if len(model.constraints) < len(case.gold.constraints) else (
            "extra_row" if len(model.constraints) > len(case.gold.constraints) else "changed_structure_or_coefficient")
    elif reference.success and not optimal:
        failure = "optimal_solution_missed"
    elif correct_execution and not accepted:
        failure = "valid_solution_deferred"
    else:
        failure = ""
    first_audit = next((e for e in result["trace"] if e["state"] == "verify"), {})
    return {"initial_audit_flag": first_audit.get("score", 0) > 0 if first_audit else None,
            "id": case.id, "group": case.group, "variant": case.variant, "exact": exact, "optimal": optimal,
            "reference_feasible": bool(reference.success), "solver_ok": success, "action": result["action"],
            "execution_correct": correct_execution, "accepted_error": accepted and not correct_execution,
            "failure": failure, "matched": matched, "gold_rows": sum(gold.values()), "pred_rows": sum(rows.values()),
            "extra_rows": sum(rows.values()) - matched, "wl": wl_digest(model) if model else "",
            "score": result["score"], "generations": result["generations"], "solver_calls": result["solver_calls"],
            "tokens": result["tokens"], "latency_ms": round(result["latency_ms"], 4)}


def frac(a, b):
    return round(a / b, 6) if b else None


def metrics(rows):
    n = len(rows)
    accepted = sum(r["action"] == ACCEPT for r in rows)
    pairs = defaultdict(dict)
    for r in rows:
        if r["variant"] in ("clean", "paraphrase"):
            pairs[r["group"]][r["variant"]] = r["wl"]
    # Exact canonical equality is checked separately at pairing time.
    comparable = [p for p in pairs.values() if len(p) == 2]
    errors = sum(r["accepted_error"] for r in rows)
    return {
        "n": n, "semantic_accuracy": frac(sum(r["exact"] for r in rows), n),
        "objective_accuracy_on_feasible": frac(sum(r["optimal"] for r in rows), sum(r["reference_feasible"] for r in rows)),
        "ccr": frac(sum(r["matched"] for r in rows), sum(r["gold_rows"] for r in rows)),
        "hcr": frac(sum(r["extra_rows"] for r in rows), sum(r["pred_rows"] for r in rows)),
        "sis": frac(sum(bool(p["clean"]) and p["clean"] == p["paraphrase"] for p in comparable), len(comparable)),
        "initial_audit_flag_rate": frac(sum(r["initial_audit_flag"] is True for r in rows),
                                       sum(r["initial_audit_flag"] is not None for r in rows)),
        "correct_models_per_generation": frac(sum(r["exact"] for r in rows), sum(r["generations"] for r in rows)),
        "correct_models_per_1k_tokens": frac(1000 * sum(r["exact"] for r in rows), sum(r["tokens"] for r in rows)),
        "accepted": accepted, "coverage": frac(accepted, n), "accepted_errors": errors,
        "accepted_error_rate": frac(errors, accepted),
        "escalation_precision": frac(sum(r["action"] == "ESCALATE_TO_HUMAN" and not r["execution_correct"] for r in rows),
                                     sum(r["action"] == "ESCALATE_TO_HUMAN" for r in rows)),
        "decisions": dict(Counter(r["action"] for r in rows)),
        "failures": dict(Counter(r["failure"] for r in rows if r["failure"])),
        "mean_generations": mean(r["generations"] for r in rows), "mean_solver_calls": mean(r["solver_calls"] for r in rows),
        "mean_tokens": mean(r["tokens"] for r in rows), "latency_ms_mean": mean(r["latency_ms"] for r in rows),
        "latency_ms_p95": float(numpy.percentile([r["latency_ms"] for r in rows], 95)),
    }


def execute(args):
    output = args.output
    output.mkdir(parents=True, exist_ok=True)
    experiments = list(EXPERIMENTS) if args.experiment == "all" else [args.experiment]
    policies = list(dict.fromkeys(p for e in experiments for p in EXPERIMENTS[e]))
    dataset = list(cases())
    calibration = [c for c in dataset if c.split == "calibration"]
    evaluation = [c for c in dataset if c.split == args.split]
    seeds = [SEED] if args.provider == "offline" else [SEED, SEED+1, SEED+2]
    refs = {c.id: SolverRunnerTool().solve(c.gold) for c in evaluation}
    all_rows, fits, sample = [], {}, {}
    def generator(seed):
        return Offline() if args.provider == "offline" else ChatProvider(args.model, args.token_budget, seed)
    name = generator(seeds[0]).name
    for seed in seeds:
        for policy in policies:
            fit_data = {}
            if POLICIES[policy].calibrate:
                fit_data = fit(calibration, policy, lambda: generator(seed), args.attempts, args.alpha)
                fit_data.update(provider=name, max_attempts=args.attempts, token_budget=args.token_budget, policy=policy)
                fits[policy, seed] = fit_data
                if policy == "proposed" and seed == seeds[0]:
                    save(output / "calibration.json", fit_data)
            for case in evaluation:
                result = run(case.text, Challenge(generator(seed), case.variant), POLICIES[policy],
                             fit_data.get("threshold"), args.attempts)
                row = score(case, result, refs[case.id])
                # Pair keys include the exact canonical signature; WL collisions cannot certify equivalence.
                if case.variant in ("clean", "paraphrase") and result["model"]:
                    sig = json.dumps(signature(result["model"]), separators=(",", ":"))
                    row["wl"] += "." + hashlib.sha256(sig.encode()).hexdigest()
                all_rows.append(dict(policy=policy, seed=seed, **row))
                if policy == "proposed" and seed == seeds[0] and case.variant not in sample:
                    sample[case.variant] = {"id": case.id, "text": case.text, "outcome": row, "trajectory": result["trace"]}
    settings = {"split": args.split, "cases": len(evaluation), "groups": len({c.group for c in evaluation}),
                "provider": name, "seeds": seeds, "temperature": 0 if args.provider == "chat" else None,
                "alpha": args.alpha, "attempt_limit": args.attempts, "token_budget": args.token_budget,
                "python": platform.python_version(), "numpy": numpy.__version__, "scipy": scipy.__version__,
                "pydantic": pydantic.__version__, "base_paper_checkpoint_reproduced": False}
    for experiment in experiments:
        subset = [r for r in all_rows if r["policy"] in EXPERIMENTS[experiment]]
        report = {"settings": settings, "runs": {}, "across_seeds": {}}
        for policy in EXPERIMENTS[experiment]:
            stats = []
            for seed in seeds:
                rows = [r for r in subset if r["policy"] == policy and r["seed"] == seed]
                m = metrics(rows)
                stats.append(m)
                if experiment == "E4":
                    m["by_variant"] = {v: metrics([r for r in rows if r["variant"] == v]) for v in sorted({r["variant"] for r in rows})}
                    if policy == "proposed":
                        fit_values = list(fits[policy, seed]["group_maxima"].values())
                        curve = []
                        for alpha in (.01, .05, .10, .20):
                            q = calibrate(fit_values, alpha) if fit_values else None
                            selected = [r for r in rows if r["solver_ok"] and q is not None and r["score"] <= q]
                            curve.append({"alpha": alpha, "q": q, "accepted": len(selected),
                                          "coverage": frac(len(selected), len(rows)),
                                          "risk": frac(sum(not r["execution_correct"] for r in selected), len(selected))})
                        m["risk_coverage"] = curve
                report["runs"][f"{policy}/{seed}"] = m
            report["across_seeds"][policy] = {}
            for key in ("semantic_accuracy", "accepted_error_rate", "coverage", "mean_tokens", "latency_ms_mean"):
                values = [s[key] for s in stats if s[key] is not None]
                report["across_seeds"][policy][key] = {"mean": mean(values) if values else None,
                                                      "sample_sd": stdev(values) if len(values) > 1 else None,
                                                      "defined_runs": len(values)}
        save(output / f"{experiment}.json", report)
    archived_rows(output / f"cases-{args.experiment}.csv.gz", all_rows)
    if sample:
        save(args.logs / f"trajectories-{args.split}.json", list(sample.values()))
    print(f"{len(all_rows)} scored runs from {len(evaluation)} {args.split} cases saved in {output}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--experiment", choices=["all", *EXPERIMENTS], default="all")
    parser.add_argument("--split", choices=["dev", "test"], default="test")
    parser.add_argument("--output", type=Path, default=Path("results"))
    parser.add_argument("--logs", type=Path, default=Path("logs"))
    parser.add_argument("--provider", choices=["offline", "chat"], default="offline")
    parser.add_argument("--model", default=os.getenv("OPT_MODEL", "gpt-4o-2024-08-06"))
    parser.add_argument("--attempts", type=int, default=2)
    parser.add_argument("--token-budget", type=int, default=20000)
    parser.add_argument("--alpha", type=float, default=.05)
    args = parser.parse_args()
    if args.attempts < 1 or args.token_budget < 1 or not 0 < args.alpha < 1:
        parser.error("Use positive budgets and 0 < alpha < 1.")
    execute(args)


if __name__ == "__main__":
    main()
