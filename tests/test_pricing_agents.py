import unittest

from app.agents.pricing.rules import (
    evaluate_bundle,
    minimum_selling_price,
    recommend_overstock,
    validate_discount,
)
from app.agents.pricing.service import recommend_pricing


class PricingRuleTests(unittest.TestCase):
    def test_minimum_selling_price(self):
        self.assertEqual(minimum_selling_price(80, 0.15), 94.12)

    def test_valid_discount(self):
        result = validate_discount(100, 80, 5, 0.15)
        self.assertTrue(result["accepted"])
        self.assertEqual(result["discounted_selling_price"], 95.0)

    def test_discount_rejected_below_minimum_margin(self):
        result = validate_discount(100, 80, 30, 0.15)
        self.assertFalse(result["accepted"])
        self.assertIn("rejected", result["explanation"].lower())

    def test_invalid_margin_values(self):
        for margin in (-0.1, 1, 100, 101):
            with self.subTest(margin=margin):
                with self.assertRaises(ValueError):
                    minimum_selling_price(80, margin)

    def test_negative_cost_and_price_are_rejected(self):
        with self.assertRaises(ValueError):
            minimum_selling_price(-1, 0.15)
        with self.assertRaises(ValueError):
            validate_discount(-1, 80, 10, 0.15)

    def test_missing_inventory_has_explanation(self):
        result = recommend_overstock(None, 80, 0.15)
        self.assertFalse(result["recommended"])
        self.assertIn("unavailable", result["reason"].lower())

    def test_overstock_recommendation(self):
        result = recommend_overstock(
            {"current_stock": 150, "overstock_threshold": 100},
            80,
            0.15,
        )
        self.assertTrue(result["recommended"])

    def test_bundle_calculation(self):
        result = evaluate_bundle(
            [
                {"unit_cost": 20, "selling_price": 30, "quantity": 2},
                {"unit_cost": 10, "selling_price": 15},
            ],
            bundle_discount_percent=10,
        )
        self.assertEqual(result["combined_selling_price"], 75.0)
        self.assertEqual(result["discounted_bundle_price"], 67.5)
        self.assertEqual(result["combined_cost"], 50.0)

    def test_service_requires_human_approval(self):
        result = recommend_pricing(
            {"unit_cost": 80, "minimum_margin": 0.15, "selling_price": 100},
            {"current_stock": 150, "overstock_threshold": 100},
            {"discount_percent": 10},
        )
        self.assertTrue(result["requires_human_approval"])
        self.assertGreaterEqual(len(result["promotion_opportunities"]), 1)

    def test_missing_product_data_is_reported(self):
        result = recommend_pricing({})
        self.assertEqual(result["status"], "incomplete")
        self.assertTrue(result["requires_human_approval"])


if __name__ == "__main__":
    unittest.main()
