# cents

Find every place money is being computed in floating point.

Part of the **evidence** plugin by LKC.

## Install

Either the whole **evidence** plugin, which is all seven skills:

```
/plugin marketplace add lkc-studio/claude-plugins
/plugin install evidence@lkc-plugins
```

Or this skill on its own:

```bash
git clone https://github.com/lkc-studio/claude-skill-cents.git ~/.claude/skills/cents
```

Then start a new session and ask something like *"check my billing code for float bugs."*

## The bug

```python
>>> 0.1 + 0.2
0.30000000000000004
```

A binary float cannot represent most decimal fractions. Every arithmetic step on
money loses a sliver; across enough transactions the books stop balancing, and
nobody notices until an audit. The fix is old news — `Decimal`, or integer cents
— so the hard part is not fixing it, it is finding **every** place it was done.

## Why "scan for floats" does not work

`float` is not wrong. It is wrong *for money*. A ratio, a coordinate, an ML
weight all belong in float. Flag every float and you bury the real bugs in a
scientific codebase, and the tool gets switched off.

So `cents` never flags a float alone. It flags a float that meets a **money
name** — same idea as the rest of this plugin: the construct is only a bug in
context.

```
$ cents.py billing.py
  billing.py:1  [assignment]  (price)
      price = 19.99
      -> money assigned a float value -- use Decimal or integer cents
  billing.py:6  [arithmetic]  (subtotal)
      subtotal = subtotal + item.price * 0.1
      -> float arithmetic on money -- rounding error compounds
  billing.py:8  [rounding]  (total)
      return round(total, 2)
      -> round() on money hides the float error rather than fixing it

  3 place(s) where money meets float.
```

Run against the same file's `learning_rate = 0.001`, `latitude = 37.77`, or
`tax_rate = 0.08` (a rate is a ratio), and it stays silent. Run against money
already done with `Decimal` or integer cents, and it stays silent.

## The finding people get wrong

`round(total, 2)` is the most common non-fix in billing code. It looks like the
solution and is flagged as `rounding`, because it rounds a value that is *still a
float* — every step before it already lost precision, and the next calculation
reintroduces it. The fix is the representation, not a round at the end.

## Usage

```bash
cents.py billing.py            # one file
cents.py --all src/            # a whole tree
cents.py --json payments.py    # machine-readable
```

Exit 1 when money-in-float is found, 0 when clean — so it works as a CI check.
AST-based, standard library only.

## What it cannot see

Static naming analysis has a ceiling. It will miss money whose variable is not
named like money, floats arriving already-typed from a database or JSON, and
money math inside libraries you call. A clean report means "no money-named float
here," never "this handles money correctly." Read the calculation paths too.

`references/money.md` covers the fix in depth — Decimal vs integer cents,
division and rounding modes, currency scale, database and JSON boundaries, and
the percentage/interest cases the scanner flags but cannot decide for you.

## Tests

```bash
python3 -m unittest discover -s tests -v
```

18 tests, standard library only. Detection and false-positive cases carry equal
weight — half the suite proves it stays quiet on legitimate scientific floats.
