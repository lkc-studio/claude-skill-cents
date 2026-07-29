# Handling money correctly

The scanner finds money-in-float. This is what to replace it with, and the
decisions that come up once you commit to doing it properly.

## Contents

- [Two correct representations](#two-correct-representations)
- [The Decimal-from-float trap](#the-decimal-from-float-trap)
- [Division and rounding modes](#division-and-rounding-modes)
- [Currency scale](#currency-scale)
- [Storage and serialization](#storage-and-serialization)
- [Percentages, interest, and tax](#percentages-interest-and-tax)
- [Other languages](#other-languages)

## Two correct representations

**Integer minor units.** Store the smallest unit as an int: 1999 for $19.99.
Arithmetic is exact and fast; you cannot reintroduce a float. Best when you own
the whole path and rarely divide.

```python
subtotal_cents = sum(item.price_cents * item.qty for item in cart)   # exact
```

**`Decimal`.** Exact decimal arithmetic with an explicit rounding mode. Best
when you divide, apply percentages, or exchange decimal strings with other
systems.

```python
from decimal import Decimal
subtotal = sum((item.price * item.qty for item in cart), Decimal("0"))
```

Rule of thumb: no division and one currency → integer cents. Division,
percentages, or multi-scale → `Decimal`.

## The Decimal-from-float trap

`Decimal` fixes nothing if you build it from a float — the error is already
baked in before Decimal sees it:

```python
Decimal(19.99)          # Decimal('19.989999999999998...')  -- wrong
Decimal("19.99")        # Decimal('19.99')                  -- right
Decimal(str(x))         # right, when x must come from a float
```

Always construct from a string or an int. This is the single most common way a
"we switched to Decimal" migration stays buggy.

## Division and rounding modes

Division is where money math actually gets decided. Splitting $10 three ways
cannot be exact; you must choose how to round and where the leftover cent goes.

```python
from decimal import Decimal, ROUND_HALF_UP
share = (Decimal("10.00") / 3).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
# 3.33, 3.33, 3.33 -> a cent is unaccounted for
```

Two things to decide explicitly:

- **Rounding mode.** `ROUND_HALF_UP` is the everyday "round half up"; finance
  often mandates `ROUND_HALF_EVEN` (banker's rounding) to avoid bias. Never rely
  on the default.
- **The residual cent.** Allocate the remainder deterministically — largest-
  remainder method, or give it to the first/last party — so the parts always sum
  back to the whole. Test that they do.

## Currency scale

Not every currency has two decimal places. JPY and KRW have zero; BHD and KWD
have three. Hard-coding `quantize(Decimal("0.01"))` is wrong for all of them.

Carry the scale with the currency, from an authority like ISO 4217, and quantize
to that:

```python
places = {"USD": 2, "JPY": 0, "KWD": 3}[currency]
amount.quantize(Decimal(10) ** -places)
```

## Storage and serialization

- **Databases:** use `NUMERIC`/`DECIMAL(precision, scale)`, never `FLOAT` or
  `REAL`. A float column reintroduces the bug the moment you read it back. Most
  ORMs map a Decimal column to Python `Decimal` correctly if the column type is
  right.
- **JSON:** JSON numbers are IEEE floats in most parsers, so a `Decimal`
  serialized as a JSON number silently becomes a float on the other side. Send
  money as a **string** (`"19.99"`) or as an **integer of minor units**
  (`1999`), and agree the convention at the API boundary.
- **Reading back:** parse those strings with `Decimal(...)`, not `float(...)` —
  otherwise the round trip undoes the whole effort.

## Percentages, interest, and tax

The scanner flags `price * 0.08` because the `0.08` is a float touching money,
but the fix is not just "make it Decimal" — it is a modelling choice:

- Keep the **rate** as a `Decimal` (`Decimal("0.08")`), and quantize the
  **result** to the currency scale with an explicit rounding mode.
- Decide the order of operations by the tax rules that apply: round per line
  item, or round the total? They differ by cents and the difference is often
  legally specified.
- For compounding interest, rounding at each period vs at the end produces
  different totals; the contract usually dictates which.

These are the findings to read most carefully — the tool can tell you a float
touches money, but only the domain rules tell you where the rounding belongs.

## Other languages

The trap and the fix are universal; only the type name changes.

| Language | Use | Avoid |
| --- | --- | --- |
| Python | `decimal.Decimal`, int cents | `float` |
| Java / Kotlin | `BigDecimal`, `long` cents | `double`, `float` |
| C# / .NET | `decimal` (built-in, base-10) | `double`, `float` |
| JavaScript | integer cents, `BigInt`, or a decimal library | `Number` for money |
| Go | `int64` cents, a decimal package | `float64` |
| Ruby | `BigDecimal`, `Money` gem | `Float` |
| SQL | `NUMERIC` / `DECIMAL(p, s)` | `FLOAT`, `REAL`, `DOUBLE` |

C#'s `decimal` and SQL `NUMERIC` are base-10 and exact for money out of the box;
most other languages need an explicit type or integer minor units. In every
case, the same rule holds at the boundaries: never let money pass through a
binary float, including in JSON and database columns.
