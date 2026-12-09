"""Make one call per case with the provider's official SDK, traced by the
official OpenInference instrumentation, exactly as an app would."""

from __future__ import annotations

import anthropic
import openai
from google import genai
from google.genai import types as genai_types
from openinference.instrumentation import using_metadata

from .cases import Case


def call(case: Case, mock_url: str) -> None:
    base = f"{mock_url}/case/{case.id}"
    # Each span carries the case id, so the tool's result can be matched back.
    with using_metadata({"llm_cost_check_case": case.id}):
        if case.provider == "openai":
            client = openai.OpenAI(api_key="test", base_url=f"{base}/v1", max_retries=0)
            client.chat.completions.create(model=case.model, messages=[{"role": "user", "content": "hi"}])
        elif case.provider == "anthropic":
            client = anthropic.Anthropic(api_key="test", base_url=base, max_retries=0)
            client.messages.create(model=case.model, max_tokens=64, messages=[{"role": "user", "content": "hi"}])
        elif case.provider == "gemini":
            client = genai.Client(api_key="test", http_options=genai_types.HttpOptions(base_url=base))
            client.models.generate_content(model=case.model, contents="hi")
        else:
            raise ValueError(f"unknown provider {case.provider}")
