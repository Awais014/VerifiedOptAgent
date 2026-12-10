"""Text-only formulation for the two-shift OpsOR controlled-language benchmark."""
import re
from dataclasses import dataclass

from src.schemas.contracts import FormalOptimizationModel, LinearConstraint, ObjectiveFunction, Variable


@dataclass
class Reading:
    sentences: list[str]
    quantities: dict[str, str]
    rules: list[tuple[str, str, float, dict[str, float]]]
    unparsed: list[str]


def sentences(text):
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", text.strip()) if s.strip()]


# The anchors keep unsupported qualifiers visible to the verifier.
REQUIREMENTS = [
    (r"Schedule at least (\d+) units in total", ">=", {"early": 1, "late": 1}),
    (r"Together the shifts must cover (\d+) units or more", ">=", {"early": 1, "late": 1}),
    (r"Limit the early shift to (\d+) units", "<=", {"early": 1}),
    (r"The early shift can handle at most (\d+) units", "<=", {"early": 1}),
    (r"Limit the late shift to (\d+) units", "<=", {"late": 1}),
    (r"The late shift can handle at most (\d+) units", "<=", {"late": 1}),
    (r"Reserve at least (\d+) units for the late shift", ">=", {"late": 1}),
    (r"At least (\d+) units must run late", ">=", {"late": 1}),
    (r"Use no more than (\d+) labor hours at 1 hour per early unit and 2 per late unit",
     "<=", {"early": 1, "late": 2}),
    (r"Labor allows (\d+) hours with early units using one and late units using two",
     "<=", {"early": 1, "late": 2}),
]


def read(text):
    parts = sentences(text)
    quantities, rules, unparsed = {}, [], []
    for source in parts:
        line = source.rstrip(".")
        if re.fullmatch(r"Plan two shifts for [\w -]+", line, re.I):
            continue
        domain = re.fullmatch(r"Use nonnegative (whole|fractional) units", line, re.I)
        objective = re.fullmatch(r"Minimize cost at (\d+) per early unit and (\d+) per late unit", line, re.I)
        if domain and "kind" not in quantities:
            quantities["kind"] = domain[1].lower()
        elif objective and "early" not in quantities:
            quantities.update(early=objective[1], late=objective[2])
        elif line.lower() == "late volume may be no greater than half the early volume":
            rules.append((source, "<=", 0, {"early": -1, "late": 2}))
        elif line.lower() == "early volume must exceed late volume by at least three units":
            rules.append((source, ">=", 3, {"early": 1, "late": -1}))
        else:
            for pattern, sense, weights in REQUIREMENTS:
                match = re.fullmatch(pattern, line, re.I)
                if match:
                    rules.append((source, sense, float(match[1]), weights))
                    break
            else:
                unparsed.append(source)
    return Reading(parts, quantities, rules, unparsed)


def formulate(text):
    reading = read(text)
    q = reading.quantities
    if not {"early", "late", "kind"} <= q.keys() or not reading.rules:
        raise ValueError("A variable domain, both unit costs and at least one supported requirement are required.")
    kind = "INTEGER" if q["kind"] == "whole" else "CONTINUOUS"
    return FormalOptimizationModel(
        problem_id="input", problem_name="Two-shift allocation", problem_type="LP" if kind == "CONTINUOUS" else "MILP",
        variables=[Variable(name=n, var_type=kind) for n in ("early", "late")],
        objective=ObjectiveFunction(sense="MINIMIZE", coefficients={n: float(q[n]) for n in ("early", "late")}),
        constraints=[LinearConstraint(name=f"r{i}", coefficients=coeff, sense=sense, rhs=rhs, source_sentence=source)
                     for i, (source, sense, rhs, coeff) in enumerate(reading.rules, 1)],
    )


def alternate_wording(text):
    """Rewrite supported independent clauses, preserving their original order and quantities."""
    text = re.sub(r"Schedule at least (\d+) units in total\.", r"Together the shifts must cover \1 units or more.", text)
    if "Together the shifts must cover" in text and "Schedule at least" not in text:
        # The second pair also changes briefs originally supplied in the alternate wording.
        text = re.sub(r"The (early|late) shift can handle at most (\d+) units\.", r"Limit the \1 shift to \2 units.", text)
    return text
