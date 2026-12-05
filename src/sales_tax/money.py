"""Decimal helpers. Every amount in the package is a Decimal; floats are refused."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

CENT = Decimal("0.01")
ZERO = Decimal("0")
HUNDRED = Decimal("100")


def to_decimal(value: object, field: str = "value") -> Decimal:
    """Convert str/int/Decimal to Decimal. Floats are rejected to avoid binary rounding noise."""
    if isinstance(value, Decimal):
        return value
    if isinstance(value, bool):
        raise TypeError(f"{field}: booleans are not amounts")
    if isinstance(value, float):
        raise TypeError(f"{field}: pass amounts as strings, not floats ({value!r})")
    if isinstance(value, int):
        return Decimal(value)
    if isinstance(value, str):
        try:
            return Decimal(value.strip().replace(",", ""))
        except InvalidOperation as exc:
            raise ValueError(f"{field}: not a number: {value!r}") from exc
    raise TypeError(f"{field}: unsupported type {type(value).__name__}")


def round_cents(value: Decimal) -> Decimal:
    """Round half up to whole cents (0.005 -> 0.01, -0.005 -> -0.01)."""
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def money(value: Decimal) -> str:
    return f"{round_cents(value):,.2f}"


def pct(value: Decimal | None, places: int = 1) -> str:
    if value is None:
        return "n/a"
    q = Decimal(1).scaleb(-places)
    return f"{value.quantize(q, rounding=ROUND_HALF_UP)}%"
