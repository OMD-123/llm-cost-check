"""Runs inside Langfuse's own virtualenv (see tools/langfuse_tool.py).

Reads cases as JSON on stdin and calls each through the integration Langfuse's
docs recommend for that provider:

- OpenAI: the drop-in wrapper, langfuse.openai
- Anthropic: opentelemetry-instrumentation-anthropic
- Gemini: openinference-instrumentation-google-genai

Prints {case_id: trace_id}, so the costs can be read back from the server.
"""

from __future__ import annotations

import json
import sys


def main() -> None:
    job = json.load(sys.stdin)

    import anthropic
    from google import genai
    from google.genai import types as genai_types
    from langfuse import get_client
    from langfuse.openai import openai
    from openinference.instrumentation.google_genai import GoogleGenAIInstrumentor
    from opentelemetry.instrumentation.anthropic import AnthropicInstrumentor

    langfuse = get_client()  # reads LANGFUSE_* from the environment
    AnthropicInstrumentor().instrument()
    GoogleGenAIInstrumentor().instrument()

    traces: dict[str, str] = {}
    for case in job["cases"]:
        base = f"{job['mock_url']}/case/{case['id']}"
        with langfuse.start_as_current_observation(name=case["id"]) as span:
            traces[case["id"]] = span.trace_id
            if case["provider"] == "openai":
                openai.OpenAI(api_key="test", base_url=f"{base}/v1", max_retries=0).chat.completions.create(
                    model=case["model"], messages=[{"role": "user", "content": "hi"}]
                )
            elif case["provider"] == "anthropic":
                anthropic.Anthropic(api_key="test", base_url=base, max_retries=0).messages.create(
                    model=case["model"], max_tokens=64, messages=[{"role": "user", "content": "hi"}]
                )
            else:
                client = genai.Client(api_key="test", http_options=genai_types.HttpOptions(base_url=base))
                client.models.generate_content(model=case["model"], contents="hi")
    langfuse.flush()
    langfuse.shutdown()
    print("LLM_COST_CHECK_RESULT " + json.dumps(traces))


if __name__ == "__main__":
    main()
