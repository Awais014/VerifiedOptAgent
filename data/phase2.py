"""Fixed, grouped OpsOR-Shift extension. Gold models are built directly from numeric parameters."""
import json
from dataclasses import dataclass
from pathlib import Path
from random import Random

from src.schemas.contracts import FormalOptimizationModel, LinearConstraint, ObjectiveFunction, Variable

DOMAINS = ("baggage handling", "deicing", "ground crew rostering", "freight loading", "relief packing")
VARIANTS = ("clean", "paraphrase", "transient_drop", "persistent_flip", "persistent_extra",
            "contradiction", "ratio_policy", "coupled_policy")
SEED = 4015


@dataclass
class Case:
    group: str
    split: str
    variant: str
    text: str
    gold: FormalOptimizationModel

    @property
    def id(self):
        return self.group + "/" + self.variant


def cases():
    rng = Random(SEED)
    for domain_index, domain in enumerate(DOMAINS):
        indices = list(range(18))
        rng.shuffle(indices)
        for i in range(18):
            rank = indices.index(i)
            split = "dev" if rank < 3 else "calibration" if rank < 8 else "test"
            group = f"D{domain_index+1}-{i+1:02}"
            need = rng.randint(24, 100)
            early = need - rng.randint(4, 10)
            late = rng.randint(11, 22)
            minimum = rng.randint(2, 6)
            hours = need + late + 5
            cheap, dear = rng.randint(6, 14), rng.randint(16, 30)
            prices = (cheap, dear) if i % 3 else (dear, cheap)
            kind = "CONTINUOUS" if domain_index in (3, 4) else "INTEGER"
            for variant in VARIANTS:
                demand = early + late + 1 if variant == "contradiction" else need
                rows = [({"early": 1, "late": 1}, ">=", demand), ({"early": 1}, "<=", early),
                        ({"late": 1}, "<=", late), ({"late": 1}, ">=", minimum),
                        ({"early": 1, "late": 2}, "<=", hours)]
                if variant == "paraphrase":
                    clauses = [f"Together the shifts must cover {demand} units or more.",
                               f"The early shift can handle at most {early} units.",
                               f"The late shift can handle at most {late} units.",
                               f"At least {minimum} units must run late.",
                               f"Labor allows {hours} hours with early units using one and late units using two."]
                else:
                    clauses = [f"Schedule at least {demand} units in total.", f"Limit the early shift to {early} units.",
                               f"Limit the late shift to {late} units.", f"Reserve at least {minimum} units for the late shift.",
                               f"Use no more than {hours} labor hours at 1 hour per early unit and 2 per late unit."]
                if variant == "ratio_policy":
                    clauses.append("Late volume may be no greater than half the early volume.")
                    rows.append(({"early": -1, "late": 2}, "<=", 0))
                if variant == "coupled_policy":
                    clauses.append("Early volume must exceed late volume by at least three units.")
                    rows.append(({"early": 1, "late": -1}, ">=", 3))
                text = " ".join([f"Plan two shifts for {domain}.",
                                 f"Use nonnegative {'whole' if kind == 'INTEGER' else 'fractional'} units.",
                                 f"Minimize cost at {prices[0]} per early unit and {prices[1]} per late unit.", *clauses])
                gold = FormalOptimizationModel(
                    problem_id=group, problem_name=domain, variables=[Variable(name=n, var_type=kind) for n in ("early", "late")],
                    objective=ObjectiveFunction(sense="MINIMIZE", coefficients=dict(zip(("early", "late"), prices))),
                    constraints=[LinearConstraint(name=f"g{j}", coefficients=c, sense=s, rhs=b, source_sentence=t)
                                 for j, ((c, s, b), t) in enumerate(zip(rows, clauses))])
                yield Case(group, split, variant, text, gold)


if __name__ == "__main__":
    dest = Path(__file__).with_name("phase2_splits.json")
    groups = {c.group: c.split for c in cases()}
    dest.write_text(json.dumps({"seed": SEED, "groups": groups}, indent=2) + "\n")
