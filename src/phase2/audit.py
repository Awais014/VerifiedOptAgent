"""Requirement-level audit and label-preserving structural comparison of linear models."""
import hashlib
import math
import re
from collections import Counter, defaultdict

from .formulation import sentences


def row_key(coeff, sense, rhs):
    """Canonical orientation and positive scaling for named-variable linear rows."""
    pairs = sorted((k, float(v)) for k, v in coeff.items() if v)
    sign = -1 if sense == ">=" or (sense == "==" and pairs and pairs[0][1] < 0) else 1
    scale = abs(pairs[0][1]) if pairs else abs(rhs) or 1
    return (tuple((k, round(v * sign / scale, 9)) for k, v in pairs),
            "==" if sense == "==" else "<=", round(rhs * sign / scale, 9) or 0.0)


def row_keys(model):
    return [row_key(r.coefficients, r.sense, r.rhs) for r in model.constraints]


def signature(model):
    variables = sorted((v.name, v.var_type.value, v.lower_bound, v.upper_bound) for v in model.variables)
    obj = model.objective
    costs = sorted((n, v) for n, v in obj.coefficients.items() if v)
    return variables, (obj.sense.value, costs, obj.constant), sorted(row_keys(model))


def wl_digest(model):
    """Two rounds of Weisfeiler–Lehman refinement on the variable–row incidence graph."""
    nodes, edges = {}, defaultdict(list)
    for var in model.variables:
        nodes[("v", var.name)] = repr((var.name, var.var_type.value, var.lower_bound, var.upper_bound))
    def connect(row, weights):
        for name, value in weights:
            var = ("v", name)
            edges[row].append((value, var))
            edges[var].append((value, row))
    obj = model.objective
    nodes["obj"] = repr(("objective", obj.sense.value, obj.constant))
    connect("obj", sorted((n, v) for n, v in obj.coefficients.items() if v))
    for i, (weights, sense, rhs) in enumerate(row_keys(model)):
        nodes[i] = repr(("row", sense, rhs))
        connect(i, weights)
    def digest(value):
        return hashlib.sha256(repr(value).encode()).hexdigest()
    for _ in range(2):
        nodes = {n: digest((label, sorted((w, nodes.get(v, "undeclared")) for w, v in edges[n])))
                 for n, label in nodes.items()}
    return digest(sorted(nodes.values()))


def requirement(line):
    """Independent audit grammar. Exact clause matches prevent accepting an extra qualifier."""
    table = (
        (r"(?:Schedule at least (\d+) units in total|Together the shifts must cover (\d+) units or more)", {"early": 1, "late": 1}, ">="),
        (r"(?:Limit the (early|late) shift to (\d+) units|The (early|late) shift can handle at most (\d+) units)", None, "<="),
        (r"(?:Reserve at least (\d+) units for the late shift|At least (\d+) units must run late)", {"late": 1}, ">="),
        (r"(?:Use no more than (\d+) labor hours at 1 hour per early unit and 2 per late unit|Labor allows (\d+) hours with early units using one and late units using two)", {"early": 1, "late": 2}, "<="),
    )
    if line == "late volume may be no greater than half the early volume":
        return row_key({"early": 1, "late": -2}, ">=", 0)
    if line == "early volume must exceed late volume by at least three units":
        return row_key({"late": 1, "early": -1}, "<=", -3)
    for pattern, coeff, sense in table:
        match = re.fullmatch(pattern, line, re.I)
        if match:
            values = [v for v in match.groups() if v is not None]
            return row_key(coeff or {values[0]: 1}, sense, float(values[-1]))
    return None


def audit(text, model):
    available = defaultdict(Counter)
    for row, key in zip(model.constraints, row_keys(model)):
        available[row.source_sentence][key] += 1
    missing, unknown, issues = [], [], []
    total = matched = 0
    roles = Counter()
    for sentence in sentences(text):
        line = sentence.lower().rstrip(".")
        if re.fullmatch(r"plan two shifts for [\w -]+", line):
            continue
        objective = re.fullmatch(r"minimize cost at (\d+) per early unit and (\d+) per late unit", line)
        bounds = re.fullmatch(r"use nonnegative (whole|fractional) units", line)
        if objective:
            roles["objective"] += 1
            costs = dict(zip(("early", "late"), map(float, objective.groups())))
            if model.objective.sense != "MINIMIZE" or model.objective.coefficients != costs or model.objective.constant:
                issues.append("Objective disagrees with unit costs or minimization direction.")
        elif bounds:
            roles["domain"] += 1
            kind = "INTEGER" if bounds[1] == "whole" else "CONTINUOUS"
            if ({v.name for v in model.variables} != {"early", "late"} or
                    any(v.var_type != kind or v.lower_bound != 0 or v.upper_bound is not None for v in model.variables)):
                issues.append("Variable declarations disagree with source domains.")
        else:
            total += 1
            key = requirement(line)
            if key is None:
                unknown.append(sentence)
            elif available[sentence][key]:
                available[sentence][key] -= 1
                matched += 1
            else:
                missing.append(sentence)
    if roles != {"objective": 1, "domain": 1} or not total:
        issues.append("Expected a unique objective, a variable domain and explicit requirements.")
    extra = sum(sum(bucket.values()) for bucket in available.values())
    severity = max(1 - matched / max(1, total), extra / max(1, len(model.constraints)), float(bool(issues)))
    return {"matched": matched, "requirements": total, "extra": extra, "missing": missing,
            "unrecognized": unknown, "issues": issues, "score": severity}


def calibrate(scores, alpha):
    """One maximum score per independent calibration group, using valid outputs only."""
    if not scores or not 0 < alpha < 1:
        raise ValueError("Need calibration groups and alpha between zero and one.")
    rank = math.ceil((len(scores) + 1) * (1 - alpha))
    # A non-informative upper order statistic should defer deployment.
    return sorted(scores)[rank - 1] if rank <= len(scores) else None
