"""Langfuse: start its server in Docker, send it traces, read back its costs.

The server works out the cost from the token counts its SDK integrations send,
so this covers both halves. The stack is pinned to one version, listens on
localhost only, and is removed with its data after the run.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

import httpx

from ..cases import Case

WORKER = Path(__file__).with_name("langfuse_worker.py")
URL = "http://127.0.0.1:3100"
KEYS = ("pk-lf-llm-cost-check", "sk-lf-llm-cost-check")  # throwaway, set in docker/langfuse.yml

# The Anthropic SDK records its own calls (on by default since 1.14.0), and Langfuse's guide adds
# this instrumentor on top, so each call arrives twice. The case is scored on the
# instrumentor's record; the other is kept in `other_records`.
RECORDED_BY = {"anthropic": "anthropic.chat"}

# Langfuse's names for each token type, in its price table. Some prices are listed under
# several names; they are checked to be equal rather than one being picked.
PRICE_NAMES = {
    "input": ("input",),
    "output": ("output",),
    "cache_read": ("input_cached_tokens", "input_cache_read"),
    "cache_write": ("input_cache_creation", "cache_creation_input_tokens"),
}


def unit_prices(tiers: list[dict[str, Any]]) -> dict[str, float]:
    """One model's prices, from its Langfuse pricing tiers.

    The default tier gives the normal prices. A tier whose only condition is a token
    count is the long-prompt price; tiers for other service levels don't apply here.
    """
    prices: dict[str, float] = {}
    for tier in tiers:
        conditions = tier.get("conditions") or []
        if tier["isDefault"]:
            suffix = ""
        elif len(conditions) == 1 and "usageDetailPattern" in conditions[0]:
            suffix = "@long"
        else:
            continue
        for ours, theirs in PRICE_NAMES.items():
            found = {float(tier["prices"][name]) for name in theirs if name in tier["prices"]}
            if len(found) > 1:
                raise ValueError(f"Langfuse lists different {ours} prices: {sorted(found)}")
            if found:
                prices[ours + suffix] = found.pop()
    return prices


class Langfuse:
    name = "Langfuse"

    def __init__(self, venv: Path, compose: Path, version: str) -> None:
        self.python = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        self.compose = compose
        self._version = version
        self._models: list[dict[str, Any]] = []
        self._others: dict[str, list[dict[str, Any]]] = {}

    def version(self) -> str:
        return self._version

    # ----- server -----

    def _docker(self, *args: str, timeout: float) -> None:
        if shutil.which("docker") is None:
            raise RuntimeError("Langfuse runs in Docker, and the docker command was not found")
        out = subprocess.run(
            ["docker", "compose", "-f", str(self.compose), *args],
            env={**os.environ, "LANGFUSE_VERSION": self._version},
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
        )
        if out.returncode:
            raise RuntimeError(f"docker compose {args[0]} failed:\n{out.stderr[-3000:]}")

    def start(self) -> None:
        self._docker("up", "-d", timeout=1800)  # the first run downloads the images
        deadline = time.time() + 600  # the first start runs database migrations
        while time.time() < deadline:
            try:
                if httpx.get(f"{URL}/api/public/ready", timeout=5).status_code == 200:
                    return
            except httpx.HTTPError:
                pass
            time.sleep(2)
        raise RuntimeError("Langfuse did not start within 10 minutes")

    def stop(self) -> None:
        self._docker("down", "--volumes", timeout=180)

    def _get(self, path: str, **params: Any) -> dict[str, Any]:
        res = httpx.get(f"{URL}{path}", params=params, auth=KEYS, timeout=20)
        res.raise_for_status()
        return res.json()

    # ----- prices -----

    def _read_models(self) -> list[dict[str, Any]]:
        models: list[dict[str, Any]] = []
        page = 1
        while True:
            body = self._get("/api/public/models", page=page, limit=100)
            models += body["data"]
            if page >= body["meta"]["totalPages"]:
                return models
            page += 1

    def _wait_for_models(self, cases: list[Case]) -> None:
        """Wait until the server has loaded its prices.

        A new server starts with an old price list and loads the current one soon after. A
        trace that arrives before its model's price is stored with no cost for good.
        """
        deadline = time.time() + 120
        size = -1
        while time.time() < deadline:
            size, self._models = len(self._models), self._read_models()
            if len(self._models) == size and all(self._find_model(c) for c in cases):
                return
            time.sleep(3)
        # One missing model is a real gap in the price list. All of them missing is a broken setup.
        if not any(self._find_model(c) for c in cases):
            raise RuntimeError("Langfuse did not load its default prices; see the worker container's log")

    def _find_model(self, case: Case) -> dict[str, Any] | None:
        for m in self._models:
            pattern = m["matchPattern"]
            flags = re.IGNORECASE if pattern.startswith("(?i)") else 0
            if re.search(pattern.removeprefix("(?i)"), case.model, flags):
                return m
        return None

    def prices(self, case: Case) -> dict[str, float]:
        """The prices the running server used, read from its API during `costs()`."""
        model = self._find_model(case)
        if model is None:
            raise KeyError(case.model)
        return unit_prices(model["pricingTiers"])

    # ----- results -----

    def costs(self, cases: list[Case], mock_url: str) -> dict[str, float | None]:
        try:
            self.start()
            self._wait_for_models(cases)
            traces = self._send(cases, mock_url)
            return self._read_costs(cases, traces)
        finally:
            self.stop()

    def _send(self, cases: list[Case], mock_url: str) -> dict[str, str]:
        """Case id -> id of the trace that holds its call."""
        job = {"mock_url": mock_url, "cases": [{"id": c.id, "provider": c.provider, "model": c.model} for c in cases]}
        env = {
            **os.environ,
            "PYTHONUTF8": "1",
            "LANGFUSE_BASE_URL": URL,
            "LANGFUSE_PUBLIC_KEY": KEYS[0],
            "LANGFUSE_SECRET_KEY": KEYS[1],
        }
        out = subprocess.run(
            [str(self.python), "-I", str(WORKER)], input=json.dumps(job), capture_output=True, text=True, env=env, timeout=300
        )
        line = next((l for l in out.stdout.splitlines() if l.startswith("LLM_COST_CHECK_RESULT ")), None)
        if line is None:
            raise RuntimeError(f"Langfuse worker failed:\n{out.stdout[-2000:]}\n{out.stderr[-4000:]}")
        return json.loads(line.split(" ", 1)[1])

    def details(self, case: Case) -> dict[str, Any]:
        """Extra fields for the case's result: other records Langfuse stored for the same call."""
        others = self._others.get(case.id)
        return {"other_records": others} if others else {}

    def _read_costs(self, cases: list[Case], traces: dict[str, str], timeout: float = 90) -> dict[str, float | None]:
        """Case id -> cost on that call's generation (None if Langfuse computed none)."""
        deadline = time.time() + timeout
        while True:
            records = {c.id: self._generations(traces[c.id]) for c in cases}
            priced = all(records.values()) and all(r["totalCost"] is not None for rs in records.values() for r in rs)
            if priced or time.time() > deadline:
                break
            time.sleep(3)  # traces are processed in the background
        time.sleep(5)  # let a late second record arrive
        costs: dict[str, float | None] = {}
        for case in cases:
            found = self._generations(traces[case.id])
            if os.environ.get("LLM_COST_CHECK_DEBUG"):
                print(case.id, json.dumps(found))
            wanted = RECORDED_BY.get(case.provider)
            ours = [g for g in found if wanted in (None, g["name"])]
            if len(ours) != 1:
                raise RuntimeError(f"expected one generation for {case.id}, got {[g['name'] for g in found]}")
            costs[case.id] = ours[0]["totalCost"]
            self._others[case.id] = [{"name": g["name"], "tool_usd": g["totalCost"]} for g in found if g is not ours[0]]
        return costs

    def _generations(self, trace_id: str) -> list[dict[str, Any]]:
        body = self._get("/api/public/v2/observations", traceId=trace_id, type="GENERATION", fields="core,basic,model,usage")
        keep = ("name", "providedModelName", "model", "usageDetails", "costDetails", "usagePricingTierName")
        return [
            {**{k: g.get(k) for k in keep}, "totalCost": None if g.get("totalCost") is None else float(g["totalCost"])}
            for g in body["data"]
        ]
