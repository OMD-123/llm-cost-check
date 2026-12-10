"""Arize Phoenix: start a local server, send it traces, read back its costs."""

from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path
from typing import Any

import httpx
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor

from ..calls import call
from ..cases import Case


class Phoenix:
    """Runs `phoenix serve` from its own virtualenv, so its dependencies stay apart."""

    name = "Phoenix"

    def __init__(self, venv: Path, workdir: Path, port: int = 6006) -> None:
        self.venv = venv
        self.workdir = workdir
        self.url = f"http://127.0.0.1:{port}"
        self.port = port
        self.project = f"llm-cost-check-{int(time.time())}"
        self._proc: subprocess.Popen[bytes] | None = None

    # ----- server -----

    def version(self) -> str:
        python = self.venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        out = subprocess.run([str(python), "-c", "import phoenix; print(phoenix.__version__)"], capture_output=True, text=True)
        return out.stdout.strip()

    def start(self) -> None:
        exe = self.venv / ("Scripts/phoenix.exe" if os.name == "nt" else "bin/phoenix")
        self.workdir.mkdir(parents=True, exist_ok=True)
        env = {
            **os.environ,
            "PHOENIX_WORKING_DIR": str(self.workdir),
            "PHOENIX_PORT": str(self.port),
            "PHOENIX_TELEMETRY_ENABLED": "false",
            # Use the prices shipped with this version, which `prices()` reads,
            # instead of downloading newer ones at runtime.
            "PHOENIX_DISABLE_MODEL_COST_AUTO_UPDATE": "true",
            # No downloads at startup (a 26 MB sandbox binary, fonts, docs).
            # The test runs offline, and startup can hang on a slow network.
            "PHOENIX_ALLOW_EXTERNAL_RESOURCES": "false",
            "PYTHONUTF8": "1",
        }
        log = open(self.workdir / "phoenix.log", "wb")
        self._proc = subprocess.Popen([str(exe), "serve"], env=env, stdout=log, stderr=subprocess.STDOUT)
        deadline = time.time() + 600  # the first start runs database migrations
        while time.time() < deadline:
            if self._proc.poll() is not None:
                raise RuntimeError(f"Phoenix exited early; see {self.workdir / 'phoenix.log'}")
            try:
                if httpx.get(f"{self.url}/healthz", timeout=2).status_code == 200:
                    return
            except httpx.HTTPError:
                pass
            time.sleep(1)
        raise RuntimeError("Phoenix did not start within 10 minutes")

    def stop(self) -> None:
        if self._proc and self._proc.poll() is None:
            self._proc.terminate()
            try:
                self._proc.wait(timeout=20)
            except subprocess.TimeoutExpired:
                self._proc.kill()

    # ----- tracing -----

    def tracer_provider(self) -> TracerProvider:
        provider = TracerProvider(resource=Resource({"openinference.project.name": self.project}))
        provider.add_span_processor(SimpleSpanProcessor(OTLPSpanExporter(endpoint=f"{self.url}/v1/traces")))
        return provider

    # ----- prices -----

    def prices(self, case: Case) -> dict[str, float]:
        model = case.model
        """The unit prices Phoenix itself uses for `model`, from the manifest it ships with.

        A threshold rule's higher price is returned as "<type>@long".
        """
        manifest = next(self.venv.glob("Lib/site-packages/phoenix/server/cost_tracking/manifests/*.json"), None) or next(
            self.venv.glob("lib/python*/site-packages/phoenix/server/cost_tracking/manifests/*.json")
        )
        data = json.loads(Path(manifest).read_text(encoding="utf8"))
        models = data["models"] if isinstance(data, dict) else data
        entry = next((m for m in models if isinstance(m, dict) and m.get("name") == model), None)
        if entry is None:
            raise KeyError(f"Phoenix has no price for {model}")
        prices: dict[str, float] = {}
        for p in entry["token_prices"]:
            if p["token_type"] == "audio":
                continue
            prices[p["token_type"]] = p["base_rate"]
            custom = p.get("customization") or {}
            if "new_rate" in custom:  # only a real long-prompt price, never a stand-in
                prices[f"{p['token_type']}@long"] = custom["new_rate"]
        return prices

    # ----- results -----

    def costs(self, cases: list[Case], mock_url: str) -> dict[str, float | None]:
        """Call each case through the official SDKs, traced into Phoenix, and read back its costs."""
        from openinference.instrumentation.anthropic import AnthropicInstrumentor
        from openinference.instrumentation.google_genai import GoogleGenAIInstrumentor
        from openinference.instrumentation.openai import OpenAIInstrumentor

        instrumentors = [OpenAIInstrumentor(), AnthropicInstrumentor(), GoogleGenAIInstrumentor()]
        self.start()
        try:
            provider = self.tracer_provider()
            for inst in instrumentors:
                inst.instrument(tracer_provider=provider)
            try:
                for case in cases:
                    call(case, mock_url)
                provider.force_flush()
            finally:
                for inst in instrumentors:
                    inst.uninstrument()
            return self._read_costs(expected_cases=len(cases))
        finally:
            self.stop()

    def _read_costs(self, expected_cases: int, timeout: float = 60) -> dict[str, float | None]:
        """Case id -> total cost Phoenix computed for that case's span (None if it computed none)."""
        query = """
        query ($first: Int!) {
          projects(first: 100) { edges { node { name
            spans(first: $first) { edges { node { attributes costSummary { total { cost } } } } }
          } } }
        }"""
        deadline = time.time() + timeout
        found: dict[str, float | None] = {}
        while time.time() < deadline:
            res = httpx.post(f"{self.url}/graphql", json={"query": query, "variables": {"first": 1000}}, timeout=10)
            res.raise_for_status()
            body: dict[str, Any] = res.json()
            if body.get("errors"):
                raise RuntimeError(body["errors"])
            found = {}
            for p in body["data"]["projects"]["edges"]:
                if p["node"]["name"] != self.project:
                    continue
                for s in p["node"]["spans"]["edges"]:
                    attrs = json.loads(s["node"]["attributes"] or "{}")
                    metadata = attrs.get("metadata")
                    if isinstance(metadata, str):
                        metadata = json.loads(metadata)
                    case_id = (metadata or {}).get("llm_cost_check_case")
                    if case_id:
                        summary = s["node"]["costSummary"]
                        found[case_id] = summary["total"]["cost"] if summary and summary["total"] else None
            if len(found) >= expected_cases and all(v is not None for v in found.values()):
                return found
            time.sleep(2)  # costs are computed after ingestion
        return found
