#!/usr/bin/env python3
"""cents: find money that is being computed in floating point.

`0.1 + 0.2 != 0.3`. A binary float cannot represent most decimal fractions, so
every time money touches a `float` the error compounds -- a cent here, a cent
there, and the books do not balance. The fix is old and boring: use `Decimal`,
or store integer minor units (cents). The hard part is not the fix, it is
finding every place the mistake was made across a codebase.

The trap is that `float` is not wrong -- it is wrong *for money*. A ratio, a
coordinate, a temperature, an ML weight all belong in float. So this never flags
"all floats"; it flags a float that meets a money name. Same shape as gatekeeper:
the same construct means opposite things depending on context.

    a float literal or float() near a money name   -> reported
    a float with no money context                  -> silent
    Decimal, or integer cents                      -> silent (correct already)

Usage:
    cents.py path/to/file.py
    cents.py --all src/
    cents.py --json billing.py
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from collections.abc import Sequence
from dataclasses import dataclass, asdict, field
from pathlib import Path

# Names that mean money. A float sitting next to one of these is the finding.
MONEY = re.compile(
    r"(?:^|_)(?:"
    r"price|prices|amount|amounts|total|totals|subtotal|cost|costs|"
    r"balance|balances|salary|wage|wages|fee|fees|charge|charges|"
    r"tax|taxes|discount|discounts|refund|refunds|payment|payout|"
    r"invoice|invoices|revenue|profit|margin|budget|deposit|withdrawal|"
    r"currency|money|cash|usd|eur|gbp|dollar|dollars|cent|cents|"
    r"gross|net|due|paid|owing|credit|debit"
    r")(?:$|_|s$)",
    re.IGNORECASE,
)

# Names that make a nearby float legitimate -- suppress the money reading.
NON_MONEY = re.compile(
    r"(?:^|_)(?:"
    r"rate|ratio|percent|percentage|pct|factor|weight|weights|score|scores|"
    r"lat|lon|latitude|longitude|coord|coordinate|angle|radius|"
    r"temperature|temp|celsius|speed|velocity|distance|probability|prob|"
    r"threshold|alpha|beta|gamma|learning|gradient|loss|accuracy"
    r")(?:$|_|s$)",
    re.IGNORECASE,
)

TEXT_SUFFIXES = {".py"}
MAX_BYTES = 2_000_000


@dataclass
class Finding:
    file: str
    line: int
    name: str
    kind: str      # "assignment", "arithmetic", "float_call", "rounding"
    excerpt: str
    why: str


@dataclass
class Report:
    file: str
    findings: list[Finding] = field(default_factory=list)


def _names_in(node: ast.AST) -> list[str]:
    """Every identifier and attribute label reachable from a node."""
    names: list[str] = []
    for child in ast.walk(node):
        if isinstance(child, ast.Name):
            names.append(child.id)
        elif isinstance(child, ast.Attribute):
            names.append(child.attr)
        elif isinstance(child, ast.arg):
            names.append(child.arg)
    return names


def _is_money(names: Sequence[str]) -> str | None:
    """Return the first money-ish name that is not overridden by a non-money one."""
    for name in names:
        if MONEY.search(name) and not NON_MONEY.search(name):
            return name
    return None


def _has_float(node: ast.AST) -> bool:
    for child in ast.walk(node):
        if isinstance(child, ast.Constant) and isinstance(child.value, float):
            return True
        if (
            isinstance(child, ast.Call)
            and isinstance(child.func, ast.Name)
            and child.func.id == "float"
        ):
            return True
    return False


class Collector(ast.NodeVisitor):
    """Walk a module, remembering the enclosing target names for context."""

    def __init__(self, source_lines: list[str], path: str) -> None:
        self.lines = source_lines
        self.path = path
        self.findings: list[Finding] = []

    def _excerpt(self, node: ast.AST) -> str:
        line = getattr(node, "lineno", 0)
        text = self.lines[line - 1].strip() if 0 < line <= len(self.lines) else ""
        return text[:117] + "..." if len(text) > 120 else text

    def _add(self, node: ast.AST, name: str, kind: str, why: str) -> None:
        self.findings.append(
            Finding(self.path, getattr(node, "lineno", 0), name, kind,
                    self._excerpt(node), why)
        )

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        # x: float = ...  where x is a money name, or annotated float on money
        target_names = _names_in(node.target)
        money = _is_money(target_names)
        annotated_float = (
            isinstance(node.annotation, ast.Name) and node.annotation.id == "float"
        )
        if money and (annotated_float or (node.value and _has_float(node.value))):
            self._add(node, money, "assignment",
                      "money declared as float -- use Decimal or integer cents")
        self.generic_visit(node)

    def visit_Assign(self, node: ast.Assign) -> None:
        target_names = [n for t in node.targets for n in _names_in(t)]
        money = _is_money(target_names)
        if money and _has_float(node.value):
            self._add(node, money, "assignment",
                      "money assigned a float value -- use Decimal or integer cents")
        self.generic_visit(node)

    def visit_BinOp(self, node: ast.BinOp) -> None:
        # money_name * 0.1  or  price / 100.0  -- float arithmetic on money
        names = _names_in(node)
        money = _is_money(names)
        if money and _has_float(node):
            self._add(node, money, "arithmetic",
                      "float arithmetic on money -- rounding error compounds")
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:
        # round(money, 2) is a smell: it hides the float error, does not fix it.
        if (
            isinstance(node.func, ast.Name)
            and node.func.id == "round"
            and node.args
        ):
            names = _names_in(node.args[0])
            money = _is_money(names)
            if money:
                self._add(node, money, "rounding",
                          "round() on money hides the float error rather than "
                          "fixing it -- the value is still a float")
        # float(price_str) -- explicit conversion of money to float
        elif (
            isinstance(node.func, ast.Name)
            and node.func.id == "float"
            and node.args
        ):
            names = _names_in(node.args[0])
            money = _is_money(names)
            if money:
                self._add(node, money, "float_call",
                          "money parsed into float -- parse with Decimal instead")
        self.generic_visit(node)


def scan_source(source: str, path: str) -> Report:
    report = Report(file=path)
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return report
    collector = Collector(source.splitlines(), path)
    collector.visit(tree)
    # De-dupe: a nested BinOp can report the same line twice.
    seen: set[tuple[int, str]] = set()
    for finding in collector.findings:
        key = (finding.line, finding.kind)
        if key not in seen:
            seen.add(key)
            report.findings.append(finding)
    report.findings.sort(key=lambda f: f.line)
    return report


def iter_targets(path: Path, recurse: bool) -> list[Path]:
    if path.is_file():
        return [path]
    if recurse:
        return sorted(
            p for p in path.rglob("*.py")
            if p.is_file() and ".git" not in p.parts and p.stat().st_size <= MAX_BYTES
        )
    return []


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="cents.py", description="Find money computed in floating point."
    )
    parser.add_argument("path", type=Path)
    parser.add_argument("--all", action="store_true",
                        help="recurse into a directory of .py files")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    targets = iter_targets(args.path, args.all)
    if not targets:
        raise SystemExit(f"cents: nothing to scan at {args.path}")

    reports = [scan_source(t.read_text(errors="replace"), str(t)) for t in targets]
    total = sum(len(r.findings) for r in reports)

    if args.json:
        print(json.dumps(
            [{"file": r.file, "findings": [asdict(f) for f in r.findings]}
             for r in reports if r.findings], indent=2))
        return 1 if total else 0

    for report in reports:
        for f in report.findings:
            print(f"  {f.file}:{f.line}  [{f.kind}]  ({f.name})")
            print(f"      {f.excerpt}")
            print(f"      -> {f.why}")
    if total:
        print(f"\n  {total} place(s) where money meets float.")
        print("  Money belongs in Decimal or integer minor units (cents), never binary float.")
    else:
        print("  No money-in-float found.")
    return 1 if total else 0


if __name__ == "__main__":
    raise SystemExit(main())
