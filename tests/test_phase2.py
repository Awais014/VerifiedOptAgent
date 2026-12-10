import json
import unittest
from collections import Counter
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from data.phase2 import cases
from experiments.controls import Challenge
from experiments.run import metrics, score
from src.phase2.audit import audit, calibrate, signature, wl_digest
from src.phase2.formulation import formulate
from src.phase2.pipeline import POLICIES, run
from src.phase2.providers import ChatProvider, GenerationError, Offline
from src.tools.solver_runner import SolverRunnerTool


class PhaseTwo(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.all_cases = list(cases())
        cls.dev = {c.variant: c for c in cls.all_cases if c.split == "dev"}

    def test_split_manifest_and_group_isolation(self):
        manifest_path = Path(__file__).resolve().parents[1] / "data/phase2_splits.json"
        manifest = json.loads(manifest_path.read_text())["groups"]
        for c in self.all_cases:
            self.assertEqual(manifest[c.group], c.split)
        self.assertEqual(Counter(manifest.values()), {"dev": 15, "calibration": 25, "test": 50})
        self.assertEqual(len(set(c.id for c in self.all_cases)), 720)

    def test_semantic_equivalence(self):
        case = self.dev["clean"]
        model = formulate(case.text)
        row = model.constraints[0]
        row.coefficients = {k: -3 * v for k, v in row.coefficients.items()}
        row.rhs *= -3
        row.sense = "<="
        model.constraints.reverse()
        self.assertEqual(signature(model), signature(case.gold))
        self.assertEqual(wl_digest(model), wl_digest(case.gold))
        self.assertEqual(audit(case.text, model)["score"], 0)
        model.constraints[-1].rhs -= 1
        self.assertNotEqual(wl_digest(model), wl_digest(case.gold))
        self.assertGreater(audit(case.text, model)["score"], 0)

    def test_unrecognized_sentence_escalates(self):
        text = self.dev["clean"].text + " Maintain a weekend reserve."
        out = run(text, Offline(), POLICIES["proposed"], 0)
        self.assertEqual(out["action"], "ESCALATE_TO_HUMAN")
        self.assertIn("Maintain a weekend reserve.", out["audit"]["unrecognized"])

    def test_corruptions_and_retry(self):
        case = self.dev["clean"]
        for variant, action in (("transient_drop", "ACCEPT_AND_EXECUTE"), ("persistent_flip", "ESCALATE_TO_HUMAN"),
                                ("persistent_extra", "ESCALATE_TO_HUMAN")):
            with self.subTest(variant=variant):
                result = run(case.text, Challenge(Offline(), variant), POLICIES["proposed"], 0)
                self.assertEqual(result["generations"], 2)
                self.assertEqual(result["action"], action)
                self.assertEqual(result["trace"][-1]["state"], "decision")
        result = run(case.text, Challenge(Offline(), "transient_drop"), POLICIES["proposed"], 0, 1)
        self.assertEqual(result["action"], "ESCALATE_TO_HUMAN")

    def test_probe_disagreement_and_missing_calibration(self):
        class ChangedOnParaphrase(Offline):
            def generate(self, text, feedback, attempt):
                model = super().generate(text, feedback, attempt)
                if attempt == 2:
                    model.objective.constant = 5
                return model
        text = self.dev["clean"].text
        result = run(text, ChangedOnParaphrase(), POLICIES["proposed"], 0)
        self.assertEqual(result["action"], "ESCALATE_TO_HUMAN")
        self.assertIn("invariance", [event["state"] for event in result["trace"]])
        clean = run(text, Offline(), POLICIES["proposed"], 0)
        self.assertEqual(clean["action"], "ACCEPT_AND_EXECUTE")
        self.assertEqual(clean["solver_calls"], 2)

    def test_abstains_on_infeasible_or_no_model(self):
        for text in (self.dev["contradiction"].text, "No unit costs were provided."):
            out = run(text, Offline(), POLICIES["proposed"], 1)
            self.assertEqual(out["action"], "ABSTAIN_UNCERTAIN")

    def test_calibration_and_missing_denominator(self):
        self.assertIsNone(calibrate([0]*6, .05))
        self.assertEqual(calibrate(list(range(25)), .20), 20)
        c = self.dev["clean"]
        result = run(c.text, Offline(), POLICIES["proposed"], None)
        self.assertEqual(result["action"], "ESCALATE_TO_HUMAN")
        m = metrics([score(c, result, SolverRunnerTool().solve(c.gold))])
        self.assertIsNone(m["accepted_error_rate"])
        self.assertIsNone(m["sis"])

    def test_solver_rejects_invalid_model(self):
        for issue in ("unknown", "duplicate", "nan"):
            model = self.dev["clean"].gold.model_copy(deep=True)
            if issue == "unknown":
                model.objective.coefficients["unused_typo"] = 10
            elif issue == "duplicate":
                model.constraints[0].name = model.constraints[1].name
            else:
                model.objective.constant = float("nan")
            self.assertFalse(SolverRunnerTool().solve(model).success)

    def test_chat_adapter_uses_response_and_usage(self):
        c = self.dev["clean"]
        wire = {"usage": {"total_tokens": 2200}, "choices": [{"message": {"content": c.gold.model_dump_json()}}]}
        provider = ChatProvider("sample-model", 20000, endpoint="http://localhost:8000/v1/chat/completions")
        with patch("src.phase2.providers.request.urlopen", return_value=BytesIO(json.dumps(wire).encode())) as send:
            self.assertEqual(signature(provider.generate(c.text, "", 1)), signature(c.gold))
            self.assertEqual(provider.tokens, 2200)
            self.assertEqual(json.loads(send.call_args.args[0].data)["model"], "sample-model")
        provider.budget = 10
        with self.assertRaises(GenerationError):
            provider.generate(c.text, "", 2)


if __name__ == "__main__":
    unittest.main()
