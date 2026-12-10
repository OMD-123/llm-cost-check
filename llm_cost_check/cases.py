"""Test cases: one provider response each, and how that provider bills it.

Each case is the usage block a provider really sends back, in that provider's
own format. `bill` lists what the provider charges for it, as
(token count, price) pairs, where the price is named by the tool's own price
table ("input", "output", "cache_read", "cache_write") times a multiplier the
provider documents. So a tool is only judged on its arithmetic and its billing
rules, never on whether its price list is up to date.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

ANTHROPIC_CACHING = "https://docs.anthropic.com/en/docs/about-claude/pricing (prompt caching multipliers)"
ANTHROPIC_LONG_CONTEXT = "https://docs.anthropic.com/en/docs/about-claude/pricing (Claude Haiku 5.5 long context)"
OPENAI_USAGE = "https://platform.openai.com/docs/api-reference/chat/object (prompt_tokens includes cached_tokens; completion_tokens includes reasoning_tokens)"
GEMINI_USAGE = "https://ai.google.dev/api/generate-content#UsageMetadata (promptTokenCount includes cachedContentTokenCount; thoughtsTokenCount is separate from candidatesTokenCount)"
GEMINI_PRICING = "https://ai.google.dev/gemini-api/docs/pricing (output price includes thinking tokens; higher price for prompts over 200k)"


@dataclass(frozen=True)
class Charge:
    tokens: int
    price: str  # token type in the tool's price table
    multiplier: float = 1.0  # documented multiple of that price, e.g. 2.0 for a 1-hour cache write


@dataclass(frozen=True)
class Case:
    id: str
    provider: str  # openai | anthropic | gemini
    model: str
    title: str
    usage: dict[str, Any]  # the usage block, exactly as the provider's API returns it
    bill: list[Charge]
    # The prompt length the provider uses to pick long-context prices, if it has them.
    prompt_length: int
    source: str
    tags: list[str] = field(default_factory=list)


CASES: list[Case] = [
    # ---------------- OpenAI (Chat Completions) ----------------
    Case(
        id="openai-basic",
        provider="openai",
        model="gpt-6.1-sol",
        title="Plain request",
        usage={"prompt_tokens": 1000, "completion_tokens": 500, "total_tokens": 1500},
        bill=[Charge(1000, "input"), Charge(500, "output")],
        prompt_length=1000,
        source=OPENAI_USAGE,
    ),
    Case(
        id="openai-cached",
        provider="openai",
        model="gpt-6.1-sol",
        title="Prompt cache hit (cached tokens are inside prompt_tokens)",
        usage={
            "prompt_tokens": 10000,
            "completion_tokens": 200,
            "total_tokens": 10200,
            "prompt_tokens_details": {"cached_tokens": 8000},
        },
        bill=[Charge(2000, "input"), Charge(8000, "cache_read"), Charge(200, "output")],
        prompt_length=10000,
        source=OPENAI_USAGE,
        tags=["caching"],
    ),
    Case(
        id="openai-reasoning",
        provider="openai",
        model="gpt-6.1-sol",
        title="Reasoning tokens (inside completion_tokens)",
        usage={
            "prompt_tokens": 1000,
            "completion_tokens": 3000,
            "total_tokens": 4000,
            "completion_tokens_details": {"reasoning_tokens": 2500},
        },
        bill=[Charge(1000, "input"), Charge(3000, "output")],
        prompt_length=1000,
        source=OPENAI_USAGE,
        tags=["reasoning"],
    ),
    Case(
        id="openai-long-context",
        provider="openai",
        model="gpt-6.1-sol",
        title="Long prompt over the 272k price threshold",
        usage={"prompt_tokens": 300000, "completion_tokens": 1000, "total_tokens": 301000},
        bill=[Charge(300000, "input@long"), Charge(1000, "output@long")],
        prompt_length=300000,
        source="OpenAI pricing: higher rates for prompts over 272k tokens",
        tags=["long-context"],
    ),
    # ---------------- Anthropic (Messages) ----------------
    Case(
        id="anthropic-basic",
        provider="anthropic",
        model="claude-sonnet-5-5",
        title="Plain request",
        usage={"input_tokens": 1000, "output_tokens": 500},
        bill=[Charge(1000, "input"), Charge(500, "output")],
        prompt_length=1000,
        source=ANTHROPIC_CACHING,
    ),
    Case(
        id="anthropic-cache-read",
        provider="anthropic",
        model="claude-sonnet-5-5",
        title="Cache hit (input_tokens excludes cached tokens)",
        usage={"input_tokens": 200, "cache_read_input_tokens": 9000, "cache_creation_input_tokens": 0, "output_tokens": 300},
        bill=[Charge(200, "input"), Charge(9000, "cache_read"), Charge(300, "output")],
        prompt_length=9200,
        source=ANTHROPIC_CACHING,
        tags=["caching"],
    ),
    Case(
        id="anthropic-cache-write-5m",
        provider="anthropic",
        model="claude-sonnet-5-5",
        title="5-minute cache write (1.25x input)",
        usage={
            "input_tokens": 200,
            "cache_creation_input_tokens": 9000,
            "cache_read_input_tokens": 0,
            "cache_creation": {"ephemeral_5m_input_tokens": 9000, "ephemeral_1h_input_tokens": 0},
            "output_tokens": 300,
        },
        bill=[Charge(200, "input"), Charge(9000, "input", 1.25), Charge(300, "output")],
        prompt_length=9200,
        source=ANTHROPIC_CACHING,
        tags=["caching"],
    ),
    Case(
        id="anthropic-cache-write-1h",
        provider="anthropic",
        model="claude-sonnet-5-5",
        title="1-hour cache write (2x input)",
        usage={
            "input_tokens": 200,
            "cache_creation_input_tokens": 9000,
            "cache_read_input_tokens": 0,
            "cache_creation": {"ephemeral_5m_input_tokens": 0, "ephemeral_1h_input_tokens": 9000},
            "output_tokens": 300,
        },
        bill=[Charge(200, "input"), Charge(9000, "input", 2.0), Charge(300, "output")],
        prompt_length=9200,
        source=ANTHROPIC_CACHING,
        tags=["caching"],
    ),
    Case(
        id="anthropic-long-context-cached",
        provider="anthropic",
        model="claude-haiku-5-5",
        title="Over 100k only when cache reads are counted",
        usage={"input_tokens": 50000, "cache_read_input_tokens": 60000, "cache_creation_input_tokens": 0, "output_tokens": 1000},
        bill=[Charge(50000, "input@long"), Charge(60000, "cache_read@long"), Charge(1000, "output@long")],
        prompt_length=110000,
        source=ANTHROPIC_LONG_CONTEXT,
        tags=["caching", "long-context"],
    ),
    # ---------------- Gemini (generateContent) ----------------
    Case(
        id="gemini-basic",
        provider="gemini",
        model="gemini-3.5-flash",
        title="Plain request",
        usage={"promptTokenCount": 1000, "candidatesTokenCount": 500, "totalTokenCount": 1500},
        bill=[Charge(1000, "input"), Charge(500, "output")],
        prompt_length=1000,
        source=GEMINI_USAGE,
    ),
    Case(
        id="gemini-thinking",
        provider="gemini",
        model="gemini-3.5-flash",
        title="Thinking tokens (reported apart from the answer)",
        usage={"promptTokenCount": 1000, "candidatesTokenCount": 400, "thoughtsTokenCount": 1600, "totalTokenCount": 3000},
        bill=[Charge(1000, "input"), Charge(2000, "output")],
        prompt_length=1000,
        source=GEMINI_PRICING,
        tags=["reasoning"],
    ),
    Case(
        id="gemini-pro-thinking",
        provider="gemini",
        model="gemini-3.1-pro-preview",
        title="Thinking tokens on a Pro model (reported apart from the answer)",
        usage={"promptTokenCount": 2000, "candidatesTokenCount": 300, "thoughtsTokenCount": 1200, "totalTokenCount": 3500},
        bill=[Charge(2000, "input"), Charge(1500, "output")],
        prompt_length=2000,
        source=GEMINI_PRICING,
        tags=["reasoning"],
    ),
    Case(
        id="gemini-cached",
        provider="gemini",
        model="gemini-3.5-flash",
        title="Context cache hit (cached tokens are inside promptTokenCount)",
        usage={"promptTokenCount": 10000, "cachedContentTokenCount": 8000, "candidatesTokenCount": 200, "totalTokenCount": 10200},
        bill=[Charge(2000, "input"), Charge(8000, "cache_read"), Charge(200, "output")],
        prompt_length=10000,
        source=GEMINI_USAGE,
        tags=["caching"],
    ),
    Case(
        id="gemini-long-context",
        provider="gemini",
        model="gemini-3.1-pro-preview",
        title="Long prompt over the 200k price threshold",
        usage={"promptTokenCount": 250000, "candidatesTokenCount": 1000, "totalTokenCount": 251000},
        bill=[Charge(250000, "input@long"), Charge(1000, "output@long")],
        prompt_length=250000,
        source=GEMINI_PRICING,
        tags=["long-context"],
    ),
]


def expected_cost(case: Case, prices: dict[str, float]) -> float:
    """What the provider bills, using the tool's own unit prices.

    `prices` maps a token type to the tool's price per token. Long-context
    prices are under "<type>@long". A missing type is an error, so a case is
    never silently scored against a made-up price.
    """
    return sum(c.tokens * prices[c.price] * c.multiplier for c in case.bill)
