"""Tests for cents. Standard library only -- run with:

    python3 -m unittest discover -s tests -v

Detection and false-positive cases carry equal weight. A linter that flags every
float in a scientific codebase gets turned off within a day, so proving it stays
quiet on legitimate floats matters as much as catching money bugs.
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "cents.py"

_spec = importlib.util.spec_from_file_location("cents", SCRIPT)
assert _spec and _spec.loader
cents = importlib.util.module_from_spec(_spec)
sys.modules["cents"] = cents
_spec.loader.exec_module(cents)


def scan(src: str) -> list:
    return cents.scan_source(textwrap.dedent(src), "x.py").findings


def kinds(src: str) -> set[str]:
    return {f.kind for f in scan(src)}


class TestDetection(unittest.TestCase):
    def test_money_assigned_float_literal(self) -> None:
        f = scan("price = 19.99\n")
        self.assertEqual(len(f), 1)
        self.assertEqual(f[0].kind, "assignment")
        self.assertEqual(f[0].name, "price")

    def test_float_arithmetic_on_money(self) -> None:
        self.assertIn("arithmetic", kinds("subtotal = subtotal + qty * 0.1\n"))

    def test_annotated_float_money(self) -> None:
        self.assertIn("assignment", kinds("balance: float = 0.0\n"))

    def test_float_call_on_money(self) -> None:
        self.assertIn("float_call", kinds("amount = float(raw_amount)\n"))

    def test_round_on_money_is_a_smell(self) -> None:
        f = scan("x = round(total, 2)\n")
        self.assertIn("rounding", {x.kind for x in f})
        self.assertTrue(any("hides the float error" in x.why for x in f))

    def test_various_money_names(self) -> None:
        for name in ("price", "total_cost", "tax_amount", "salary",
                     "refund", "account_balance", "usd_value"):
            with self.subTest(name=name):
                self.assertTrue(scan(f"{name} = 1.5\n"), f"missed {name}")

    def test_reports_line_numbers(self) -> None:
        f = scan("x = 1\nprice = 2.5\ny = 3\n")
        self.assertEqual(f[0].line, 2)


class TestFalsePositives(unittest.TestCase):
    """Legitimate float usage must stay silent."""

    def test_ml_and_science_floats_are_silent(self) -> None:
        src = """
            learning_rate = 0.001
            latitude = 37.7749
            temperature = 98.6
            threshold = 0.5
            loss = 0.0
            probability = 0.95
        """
        self.assertEqual(scan(src), [])

    def test_ratio_and_rate_names_are_silent(self) -> None:
        # 'rate'/'ratio' override money even next to it: tax_rate is a ratio.
        self.assertEqual(scan("tax_rate = 0.08\n"), [])
        self.assertEqual(scan("discount_ratio = 0.1\n"), [])

    def test_decimal_money_is_silent(self) -> None:
        src = """
            from decimal import Decimal
            price = Decimal("19.99")
            total = Decimal(str(qty)) * price
        """
        self.assertEqual(scan(src), [])

    def test_integer_cents_is_silent(self) -> None:
        src = """
            total_cents = 1999
            def add(a_cents, b_cents):
                return a_cents + b_cents
        """
        self.assertEqual(scan(src), [])

    def test_non_money_float_arithmetic_is_silent(self) -> None:
        self.assertEqual(scan("area = width * 3.14\n"), [])

    def test_money_with_integer_is_silent(self) -> None:
        # Integer money is fine; only floats are the bug.
        self.assertEqual(scan("price = 20\n"), [])


class TestCommandLine(unittest.TestCase):
    def _run(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run([sys.executable, str(SCRIPT), *args],
                              capture_output=True, text=True, timeout=60)

    def test_exit_1_when_found(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "b.py"
            p.write_text("price = 9.99\n")
            self.assertEqual(self._run(str(p)).returncode, 1)

    def test_exit_0_when_clean(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "b.py"
            p.write_text("ratio = 0.5\n")
            result = self._run(str(p))
            self.assertEqual(result.returncode, 0)
            self.assertIn("No money-in-float", result.stdout)

    def test_all_recurses(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "a.py").write_text("price = 1.5\n")
            (Path(tmp) / "b.py").write_text("cost = 2.5\n")
            result = self._run("--all", tmp)
            self.assertIn("2 place(s)", result.stdout)

    def test_json_is_valid(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "b.py"
            p.write_text("price = 9.99\n")
            payload = json.loads(self._run("--json", str(p)).stdout)
            self.assertEqual(payload[0]["findings"][0]["name"], "price")

    def test_syntax_error_file_does_not_crash(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "bad.py"
            p.write_text("def (:\n")
            self.assertEqual(self._run(str(p)).returncode, 0)


if __name__ == "__main__":
    unittest.main()
