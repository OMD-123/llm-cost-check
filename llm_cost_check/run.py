"""Run every case against a tool and report where its cost differs from the bill.

    python -m llm_cost_check.run
"""

from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path

from openinference.instrumentation.anthropic import AnthropicInstrumentor
from openinference.instrumentation.google_genai import GoogleGenAIInstrumentor
from openinference.instrumentation.openai import OpenAIInstrumentor

from . import mock_provider
from .calls import call
from .cases import CASES, expected_cost
from .tools.phoenix import Phoenix

ROOT = Path(__file__).resolve().parent.parent
TOLERANCE = 1e-9  # dollars; anything above is a real difference, not float noise


def main() -> int:
    tool = Phoenix(venv=ROOT / ".tools/phoenix-venv", workdir=ROOT / ".tools/phoenix-run")
    print(f"Starting {tool.__class__.__name__} {tool.version()} ...")
    tool.start()
    try:
        provider = tool.tracer_provider()
        for inst in (OpenAIInstrumentor(), AnthropicInstrumentor(), GoogleGenAIInstrumentor()):
            inst.instrument(tracer_provider=provider)
        server, mock_url = mock_provider.start()
        for case in CASES:
            call(case, mock_url)
        provider.force_flush()
        server.shutdown()
        actual = tool.costs(expected_cases=len(CASES))
    finally:
        tool.stop()

    rows = []
    for case in CASES:
        expected = expected_cost(case, tool.prices(case.model))
        got = actual.get(case.id)
        ok = got is not None and abs(got - expected) <= TOLERANCE
        rows.append(
            {
                "case": case.id,
                "provider": case.provider,
                "model": case.model,
                "title": case.title,
                "expected_usd": round(expected, 10),
                "tool_usd": None if got is None else round(got, 10),
                "difference_pct": None if got is None or not expected else round((got - expected) / expected * 100, 2),
                "pass": ok,
                "source": case.source,
            }
        )

    print()
    print(f"{'case':32} {'expected $':>12} {'Phoenix $':>12} {'diff':>8}  result")
    for r in rows:
        tool_usd = "none" if r["tool_usd"] is None else f"{r['tool_usd']:.6f}"
        diff = "" if r["difference_pct"] is None else f"{r['difference_pct']:+.1f}%"
        print(f"{r['case']:32} {r['expected_usd']:>12.6f} {tool_usd:>12} {diff:>8}  {'PASS' if r['pass'] else 'FAIL'}")
    passed = sum(r["pass"] for r in rows)
    print(f"\n{passed}/{len(rows)} cases match the provider's bill.")

    out = ROOT / "results"
    out.mkdir(exist_ok=True)
    (out / f"phoenix-{tool.version()}.json").write_text(
        json.dumps({"tool": "Phoenix", "version": tool.version(), "date": date.today().isoformat(), "results": rows}, indent=2)
    )
    return 0 if passed == len(rows) else 1


if __name__ == "__main__":
    sys.exit(main())
