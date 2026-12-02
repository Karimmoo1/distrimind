"""Advisory pricing service that combines deterministic pricing rules."""

from __future__ import annotations

from typing import Iterable

from .rules import (
    calculate_profit_margin,
    evaluate_bundle,
    minimum_selling_price,
    recommend_overstock,
    validate_discount,
)


def recommend_pricing(
    product_data: dict,
    inventory_data: dict | None = None,
    promotion_context: dict | None = None,
) -> dict:
    """Return deterministic, advisory pricing recommendations.

    All returned recommendations require human approval and never execute a
    price or promotion change.
    """
    if not isinstance(product_data, dict):
        raise ValueError("product_data must be a dictionary")

    required = ("unit_cost", "minimum_margin")
    missing = [name for name in required if product_data.get(name) is None]
    if missing:
        return {
            "status": "incomplete",
            "errors": [f"{name} is required" for name in missing],
            "recommendations": [],
            "requires_human_approval": True,
        }

    unit_cost = product_data["unit_cost"]
    minimum_margin = product_data["minimum_margin"]
    floor = minimum_selling_price(unit_cost, minimum_margin)
    result = {
        "status": "calculated",
        "minimum_selling_price": floor,
        "minimum_margin": minimum_margin,
        "recommendations": [],
        "promotion_opportunities": [],
        "requires_human_approval": True,
    }

    selling_price = product_data.get("selling_price")
    if selling_price is not None:
        try:
            result["current_selling_price"] = float(selling_price)
            result["current_margin"] = calculate_profit_margin(selling_price, unit_cost)
        except (TypeError, ValueError) as exc:
            result["status"] = "invalid"
            result.setdefault("errors", []).append(str(exc))

    promotion_context = promotion_context or {}
    proposed_discount = promotion_context.get("discount_percent")
    if proposed_discount is not None:
        try:
            discount_result = validate_discount(
                selling_price if selling_price is not None else floor,
                unit_cost,
                proposed_discount,
                minimum_margin,
            )
            result["discount_evaluation"] = discount_result
            if discount_result["accepted"]:
                result["recommendations"].append(
                    "A discount may be approved if it remains below the minimum-margin constraint."
                )
            else:
                result["recommendations"].append(discount_result["explanation"])
        except (TypeError, ValueError) as exc:
            result["status"] = "invalid"
            result.setdefault("errors", []).append(str(exc))

    overstock = recommend_overstock(inventory_data, unit_cost, minimum_margin)
    result["promotion_opportunities"].append(overstock)
    if overstock["recommended"]:
        result["recommendations"].append(
            "Consider an overstock promotion; it still requires human approval."
        )

    bundle_items = promotion_context.get("bundle_items")
    if isinstance(bundle_items, list) and bundle_items:
        try:
            bundle = evaluate_bundle(
                bundle_items,
                bundle_discount_percent=promotion_context.get("bundle_discount_percent", 0),
            )
            result["bundle_evaluation"] = bundle
            result["recommendations"].append(
                "Bundle calculation is advisory and requires human approval."
            )
        except (TypeError, ValueError) as exc:
            result["status"] = "invalid"
            result.setdefault("errors", []).append(str(exc))

    return result
