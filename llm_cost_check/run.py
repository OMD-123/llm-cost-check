"""Run every case through each tool and report where its cost differs from the bill.

    python -m llm_cost_check.run                 # all tools
    python -m llm_cost_check.run litellm phoenix # some of them
"""

from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path

from . import mock_provider
from .cases import CASES, expected_cost

ROOT = Path(__file__).resolve().parent.parent
TOLERANCE = 1e-9  # dollars; anything above is a real difference, not float noise


def make_tools(names: list[str]) -> list:
    tools = []
    for name in names:
        if name == "phoenix":
            from .tools.phoenix import Phoenix

            tools.append(Phoenix(venv=ROOT / ".tools/phoenix-venv", workdir=ROOT / ".tools/phoenix-run"))
        elif name == "litellm":
            from .tools.litellm_tool import LiteLLM

            tools.append(LiteLLM())
        elif name == "genai-prices":
            from .tools.genai_prices_tool import GenAIPrices

            tools.append(GenAIPrices())
        else:
            raise SystemExit(f"unknown tool {name!r}; use phoenix, litellm or genai-prices")
    return tools


def check(tool, mock_url: str) -> list[dict]:
    print(f"Running {tool.name} {tool.version()} ...", flush=True)
    actual = tool.costs(CASES, mock_url)
    rows = []
    for case in CASES:
        expected = expected_cost(case, tool.prices(case))
        got = actual.get(case.id)
        rows.append(
            {
                "case": case.id,
                "provider": case.provider,
                "model": case.model,
                "title": case.title,
                "expected_usd": round(expected, 10),
                "tool_usd": None if got is None else round(got, 10),
                "difference_pct": None if got is None or not expected else round((got - expected) / expected * 100, 2),
                "pass": got is not None and abs(got - expected) <= TOLERANCE,
                "source": case.source,
            }
        )
    out = ROOT / "results"
    out.mkdir(exist_ok=True)
    slug = tool.name.lower().replace(" ", "-")
    (out / f"{slug}-{tool.version()}.json").write_text(
        json.dumps({"tool": tool.name, "version": tool.version(), "date": date.today().isoformat(), "results": rows}, indent=2)
    )
    return rows


def main(argv: list[str]) -> int:
    tools = make_tools(argv or ["litellm", "genai-prices", "phoenix"])
    server, mock_url = mock_provider.start()
    results = {}
    try:
        for tool in tools:
            results[tool.name] = check(tool, mock_url)
    finally:
        server.shutdown()

    names = list(results)
    print()
    print(f"{'case':32}" + "".join(f"{n:>16}" for n in names))
    for i, case in enumerate(CASES):
        cells = []
        for n in names:
            r = results[n][i]
            cells.append("PASS" if r["pass"] else ("no cost" if r["tool_usd"] is None else f"FAIL {r['difference_pct']:+.1f}%"))
        print(f"{case.id:32}" + "".join(f"{c:>16}" for c in cells))
    print(f"{'matches the bill':32}" + "".join(f"{sum(r['pass'] for r in results[n]):>13}/{len(CASES):<2}" for n in names))
    return 0 if all(r["pass"] for rows in results.values() for r in rows) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
