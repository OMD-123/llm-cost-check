"""Checks on how Langfuse's price tiers are read, so a misread price can't look like a tool bug."""

import unittest

from llm_cost_check.tools.langfuse_tool import unit_prices

DEFAULT = {
    "isDefault": True,
    "conditions": [],
    "prices": {"input": 2e-6, "output": 1e-5, "input_cached_tokens": 1e-7, "input_cache_read": 1e-7, "input_cache_creation": 2.5e-6},
}
OVER = {"usageDetailPattern": "input", "operator": "gt", "value": 200000}
PRIORITY = {"source": "model_parameters", "key": "service_tier", "operator": "in", "values": ["priority"]}


def tier(conditions, price):
    return {"isDefault": False, "conditions": conditions, "prices": {"input": price, "output": price}}


class LangfusePriceTests(unittest.TestCase):
    def test_default_tier_gives_the_normal_prices(self):
        self.assertEqual(
            unit_prices([DEFAULT]), {"input": 2e-6, "output": 1e-5, "cache_read": 1e-7, "cache_write": 2.5e-6}
        )

    def test_token_threshold_tier_is_the_long_price(self):
        self.assertEqual(unit_prices([DEFAULT, tier([OVER], 4e-6)])["input@long"], 4e-6)

    def test_service_tier_prices_are_ignored(self):
        prices = unit_prices([tier([PRIORITY, OVER], 9e-6), tier([PRIORITY], 8e-6), DEFAULT])
        self.assertEqual(prices["input"], 2e-6)
        self.assertNotIn("input@long", prices)

    def test_two_names_with_different_prices_is_an_error(self):
        bad = {**DEFAULT, "prices": {**DEFAULT["prices"], "input_cache_read": 2e-7}}
        with self.assertRaises(ValueError):
            unit_prices([bad])


if __name__ == "__main__":
    unittest.main()
