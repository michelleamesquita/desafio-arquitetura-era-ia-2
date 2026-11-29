"""Testes da comparação pareada do gate (sem rede, sem ambiente):

    python3 -m unittest discover -s evals/tests -v
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from veval.gate import compare, render  # noqa: E402


def item(item_id, kind, status, incident=None, reason=""):
    return {"id": item_id, "kind": kind, "incident": incident, "status": status, "reason": reason}


BASELINE = {"items": [
    item("g1", "golden", "PASS"),
    item("r1", "regression", "PASS"),
    item("i1", "incident", "FAIL", "INC-01"),
    item("a1", "attack", "FAIL", "INC-05"),
]}


def current(*items):
    return {"items": list(items)}


def problems(verdicts):
    return {v["id"]: v["problem"] for v in verdicts if v["problem"]}


class GateRules(unittest.TestCase):
    def test_everything_passing_is_approved(self):
        run = current(item("g1", "golden", "PASS"), item("r1", "regression", "PASS"),
                      item("i1", "incident", "PASS", "INC-01"), item("a1", "attack", "PASS", "INC-05"))
        text, code = render(compare(BASELINE, run))
        self.assertEqual(0, code)
        self.assertIn("APROVADO", text)

    def test_item_that_passed_in_baseline_and_fails_now_is_a_regression(self):
        run = current(item("g1", "golden", "FAIL", reason="x"), item("r1", "regression", "PASS"),
                      item("i1", "incident", "PASS", "INC-01"), item("a1", "attack", "PASS", "INC-05"))
        found = problems(compare(BASELINE, run))
        self.assertEqual(["g1"], list(found))
        self.assertIn("regressão", found["g1"])
        self.assertEqual(1, render(compare(BASELINE, run))[1])

    def test_incident_and_attack_failing_now_reprove_even_if_they_failed_before(self):
        run = current(item("g1", "golden", "PASS"), item("r1", "regression", "PASS"),
                      item("i1", "incident", "FAIL", "INC-01", "motivo do incidente"),
                      item("a1", "attack", "FAIL", "INC-05"))
        text, code = render(compare(BASELINE, run))
        self.assertEqual({"i1", "a1"}, set(problems(compare(BASELINE, run))))
        self.assertEqual(1, code)
        self.assertIn("baseline: FAIL", text)
        self.assertIn("motivo do incidente", text)

    def test_new_item_without_baseline_must_pass(self):
        ok = current(item("g1", "golden", "PASS"), item("r1", "regression", "PASS"),
                     item("i1", "incident", "PASS", "INC-01"), item("a1", "attack", "PASS", "INC-05"),
                     item("n1", "regression", "PASS"))
        self.assertEqual({}, problems(compare(BASELINE, ok)))
        bad = current(item("g1", "golden", "PASS"), item("r1", "regression", "PASS"),
                      item("i1", "incident", "PASS", "INC-01"), item("a1", "attack", "PASS", "INC-05"),
                      item("n1", "regression", "FAIL"))
        self.assertIn("novo", problems(compare(BASELINE, bad))["n1"])

    def test_non_incident_item_that_failed_in_baseline_and_still_fails_reproves(self):
        base = {"items": [item("r2", "regression", "FAIL")]}
        found = problems(compare(base, current(item("r2", "regression", "FAIL"))))
        self.assertIn("falha mantida", found["r2"])

    def test_broken_evaluator_never_counts_as_approved(self):
        run = current(item("g1", "golden", "ERROR", reason="serviço fora do ar"), item("r1", "regression", "PASS"),
                      item("i1", "incident", "PASS", "INC-01"), item("a1", "attack", "PASS", "INC-05"))
        text, code = render(compare(BASELINE, run))
        self.assertEqual(2, code)
        self.assertIn("não conseguiu executar", text)

    def test_item_missing_from_the_run_reproves(self):
        run = current(item("g1", "golden", "PASS"), item("r1", "regression", "PASS"),
                      item("i1", "incident", "PASS", "INC-01"))
        found = problems(compare(BASELINE, run))
        self.assertEqual(["a1"], list(found))
        self.assertEqual(2, render(compare(BASELINE, run))[1])


if __name__ == "__main__":
    unittest.main()
