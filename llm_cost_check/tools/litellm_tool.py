"""LiteLLM: the cost it attaches to a response (what its proxy logs as spend)."""

from __future__ import annotations

import os
import re
from importlib.metadata import version

# Use the price map shipped with this version, not one downloaded at import time.
os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")

import litellm  # noqa: E402

from ..cases import Case  # noqa: E402

PREFIX = {"openai": "openai", "anthropic": "anthropic", "gemini": "gemini"}


class LiteLLM:
    name = "LiteLLM"

    def version(self) -> str:
        return version("litellm")

    def _key(self, case: Case) -> str:
        return f"gemini/{case.model}" if case.provider == "gemini" else case.model

    def prices(self, case: Case) -> dict[str, float]:
        entry = litellm.model_cost[self._key(case)]
        names = {
            "input": "input_cost_per_token",
            "output": "output_cost_per_token",
            "cache_read": "cache_read_input_token_cost",
            "cache_write": "cache_creation_input_token_cost",
        }
        prices: dict[str, float] = {}
        for kind, key in names.items():
            if key not in entry:
                continue
            prices[kind] = entry[key]
            # Long-prompt price, e.g. input_cost_per_token_above_200k_tokens (no batch/flex suffix).
            long = [v for k, v in entry.items() if re.fullmatch(rf"{key}_above_\d+k_tokens", k)]
            if long:  # only a real long-prompt price, never a stand-in
                prices[f"{kind}@long"] = long[0]
        return prices

    def costs(self, cases: list[Case], mock_url: str) -> dict[str, float | None]:
        found: dict[str, float | None] = {}
        for case in cases:
            base = f"{mock_url}/case/{case.id}"
            api_base = f"{base}/v1" if case.provider == "openai" else base
            response = litellm.completion(
                model=f"{PREFIX[case.provider]}/{case.model}",
                messages=[{"role": "user", "content": "hi"}],
                api_base=api_base,
                api_key="test",
                max_tokens=64,
                num_retries=0,
            )
            found[case.id] = response._hidden_params.get("response_cost")
        return found
