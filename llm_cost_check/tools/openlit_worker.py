"""Runs inside OpenLIT's own virtualenv (see tools/openlit_tool.py).

Reads cases as JSON on stdin, calls each through the official SDKs with
OpenLIT instrumenting them, and prints {case_id: gen_ai.usage.cost} as JSON.
"""

from __future__ import annotations

import json
import os
import sys

from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

COST_ATTR = "gen_ai.usage.cost"


def main() -> None:
    job = json.load(sys.stdin)
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    trace.set_tracer_provider(provider)  # OpenLIT reuses an existing SDK provider

    import openlit

    openlit.init(
        pricing_json=job["pricing_json"],
        disable_metrics=True,
        disable_events=True,
        capture_message_content=False,
    )

    import anthropic
    import openai
    from google import genai
    from google.genai import types as genai_types

    costs: dict[str, float | None] = {}
    for case in job["cases"]:
        exporter.clear()
        base = f"{job['mock_url']}/case/{case['id']}"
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
        if os.environ.get("LLM_COST_CHECK_DEBUG"):
            for s in exporter.get_finished_spans():
                print(case["id"], s.name, dict(s.attributes or {}), file=sys.stderr)
        found = [s.attributes.get(COST_ATTR) for s in exporter.get_finished_spans() if COST_ATTR in (s.attributes or {})]
        costs[case["id"]] = float(found[-1]) if found else None
    print("LLM_COST_CHECK_RESULT " + json.dumps(costs))


if __name__ == "__main__":
    main()
