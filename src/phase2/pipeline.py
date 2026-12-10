"""Bounded orchestration with auditable decisions. Entry point accepts only operational text."""
from dataclasses import dataclass
from time import perf_counter

from src.tools.solver_runner import SolverRunnerTool
from src.schemas.contracts import DecisionAction
from .audit import audit
from .formulation import sentences
from .providers import GenerationError


@dataclass(frozen=True)
class Policy:
    verify: bool = True
    calibrate: bool = True
    strategy: str = "review"


POLICIES = {
    "direct": Policy(False, False, "once"),
    "debugger": Policy(False, False, "solver"),
    "proposed": Policy(),
    "without_verification": Policy(False, True, "review"),
    "without_calibration": Policy(True, False, "review"),
    "without_retry": Policy(True, True, "once"),
    "best_of_n": Policy(False, False, "sample"),
}


def run(text, generator, policy, threshold, max_attempts=2):
    if max_attempts < 1:
        raise ValueError("max_attempts must be positive")
    start = perf_counter()
    traces = [{"state": "parse", "sentences": sentences(text)}]
    feedback = ""
    best, best_rank = None, None
    calls = solves = 0
    solver = SolverRunnerTool()
    for attempt in range(1, max_attempts + 1):
        calls += 1
        try:
            model = generator.generate(text, feedback, attempt)
        except (ValueError, GenerationError) as exc:
            feedback = str(exc)
            traces.append({"state": "formulation_error", "attempt": attempt, "message": feedback})
            if policy.strategy == "once" or isinstance(exc, GenerationError):
                break
            continue
        traces.append({"state": "formulate", "attempt": attempt, "model": model.model_dump(mode="json",
                       exclude={"executable_python_code", "latex_formulation"})})
        solved = solver.solve(model)
        solves += 1
        traces.append({"state": "solve", "attempt": attempt, "solver": solved.model_dump()})
        report = audit(text, model) if policy.verify else None
        if report is not None:
            traces.append({"state": "verify", "attempt": attempt, **report})
        score = report["score"] if report else 0.0
        rank = (solved.success, -score, len(model.constraints))
        if best is None or rank > best_rank:
            best, best_rank = (model, solved, report, score, attempt), rank
        if policy.strategy == "once":
            break
        if policy.strategy != "sample" and solved.success and not (policy.strategy == "review" and score > 0):
            break
        feedback = solved.status_message if not solved.success else ""
        if report and score:
            feedback += f" Missing {report['missing']}. Unrecognized {report['unrecognized']}. Extra rows {report['extra']}. {report['issues']}"
        if attempt < max_attempts:
            traces.append({"state": "resample" if policy.strategy == "sample" else "retry",
                           "feedback": feedback, "after_attempt": attempt})

    model, solved, report, score, selected = best or (None, None, None, None, None)
    if not solved or not solved.success:
        decision = DecisionAction.ABSTAIN_UNCERTAIN
        reason = solved.status_message if solved else feedback
    elif policy.calibrate and (threshold is None or score > threshold):
        decision = DecisionAction.ESCALATE_TO_HUMAN
        reason = "Calibration unavailable." if threshold is None else f"Audit score {score:.4f} exceeds {threshold:.4f}."
    else:
        decision = DecisionAction.ACCEPT_AND_EXECUTE
        reason = "Solver reached an optimum."
        if policy.calibrate:
            reason += f" Audit score {score:.4f} is within {threshold:.4f}."
    traces.append({"state": "decision", "selected_attempt": selected, "action": decision.value, "reason": reason})
    return {"model": model, "solver": solved, "audit": report, "score": score, "action": decision.value,
            "trace": traces, "generations": calls, "solver_calls": solves, "tokens": generator.tokens,
            "latency_ms": (perf_counter() - start) * 1000}
