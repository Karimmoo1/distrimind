"""Deterministic pricing, discount, promotion, and bundle rules."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Iterable


MONEY_QUANTUM = Decimal("0.01")
PERCENT_QUANTUM = Decimal("0.0001")


def _decimal(value: object, name: str) -> Decimal:
    if value is None:
        raise ValueError(f"{name} is required")
    if isinstance(value, bool):
        raise ValueError(f"{name} must be numeric")
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"{name} must be numeric") from exc
    if not number.is_finite():
        raise ValueError(f"{name} must be finite")
    return number


def _money(value: Decimal) -> float:
    return float(value.quantize(MONEY_QUANTUM, rounding=ROUND_HALF_UP))


def minimum_selling_price(unit_cost: object, minimum_margin: object) -> float:
    """Calculate unit cost divided by (1 - minimum margin).

    ``minimum_margin`` may be supplied as a decimal fraction (0.15) or a
    percentage (15). The result is rounded to two decimal places.
    """
    cost = _decimal(unit_cost, "unit_cost")
    margin = _decimal(minimum_margin, "minimum_margin")
    if cost < 0:
        raise ValueError("unit_cost cannot be negative")
    if margin < 0:
        raise ValueError("minimum_margin cannot be negative")
    if margin > 1:
        if margin >= 100:
            raise ValueError("minimum_margin must be less than 100 percent")
        margin = margin / Decimal("100")
    if margin >= 1:
        raise ValueError("minimum_margin must be less than 100 percent")
    return _money(cost / (Decimal("1") - margin))


def calculate_profit_margin(selling_price: object, unit_cost: object) -> float:
    """Calculate profit margin as a decimal fraction, rounded to four places."""
    price = _decimal(selling_price, "selling_price")
    cost = _decimal(unit_cost, "unit_cost")
    if price < 0:
        raise ValueError("selling_price cannot be negative")
    if cost < 0:
        raise ValueError("unit_cost cannot be negative")
    if price == 0:
        return 0.0
    margin = (price - cost) / price
    return float(margin.quantize(PERCENT_QUANTUM, rounding=ROUND_HALF_UP))


def validate_discount(
    selling_price: object,
    unit_cost: object,
    discount_percent: object,
    minimum_margin: object,
) -> dict:
    """Validate a discount deterministically against the minimum margin."""
    price = _decimal(selling_price, "selling_price")
    cost = _decimal(unit_cost, "unit_cost")
    discount = _decimal(discount_percent, "discount_percent")
    margin_input = _decimal(minimum_margin, "minimum_margin")

    if price < 0:
        raise ValueError("selling_price cannot be negative")
    if cost < 0:
        raise ValueError("unit_cost cannot be negative")
    if discount < 0:
        raise ValueError("discount_percent cannot be negative")
    if discount > 100:
        raise ValueError("discount_percent cannot exceed 100")

    if margin_input < 0:
        raise ValueError("minimum_margin cannot be negative")
    if margin_input > 1:
        if margin_input >= 100:
            raise ValueError("minimum_margin must be less than 100 percent")
        margin = margin_input / Decimal("100")
    else:
        margin = margin_input

    discounted_price = price * (Decimal("1") - discount / Decimal("100"))
    discounted_margin = (
        Decimal("0")
        if discounted_price == 0
        else (discounted_price - cost) / discounted_price
    )
    accepted = discounted_margin >= margin
    explanation = (
        "Discount is accepted; resulting margin meets or exceeds the minimum margin."
        if accepted
        else "Discount rejected; resulting margin is below the minimum margin."
    )
    return {
        "accepted": accepted,
        "discount_percent": float(discount),
        "discounted_selling_price": _money(discounted_price),
        "resulting_margin": float(discounted_margin.quantize(PERCENT_QUANTUM, rounding=ROUND_HALF_UP)),
        "minimum_margin": float(margin),
        "explanation": explanation,
        "requires_human_approval": True,
    }


def recommend_overstock(
    inventory_data: dict | None,
    unit_cost: object,
    minimum_margin: object,
) -> dict:
    """Recommend an overstock promotion only when inventory thresholds are available."""
    if inventory_data is None:
        return {
            "opportunity": "overstock",
            "recommended": False,
            "reason": "Inventory data is unavailable.",
            "requires_human_approval": True,
        }

    current = inventory_data.get("current_stock")
    threshold = inventory_data.get("overstock_threshold")
    if current is None or threshold is None:
        return {
            "opportunity": "overstock",
            "recommended": False,
            "reason": "Current stock and overstock threshold are required.",
            "requires_human_approval": True,
        }
    current_stock = _decimal(current, "current_stock")
    overstock_threshold = _decimal(threshold, "overstock_threshold")
    if current_stock < 0 or overstock_threshold < 0:
        raise ValueError("Inventory quantities cannot be negative")
    recommended = current_stock > overstock_threshold
    reason = (
        "Current stock exceeds the supplied overstock threshold."
        if recommended
        else "Current stock does not exceed the supplied overstock threshold."
    )
    return {
        "opportunity": "overstock",
        "recommended": recommended,
        "reason": reason,
        "current_stock": float(current_stock),
        "overstock_threshold": float(overstock_threshold),
        "minimum_selling_price": minimum_selling_price(unit_cost, minimum_margin),
        "requires_human_approval": True,
    }


def evaluate_bundle(
    items: Iterable[dict],
    *,
    bundle_discount_percent: object = 0,
) -> dict:
    """Evaluate a bundle from item costs and selling prices.

    Each item requires ``unit_cost`` and ``selling_price``; duplicate units are
    allowed through an optional ``quantity`` field. No demand or cost estimates
    are invented.
    """
    discount = _decimal(bundle_discount_percent, "bundle_discount_percent")
    if discount < 0 or discount > 100:
        raise ValueError("bundle_discount_percent must be between 0 and 100")

    combined_cost = Decimal("0")
    combined_price = Decimal("0")
    item_count = 0
    for item in items:
        cost = _decimal(item.get("unit_cost"), "unit_cost")
        price = _decimal(item.get("selling_price"), "selling_price")
        quantity = _decimal(item.get("quantity", 1), "quantity")
        if cost < 0 or price < 0:
            raise ValueError("Bundle costs and prices cannot be negative")
        if quantity < 0:
            raise ValueError("Bundle quantities cannot be negative")
        combined_cost += cost * quantity
        combined_price += price * quantity
        item_count += 1

    if item_count == 0:
        raise ValueError("Bundle must contain at least one item")
    discounted_price = combined_price * (Decimal("1") - discount / Decimal("100"))
    margin = Decimal("0") if discounted_price == 0 else (discounted_price - combined_cost) / discounted_price
    return {
        "combined_selling_price": _money(combined_price),
        "bundle_discount_percent": float(discount),
        "discounted_bundle_price": _money(discounted_price),
        "combined_cost": _money(combined_cost),
        "resulting_margin": float(margin.quantize(PERCENT_QUANTUM, rounding=ROUND_HALF_UP)),
        "assumption": "Combined totals use supplied unit costs and selling prices; quantity defaults to 1.",
        "requires_human_approval": True,
    }
