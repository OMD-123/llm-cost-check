"""genai-prices (Pydantic): read usage from the raw response body, then price it."""

from __future__ import annotations

from importlib.metadata import version

import httpx
from genai_prices import calc_price, extract_usage

from ..cases import Case

PROVIDER_ID = {"openai": "openai", "anthropic": "anthropic", "gemini": "google"}
API_FLAVOR = {"openai": "chat", "anthropic": "default", "gemini": "default"}
PATH = {
    "openai": "/v1/chat/completions",
    "anthropic": "/v1/messages",
    "gemini": "/v1beta/models/{model}:generateContent",
}


class GenAIPrices:
    name = "genai-prices"

    def version(self) -> str:
        return version("genai-prices")

    def prices(self, case: Case) -> dict[str, float]:
        model_price = calc_price(_one_token(), case.model, provider_id=PROVIDER_ID[case.provider]).model_price
        names = {"input": "input_mtok", "output": "output_mtok", "cache_read": "cache_read_mtok", "cache_write": "cache_write_mtok"}
        prices: dict[str, float] = {}
        for kind, attr in names.items():
            value = getattr(model_price, attr, None)
            if value is None:
                continue
            base = getattr(value, "base", value)
            tiers = getattr(value, "tiers", None) or []
            prices[kind] = float(base) / 1_000_000
            if tiers:  # only a real long-prompt price, never a stand-in
                prices[f"{kind}@long"] = float(tiers[-1].price) / 1_000_000
        return prices

    def costs(self, cases: list[Case], mock_url: str) -> dict[str, float | None]:
        found: dict[str, float | None] = {}
        for case in cases:
            # The same response body the SDKs get, fetched from the local mock.
            body = httpx.post(f"{mock_url}/case/{case.id}{PATH[case.provider].format(model=case.model)}", json={}).json()
            extracted = extract_usage(body, provider_id=PROVIDER_ID[case.provider], api_flavor=API_FLAVOR[case.provider])
            model = getattr(extracted.model, "id", None) or case.model
            found[case.id] = float(calc_price(extracted.usage, model, provider_id=PROVIDER_ID[case.provider]).total_price)
        return found


def _one_token():
    from genai_prices import Usage

    return Usage(input_tokens=1, output_tokens=1)
