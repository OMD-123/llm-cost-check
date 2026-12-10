"""OpenLIT: its SDK instruments the provider SDKs and puts the cost on each span.

OpenLIT runs from its own virtualenv (its instrumentors would clash with
OpenInference's in the main one). Its prices normally come from the `main`
branch of its GitHub repo at startup; we pin one copy so runs repeat.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

from ..cases import Case

WORKER = Path(__file__).with_name("openlit_worker.py")


class OpenLIT:
    name = "OpenLIT"

    def __init__(self, venv: Path, pricing_json: Path) -> None:
        self.python = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        self.pricing_json = pricing_json
        self.pricing = json.loads(pricing_json.read_text(encoding="utf-8"))["chat"]

    def version(self) -> str:
        out = subprocess.run(
            [str(self.python), "-c", "from importlib.metadata import version; print(version('openlit'))"],
            capture_output=True, text=True, check=True,
        )
        return out.stdout.strip()

    def priced(self, case: Case) -> bool:
        return case.model in self.pricing

    def prices(self, case: Case) -> dict[str, float]:
        entry = self.pricing[case.model]  # prices are per 1,000 tokens
        prices = {"input": entry["promptPrice"] / 1000, "output": entry["completionPrice"] / 1000}
        if "cacheReadPrice" in entry:
            prices["cache_read"] = entry["cacheReadPrice"] / 1000
        if "cacheCreationPrice" in entry:
            prices["cache_write"] = entry["cacheCreationPrice"] / 1000
        # OpenLIT's price format has no long-prompt prices.
        return prices

    def costs(self, cases: list[Case], mock_url: str) -> dict[str, float | None]:
        job = {
            "mock_url": mock_url,
            # Relative on purpose: OpenLIT 1.45.0 reads an absolute Windows path
            # ("C:\...") as a URL with scheme "c", fails to fetch it, and prices
            # every call at $0. A path relative to the worker's cwd works everywhere.
            "pricing_json": os.path.relpath(self.pricing_json, self.pricing_json.parent.parent),
            "cases": [{"id": c.id, "provider": c.provider, "model": c.model} for c in cases],
        }
        out = subprocess.run(
            [str(self.python), "-I", str(WORKER)], input=json.dumps(job), capture_output=True, text=True,
            env={**os.environ, "PYTHONUTF8": "1"}, cwd=self.pricing_json.parent.parent, timeout=300,
        )
        line = next((l for l in out.stdout.splitlines() if l.startswith("LLM_COST_CHECK_RESULT ")), None)
        if line is None:
            raise RuntimeError(f"OpenLIT worker failed:\n{out.stdout[-2000:]}\n{out.stderr[-4000:]}")
        return json.loads(line.split(" ", 1)[1])
