"""Checks on the cases themselves, so a typo in a case can't look like a tool bug."""

import unittest

from llm_cost_check import export_cases
from llm_cost_check.cases import CASES, Charge, Case, expected_cost


def billable_tokens(case: Case) -> int:
    """Every token the provider's usage block says it billed, by its own rules."""
    u = case.usage
    if case.provider == "openai":  # cached tokens are inside prompt_tokens, reasoning inside completion_tokens
        return u["prompt_tokens"] + u["completion_tokens"]
    if case.provider == "anthropic":  # input_tokens excludes cache reads and writes
        return (
            u["input_tokens"]
            + u.get("cache_read_input_tokens", 0)
            + u.get("cache_creation_input_tokens", 0)
            + u["output_tokens"]
        )
    if case.provider == "gemini":  # cached tokens are inside promptTokenCount, thoughts are not inside candidates
        return (
            u["promptTokenCount"]
            + u.get("toolUsePromptTokenCount", 0)
            + u.get("candidatesTokenCount", 0)
            + u.get("thoughtsTokenCount", 0)
        )
    raise ValueError(case.provider)


class CaseTests(unittest.TestCase):
    def test_ids_are_unique(self):
        ids = [c.id for c in CASES]
        self.assertEqual(len(ids), len(set(ids)))

    def test_each_bill_covers_every_token_exactly_once(self):
        for case in CASES:
            with self.subTest(case=case.id):
                self.assertEqual(sum(c.tokens for c in case.bill), billable_tokens(case))

    def test_usage_totals_agree_with_the_parts(self):
        for case in CASES:
            total = case.usage.get("total_tokens", case.usage.get("totalTokenCount"))
            if total is not None:
                with self.subTest(case=case.id):
                    self.assertEqual(total, billable_tokens(case))

    def test_long_context_cases_are_over_the_threshold_and_others_are_not(self):
        thresholds = {"gpt-6.1-sol": 272_000, "claude-haiku-5-5": 100_000, "gemini-3.1-pro-preview": 200_000}
        for case in CASES:
            limit = thresholds.get(case.model)
            if limit is None:
                continue
            with self.subTest(case=case.id):
                self.assertEqual(case.prompt_length > limit, "long-context" in case.tags)
                self.assertEqual(case.prompt_length > limit, any(c.price.endswith("@long") for c in case.bill))

    def test_expected_cost_arithmetic(self):
        case = Case(
            id="x", provider="anthropic", model="m", title="", usage={}, prompt_length=0, source="",
            bill=[Charge(200, "input"), Charge(9000, "input", 2.0), Charge(300, "output")],
        )
        self.assertAlmostEqual(expected_cost(case, {"input": 2e-6, "output": 1e-5}), 0.0394)

    def test_unknown_price_is_an_error_not_a_guess(self):
        with self.assertRaises(KeyError):
            expected_cost(CASES[0], {"input": 1e-6})

    def test_cases_json_is_up_to_date(self):
        # Run `python -m llm_cost_check.export_cases` after editing a case.
        self.assertEqual(export_cases.PATH.read_text(encoding="utf-8"), export_cases.render())


if __name__ == "__main__":
    unittest.main()
