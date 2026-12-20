"""Run every case through each tool and report where its cost differs from the bill.

    python -m llm_cost_check.run                 # every tool that runs without Docker
    python -m llm_cost_check.run litellm phoenix # some of them
    python -m llm_cost_check.run langfuse        # needs Docker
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
        elif name == "openlit":
            from .tools.openlit_tool import OpenLIT

            tools.append(OpenLIT(venv=ROOT / ".tools/openlit-venv", pricing_json=ROOT / "pricing/openlit-pricing.json"))
        elif name == "genai-prices":
            from .tools.genai_prices_tool import GenAIPrices

            tools.append(GenAIPrices())
        elif name == "langfuse":
            from .tools.langfuse_tool import Langfuse

            tools.append(Langfuse(venv=ROOT / ".tools/langfuse-venv", compose=ROOT / "docker/langfuse.yml", version="4.101.0"))
        else:
            raise SystemExit(f"unknown tool {name!r}; use phoenix, litellm, genai-prices, openlit or langfuse")
    return tools


def check(tool, mock_url: str) -> list[dict]:
    print(f"Running {tool.name} {tool.version()} ...", flush=True)
    actual = tool.costs(CASES, mock_url)
    rows = []
    for case in CASES:
        got = actual.get(case.id)
        row = {"case": case.id, "provider": case.provider, "model": case.model, "title": case.title, "source": case.source}
        if hasattr(tool, "details"):
            row.update(tool.details(case))
        try:
            expected = expected_cost(case, tool.prices(case))
        except KeyError as missing:
            # The tool has no price for this model, or for a token type the bill needs
            # (e.g. no long-prompt price). That is a gap in its price data, reported apart
            # from billing-rule errors, never as a pass.
            row.update(status="gap", missing_price=str(missing).strip("'\""), expected_usd=None,
                       tool_usd=None if got is None else round(got, 10), difference_pct=None, **{"pass": False})
            rows.append(row)
            continue
        ok = got is not None and abs(got - expected) <= TOLERANCE
        row.update(
            status="pass" if ok else "fail",
            expected_usd=round(expected, 10),
            tool_usd=None if got is None else round(got, 10),
            difference_pct=None if got is None or not expected else round((got - expected) / expected * 100, 2),
            **{"pass": ok},
        )
        rows.append(row)
    out = ROOT / "results"
    out.mkdir(exist_ok=True)
    slug = tool.name.lower().replace(" ", "-")
    (out / f"{slug}-{tool.version()}.json").write_text(
        json.dumps({"tool": tool.name, "version": tool.version(), "date": date.today().isoformat(), "results": rows}, indent=2)
    )
    return rows


def main(argv: list[str]) -> int:
    tools = make_tools(argv or ["litellm", "genai-prices", "openlit", "phoenix"])
    server, mock_url = mock_provider.start()
    results = {}
    try:
        for tool in tools:
            results[tool.name] = check(tool, mock_url)
    finally:
        server.shutdown()

    names = list(results)
    print()
    print(f"{'case':32}" + "".join(f"{n:>22}" for n in names))
    for i, case in enumerate(CASES):
        cells = []
        for n in names:
            r = results[n][i]
            if r["status"] == "gap":
                cells.append(f"gap: no {r['missing_price']}" if r["missing_price"] != r["model"] else "gap: no model")
            elif r["status"] == "pass":
                cells.append("PASS")
            else:
                cells.append("no cost" if r["tool_usd"] is None else f"FAIL {r['difference_pct']:+.1f}%")
        print(f"{case.id:32}" + "".join(f"{c:>22}" for c in cells))
    print(f"{'matches the bill':32}" + "".join(f"{sum(r['pass'] for r in results[n]):>19}/{len(CASES):<2}" for n in names))
    print(f"{'wrong cost':32}" + "".join(f"{sum(r['status'] == 'fail' for r in results[n]):>22}" for n in names))
    print(f"{'missing price (gap)':32}" + "".join(f"{sum(r['status'] == 'gap' for r in results[n]):>22}" for n in names))
    return 0 if all(r["pass"] for rows in results.values() for r in rows) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
