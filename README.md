# llm-cost-check

**Does your LLM observability tool get your bill right?**

llm-cost-check sends real-format responses from OpenAI, Anthropic and Gemini through LLM cost-tracking tools, the same way an app would, and checks the cost each tool reports against what the provider actually bills.

No API keys, no spend: the providers are simulated by a local server that answers in each provider's exact response format.

```sh
python -m llm_cost_check.run
```

```
case                              LiteLLM   genai-prices   OpenLIT            Phoenix
anthropic-cache-write-1h          PASS      PASS           FAIL -34.3%        FAIL -34.3%
gemini-pro-thinking               PASS      PASS           FAIL -65.5%        PASS
gemini-long-context               PASS      PASS           gap: no input@long PASS
...
matches the bill                  14/14     14/14          3/14               13/14
```

---

## Contents

- [Why this exists](#why-this-exists)
- [Results](#results)
- [What goes wrong, and why](#what-goes-wrong-and-why)
- [Reported upstream](#reported-upstream)
- [How it works](#how-it-works)
- [How each provider reports tokens](#how-each-provider-reports-tokens)
- [How a case is scored](#how-a-case-is-scored)
- [All 14 cases](#all-14-cases)
- [Run it](#run-it)
- [Add a tool](#add-a-tool)
- [Project layout](#project-layout)
- [Limits](#limits)

---

## Why this exists

Teams use observability tools to see what their LLM calls cost, set budgets and alert on spend. Those numbers are only as good as the tool's billing logic, and every provider reports usage differently:

| Provider | Cached tokens | Reasoning / thinking tokens | Long prompts |
| --- | --- | --- | --- |
| OpenAI | **inside** `prompt_tokens` | **inside** `completion_tokens` | higher rate over 272k |
| Anthropic | **outside** `input_tokens` (separate read and write counts) | inside `output_tokens` | Haiku 5.5: higher rate over 100k, counting cache tokens |
| Gemini | **inside** `promptTokenCount` | **outside** `candidatesTokenCount` (`thoughtsTokenCount`) | Pro: higher rate over 200k |

On top of that, cache reads, 5-minute cache writes and 1-hour cache writes each have their own price. A tool that reads one field the wrong way shows a cost that looks plausible and is wrong, and nobody notices until the invoice arrives.

A small example. One Anthropic call writes 9,000 tokens to the 1-hour cache:

```
Bill:      200 × $2/M  +  9,000 × $2/M × 2.00  +  300 × $10/M  =  $0.0394
Reported:  200 × $2/M  +  9,000 × $2/M × 1.25  +  300 × $10/M  =  $0.0259   (34% low)
```

Across a month of cache-heavy traffic, that gap is the difference between a budget alert firing and not.

---

## Results

Run on 2026-12-10, Langfuse on 2026-12-20. 14 cases across 3 providers and 5 models.

| Tool | What it is | Version | Matches the bill | Wrong cost | Missing price |
| --- | --- | --- | --- | --- | --- |
| [LiteLLM](https://github.com/BerriAI/litellm) | LLM gateway and SDK; its cost powers proxy spend tracking and budgets | 1.113.1 | **14 / 14** | 0 | 0 |
| [genai-prices](https://github.com/pydantic/genai-prices) | Price library by Pydantic, used by Pydantic AI and Logfire | 0.3.0 | **14 / 14** | 0 | 0 |
| [Arize Phoenix](https://github.com/Arize-ai/phoenix) | Open-source tracing and observability, on OpenInference | 22.2.0 | **13 / 14** | 1 | 0 |
| [Langfuse](https://github.com/langfuse/langfuse) | Open-source LLM engineering platform, self-hosted | 4.101.0 | **13 / 14** | 1 | 0 |
| [OpenLIT](https://github.com/openlit/openlit) | OpenTelemetry-native SDK and observability platform | 1.45.0 | **3 / 14** | 2 | 9 |
| traceroot, Helicone, SigNoz | | | not run yet (need Docker) | | |

- **Wrong cost:** the tool has the prices it needs and still reports a different cost. A billing-rule bug.
- **Missing price:** the tool's price list has no price for the model, or for a token type the bill needs (for example a long-prompt price), so it cannot bill the call correctly. Reported apart from wrong costs, and never counted as a pass.

### Every case, every tool

Each tool is scored against its own unit prices (see [how a case is scored](#how-a-case-is-scored)). The **Bill** column is the cost at LiteLLM's and genai-prices' unit prices, which agree with each other; the Anthropic and Gemini 3.1 Pro prices were also checked against the providers' pricing pages on 2026-12-10.

| Case | Bill | LiteLLM | genai-prices | Phoenix | Langfuse | OpenLIT |
| --- | ---: | :---: | :---: | :---: | :---: | :---: |
| `openai-basic` | $0.0070 | pass | pass | pass | pass | missing: model |
| `openai-cached` | $0.0068 | pass | pass | pass | pass | missing: model |
| `openai-reasoning` | $0.0320 | pass | pass | pass | pass | missing: model |
| `openai-long-context` | $1.2150 | pass | pass | pass | pass | missing: model |
| `anthropic-basic` | $0.0070 | pass | pass | pass | pass | pass |
| `anthropic-cache-read` | $0.0043 | pass | pass | pass | pass | pass |
| `anthropic-cache-write-5m` | $0.0259 | pass | pass | pass | pass | pass |
| **`anthropic-cache-write-1h`** | **$0.0394** | pass | pass | **$0.0259 (−34.3%)** | **$0.0259 (−34.3%)** | **$0.0259 (−34.3%)** |
| `anthropic-long-context-cached` | $0.0305 | pass | pass | pass | pass | missing: long price (shows $0.0061) |
| `gemini-basic` | $0.0060 | pass | pass | pass | pass | missing: model |
| `gemini-thinking` | $0.0195 | pass | pass | pass | pass | missing: model |
| **`gemini-pro-thinking`** | **$0.0220** | pass | pass | pass | pass | **$0.0076 (−65.5%)** |
| `gemini-cached` | $0.0060 | pass | pass | pass | pass | missing: model |
| `gemini-long-context` | $1.0180 | pass | pass | pass | pass | missing: long price (shows $0.5120) |

### JavaScript SDKs

The tools above were tested through their Python SDKs. Their JavaScript SDKs are separate code, so [`js/`](js/) runs the same cases through them, in TypeScript. Langfuse is the first, run on 2026-12-21.

Each case is also called in every way an app can make the call, because the token counts arrive differently in each:

- **Streaming:** OpenAI sends the counts in a last chunk, and only if the app sets `include_usage`. Anthropic splits them: the input counts and the 5-minute / 1-hour cache split come in the first event, the final output count near the end.
- **OpenAI's Responses API**, plain and streamed: the counts have other names, such as `input_tokens` for `prompt_tokens`.

| Tool | SDKs | Server | Matches the bill | Wrong cost |
| --- | --- | --- | --- | --- |
| Langfuse | `@langfuse/openai` and `@langfuse/otel` 6.2.0, OpenInference's Anthropic instrumentation 1.0.9 | 4.101.0 | **24 / 26** | 2 |

| Langfuse JS | Plain | Streamed | Responses API | Responses API, streamed |
| --- | :---: | :---: | :---: | :---: |
| OpenAI, 4 cases | 4 / 4 | 4 / 4 | 4 / 4 | 4 / 4 |
| Anthropic, 5 cases | 4 / 5 | 4 / 5 | | |

- Both wrong ones are `anthropic-cache-write-1h`, 34.3% low, for the same reason as in Python. Streaming and the Responses API add no errors of their own.
- Claude calls are recorded once. The Anthropic JavaScript SDK also traces its own calls by default, but this instrumentation replaces that record instead of adding a second one, so the problem in [section 2](#2-claude-calls-recorded-twice-langfuses-anthropic-guide-python) doesn't happen.
- The 5 Gemini cases aren't covered: Langfuse's docs have no JavaScript guide for the Google GenAI SDK.

Raw results, with every expected and reported cost, are in [`results/`](results/).

---

## What goes wrong, and why

### 1. One-hour cache writes priced at the five-minute rate (Phoenix, Langfuse, OpenLIT)

Anthropic bills a cache write by how long it is kept: 1.25× the input price for 5 minutes, 2× for 1 hour. The API reports the split, but the instrumentation these tools rely on keeps only the total.

```mermaid
flowchart LR
    A["Anthropic response<br/>cache_creation_input_tokens: 9000<br/>ephemeral_5m: 0<br/>ephemeral_1h: 9000"] --> B{"Does the tool read<br/>the 5m / 1h split?"}
    B -- "yes<br/>(LiteLLM, genai-prices)" --> C["9000 × input × 2.00<br/>= $0.0360"]
    B -- "no, total only<br/>(Phoenix, Langfuse, OpenLIT,<br/>through their instrumentation)" --> D["9000 × input × 1.25<br/>= $0.0225"]
    C --> E["call cost $0.0394<br/>matches the bill"]
    D --> F["call cost $0.0259<br/>34% low"]
```

In Langfuse the gap is in the instrumentor its guide recommends, not in the server: Langfuse has a 1-hour price, and gets this case right when the split reaches it (see the next section).

### 2. Claude calls recorded twice (Langfuse's Anthropic guide, Python)

Since 1.14.0 (October 2026) the Anthropic Python SDK traces its own calls, on by default. [Langfuse's guide](https://langfuse.com/integrations/model-providers/anthropic) adds `opentelemetry-instrumentation-anthropic` on top, so every call is stored as two generations, each with its own cost. All 5 Anthropic cases were recorded twice:

| Case | Bill | Instrumentor's record | SDK's own record | Both together |
| --- | ---: | ---: | ---: | ---: |
| `anthropic-basic` | $0.0070 | $0.0070 | $0.0070 | $0.0140 |
| `anthropic-cache-read` | $0.0043 | $0.0043 | $0.0043 | $0.0086 |
| `anthropic-cache-write-5m` | $0.0259 | $0.0259 | $0.0259 | $0.0518 |
| `anthropic-cache-write-1h` | $0.0394 | $0.0259 | $0.0394 | $0.0653 |
| `anthropic-long-context-cached` | $0.0305 | $0.0305 | $0.0305 | $0.0610 |

The SDK's own record matches the bill in all five, including the 1-hour cache write. Each tracer was also run on its own. Without the instrumentor, every call is stored once and all five costs match, though the SDK's record has no message content by default. With the instrumentor and `open_telemetry=False` on the client, every call is stored once, but the 1-hour cache write is still 34% low.

The results table scores the instrumentor's record, because that is the documented setup. The duplicates are saved as `other_records` in the results file. Seen with anthropic 2.23.0, langfuse 5.3.0 and opentelemetry-instrumentation-anthropic 0.64.1.

### 3. Gemini thinking tokens left out (OpenLIT 1.45.0)

Gemini reports thinking tokens in `thoughtsTokenCount`, apart from the answer in `candidatesTokenCount`, and bills both at the output rate. OpenLIT 1.45.0 records the thinking count on the span, but prices only the answer.

```mermaid
flowchart LR
    A["Gemini response<br/>candidates: 300<br/>thoughts: 1200"] --> B["billed output<br/>= 300 + 1200 = 1500"]
    A --> C["OpenLIT 1.45.0 output<br/>= 300"]
    B --> D["$0.0220"]
    C --> E["$0.0076 (65% low)"]
```

Already fixed on OpenLIT `main` ([#1694](https://github.com/openlit/openlit/pull/1694)), but not released: 1.45.0 (Aug 2026) is still the newest version on PyPI.

### 4. No long-prompt prices (OpenLIT)

OpenLIT's price format has one price per token type. Prompts past a model's long-context threshold are billed at the short-prompt rate: 80% low on Haiku 5.5 over 100k, 50% low on Gemini 3.1 Pro over 200k.

### Also found along the way

- **Price list (OpenLIT):** Sonnet 5.5 cache reads at $0.20 per million tokens; Anthropic charges $0.10. The test uses each tool's own prices, so this doesn't show in the table, but a real app would see cache reads at twice their cost. Already reported in [openlit#2114](https://github.com/openlit/openlit/issues/2114).
- **Windows (OpenLIT 1.45.0):** an absolute `pricing_json` path such as `C:\prices.json` is read as a URL, fails to load, and every call is priced at $0. Fixed on `main`, not yet released. The test passes a relative path to work around it.
- **Prices downloaded at runtime (OpenLIT):** by default OpenLIT fetches prices from its GitHub `main` branch on every start, so the same version can report different costs on different days. The test pins a copy in [`pricing/`](pricing/).

---

## Reported upstream

| Problem | Tool | Status |
| --- | --- | --- |
| 1-hour cache writes priced at the 5-minute rate | OpenInference (Phoenix) | [Arize-ai/openinference#4462](https://github.com/Arize-ai/openinference/issues/4462), open |
| 1-hour cache writes priced at the 5-minute rate | OpenLIT | [openlit/openlit#2222](https://github.com/openlit/openlit/issues/2222), open |
| Claude calls recorded twice | Langfuse | already reported in [langfuse/langfuse#18978](https://github.com/langfuse/langfuse/issues/18978), open |
| No long-context prices | OpenLIT | [openlit/openlit#2223](https://github.com/openlit/openlit/issues/2223), open |
| Sonnet 5.5 cache-read price | OpenLIT | [openlit/openlit#2114](https://github.com/openlit/openlit/issues/2114), fix in [#2115](https://github.com/openlit/openlit/pull/2115) |
| Gemini thinking tokens left out of cost | OpenLIT | fixed in [#1694](https://github.com/openlit/openlit/pull/1694), not released |

---

## How it works

```mermaid
flowchart TB
    subgraph cases["cases.py: 14 cases"]
        U["usage block<br/>(exact provider format)"]
        BL["bill<br/>(tokens × price type × multiplier,<br/>with a link to the provider's rule)"]
    end

    U --> M["mock_provider.py<br/>local server in OpenAI / Anthropic / Gemini format"]
    M --> T1["Phoenix"]
    M --> T2["OpenLIT"]
    M --> T3["LiteLLM"]
    M --> T4["genai-prices"]

    T1 --> R["cost the tool reports"]
    T2 --> R
    T3 --> R
    T4 --> R

    BL --> E["expected cost<br/>= bill × the tool's own unit prices"]
    P["tool's price list"] --> E

    R --> C{"compare<br/>(within $0.000000001)"}
    E --> C
    C --> O["pass / wrong cost / missing price<br/>results/&lt;tool&gt;-&lt;version&gt;.json"]
```

Each tool sees the call the way it would in production:

```mermaid
flowchart LR
    MOCK[("local mock provider")]

    MOCK --> SDK["official SDK<br/>openai / anthropic / google-genai"]
    SDK -- "traced by OpenInference<br/>instrumentors, OTLP export" --> PH["Phoenix server (run locally)<br/>cost read back over GraphQL"]
    SDK -- "instrumented by<br/>openlit.init()" --> OL["OpenLIT SDK<br/>gen_ai.usage.cost on each span"]
    MOCK --> LC["litellm.completion()"] --> LL["LiteLLM<br/>response_cost"]
    MOCK --> RB["raw response body"] --> GP["genai-prices<br/>extract_usage() + calc_price()"]
```

- Phoenix and OpenLIT each run in their own virtualenv, so their instrumentation doesn't clash.
- Phoenix runs fully offline (`PHOENIX_ALLOW_EXTERNAL_RESOURCES=false`, `PHOENIX_DISABLE_MODEL_COST_AUTO_UPDATE=true`).
- LiteLLM uses the price map shipped in its version (`LITELLM_LOCAL_MODEL_COST_MAP=True`).

---

## How each provider reports tokens

Getting these right is most of the job. Each case's bill follows these rules, linked to the provider's own docs in [`cases.py`](llm_cost_check/cases.py).

**OpenAI:** cached and reasoning tokens are counted *inside* the totals.

```mermaid
flowchart LR
    OP["prompt_tokens: 10,000"] --> OC["cached_tokens: 8,000<br/>→ cache-read price"]
    OP --> OU["the other 2,000<br/>→ input price"]
    OCT["completion_tokens: 3,000"] --> OR["includes reasoning_tokens: 2,500<br/>→ all 3,000 at output price"]
```

**Anthropic:** cache reads and writes are counted *outside* `input_tokens`, and added on top.

```mermaid
flowchart LR
    AI["input_tokens: 200"] --> AIP["→ input price"]
    AR["cache_read_input_tokens"] --> ARP["→ cache-read price"]
    AW["cache_creation_input_tokens"] --> AW5["ephemeral_5m → 1.25× input"]
    AW --> AW1["ephemeral_1h → 2× input"]
```

**Gemini:** cached tokens are *inside* `promptTokenCount`; thinking tokens are *outside* `candidatesTokenCount`.

```mermaid
flowchart LR
    GP["promptTokenCount: 10,000"] --> GC["cachedContentTokenCount: 8,000<br/>→ cache-read price"]
    GP --> GU["the other 2,000<br/>→ input price"]
    GCA["candidatesTokenCount: 400"] --> GO["output = 400 + 1,600<br/>→ output price"]
    GT["thoughtsTokenCount: 1,600"] --> GO
```

Long-prompt thresholds count every input token. For Haiku 5.5, that includes cache reads and writes, so 50k fresh input plus 60k cache reads is a 110k prompt, priced at the long-context rate.

---

## How a case is scored

```mermaid
flowchart TB
    S["case + tool"] --> Q1{"Does the tool have a price<br/>for this model and every<br/>token type the bill uses?"}
    Q1 -- no --> G["MISSING PRICE<br/>(a gap in its price data,<br/>reported apart, never a pass)"]
    Q1 -- yes --> X["expected = Σ tokens × tool's price × multiplier"]
    X --> Q2{"reported within<br/>$0.000000001 of expected?"}
    Q2 -- yes --> P["PASS"]
    Q2 -- no --> F["WRONG COST<br/>(a billing-rule bug)"]
```

**Why the tool's own prices?** Price lists go stale, and every tool updates on its own schedule. Using the tool's own unit prices means a tool is judged only on what it controls in code: reading the usage block and applying the billing rules. A stale price is a different problem; the price-list issues listed above were checked by hand against the providers' pricing pages.

**How the cases are kept honest:** [`tests/test_cases.py`](tests/test_cases.py) runs in CI and checks that:

- every case bills each token exactly once, by that provider's counting rules
- usage totals agree with their parts
- long-prompt cases are over the threshold, and the others are under it
- a missing price raises an error instead of being guessed

A typo in a case can't show up as a tool bug.

**Checking the checker:** a control run feeds LiteLLM deliberately different token counts and confirms its reported cost moves exactly as expected, so the mock really drives each tool's numbers.

---

## All 14 cases

| Case | Model | What it tests | Usage block (as the provider sends it) | Bill |
| --- | --- | --- | --- | --- |
| `openai-basic` | gpt-6.1-sol | plain request | `prompt_tokens 1000, completion_tokens 500` | 1,000 input + 500 output |
| `openai-cached` | gpt-6.1-sol | cached tokens are inside `prompt_tokens` | `prompt_tokens 10000 (cached_tokens 8000), completion_tokens 200` | 2,000 input + 8,000 cache read + 200 output |
| `openai-reasoning` | gpt-6.1-sol | reasoning tokens are inside `completion_tokens` | `prompt_tokens 1000, completion_tokens 3000 (reasoning_tokens 2500)` | 1,000 input + 3,000 output |
| `openai-long-context` | gpt-6.1-sol | prompt over 272k | `prompt_tokens 300000, completion_tokens 1000` | 300,000 input + 1,000 output, long-context rates |
| `anthropic-basic` | claude-sonnet-5-5 | plain request | `input_tokens 1000, output_tokens 500` | 1,000 input + 500 output |
| `anthropic-cache-read` | claude-sonnet-5-5 | cache reads are outside `input_tokens` | `input 200, cache_read 9000, output 300` | 200 input + 9,000 cache read + 300 output |
| `anthropic-cache-write-5m` | claude-sonnet-5-5 | 5-minute write is 1.25× input | `input 200, cache_creation 9000 (5m 9000), output 300` | 200 input + 9,000 × input × 1.25 + 300 output |
| `anthropic-cache-write-1h` | claude-sonnet-5-5 | 1-hour write is 2× input | `input 200, cache_creation 9000 (1h 9000), output 300` | 200 input + 9,000 × input × 2 + 300 output |
| `anthropic-long-context-cached` | claude-haiku-5-5 | over 100k only once cache reads count | `input 50000, cache_read 60000, output 1000` | all at long-context rates |
| `gemini-basic` | gemini-3.5-flash | plain request | `promptTokenCount 1000, candidatesTokenCount 500` | 1,000 input + 500 output |
| `gemini-thinking` | gemini-3.5-flash | thinking tokens are separate | `prompt 1000, candidates 400, thoughts 1600` | 1,000 input + 2,000 output |
| `gemini-pro-thinking` | gemini-3.1-pro-preview | same, on a Pro model | `prompt 2000, candidates 300, thoughts 1200` | 2,000 input + 1,500 output |
| `gemini-cached` | gemini-3.5-flash | cached tokens are inside `promptTokenCount` | `prompt 10000 (cachedContent 8000), candidates 200` | 2,000 input + 8,000 cache read + 200 output |
| `gemini-long-context` | gemini-3.1-pro-preview | prompt over 200k | `promptTokenCount 250000, candidatesTokenCount 1000` | 250,000 input + 1,000 output, long-context rates |

Sources: [OpenAI chat object](https://platform.openai.com/docs/api-reference/chat/object), [Anthropic pricing](https://docs.anthropic.com/en/docs/about-claude/pricing), [Gemini usage metadata](https://ai.google.dev/api/generate-content#UsageMetadata), [Gemini pricing](https://ai.google.dev/gemini-api/docs/pricing).

---

## Run it

Needs Python 3.10+ and [uv](https://docs.astral.sh/uv/).

```sh
# the runner, LiteLLM and genai-prices
uv venv .venv && uv pip install --python .venv -e .

# tools that run in their own environment
uv venv .tools/phoenix-venv && uv pip install --python .tools/phoenix-venv arize-phoenix==22.2.0
uv venv .tools/openlit-venv && uv pip install --python .tools/openlit-venv openlit==1.45.0 openai anthropic google-genai

# Langfuse: its SDK here, its server in Docker (about 3 GB of images)
uv venv .tools/langfuse-venv && uv pip install --python .tools/langfuse-venv langfuse==5.3.0 anthropic==2.23.0 openai==3.74.1 google-genai==3.12.0 opentelemetry-instrumentation-anthropic==0.64.1 openinference-instrumentation-google-genai==1.7.3

# check the cases themselves
python -m unittest discover -s tests -t .

# run every tool that doesn't need Docker, or name some
python -m llm_cost_check.run
python -m llm_cost_check.run litellm genai-prices
python -m llm_cost_check.run langfuse
```

For the JavaScript SDKs, with Node.js 22 or newer:

```sh
cd js && npm ci
npm test                 # no Docker needed
npm run check langfuse   # needs Docker
```

The [Langfuse workflow](.github/workflows/langfuse.yml) does the same on GitHub Actions, for machines without the memory to spare.

The run prints the table and writes `results/<tool>-<version>.json`. It exits non-zero when any case doesn't match. Phoenix takes a few minutes to start the first time, while it sets up its database. Langfuse starts six containers on localhost, needs about 4 GB of free memory, and removes them and their data when it finishes.

---

## Add a tool

A tool is one small class in [`llm_cost_check/tools/`](llm_cost_check/tools/) with four members:

```python
class MyTool:
    name = "MyTool"

    def version(self) -> str: ...

    def prices(self, case) -> dict[str, float]:
        # the tool's own unit prices, per token:
        # {"input": ..., "output": ..., "cache_read": ..., "cache_write": ..., "input@long": ...}
        # leave out anything the tool doesn't have: that becomes a "missing price", not a guess
        ...

    def costs(self, cases, mock_url) -> dict[str, float | None]:
        # send each case through the tool the way an app would, pointed at mock_url,
        # and return {case.id: the cost the tool reports}
        ...
```

```mermaid
sequenceDiagram
    participant Run as run.py
    participant Mock as mock provider
    participant Tool as your adapter
    Run->>Mock: start
    Run->>Tool: costs(cases, mock_url)
    loop each case
        Tool->>Mock: request /case/<id>/...
        Mock-->>Tool: provider-format response with that case's usage
        Tool->>Tool: let the tool compute its cost
    end
    Tool-->>Run: {case id: reported cost}
    Run->>Tool: prices(case)
    Run->>Run: expected cost, compare, write results
```

Then register it in `make_tools()` in [`run.py`](llm_cost_check/run.py).

For a JavaScript SDK, implement the `Tool` interface in [`js/src/tool.ts`](js/src/tool.ts) and add it to `TOOLS` in [`js/src/run.ts`](js/src/run.ts).

---

## Project layout

```
llm_cost_check/
  cases.py                the 14 cases: usage blocks, bills, sources
  mock_provider.py        local server speaking OpenAI, Anthropic and Gemini formats
  calls.py                one call per case with the official SDKs (used for Phoenix)
  export_cases.py         writes cases.json for the TypeScript runner
  run.py                  runs the tools, scores, prints, saves results
  tools/
    phoenix.py            starts Phoenix, sends OTLP traces, reads costs over GraphQL
    openlit_tool.py       runs OpenLIT in its own virtualenv
    openlit_worker.py     the part that runs inside that virtualenv
    langfuse_tool.py      starts Langfuse in Docker, reads costs over its API
    langfuse_worker.py    makes the calls, with the integrations Langfuse documents
    litellm_tool.py       litellm.completion() → response_cost
    genai_prices_tool.py  extract_usage() + calc_price()
js/                       the TypeScript runner for JavaScript SDKs
  src/cases.ts            reads cases.json, works out the bill
  src/modes.ts            the ways to make each call: plain, streamed, Responses API
  src/call.ts             makes the calls with the official SDKs
  src/mock-provider.ts    the same local server, in TypeScript, with streaming
  src/score.ts            compares a tool's cost with the bill
  src/run.ts              runs the tools, prints, saves results
  src/tools/langfuse.ts   Langfuse's JavaScript SDKs
cases.json                the cases, exported from cases.py
docker/langfuse.yml       the Langfuse server, pinned, localhost only
pricing/                  pinned copy of OpenLIT's price file
results/                  one JSON file per tool and version
tests/                    self-checks on the cases and on reading Langfuse's prices
```

---

## Limits

- Streaming and the OpenAI Responses API are tested for the JavaScript SDKs only. The Python runner makes plain chat calls.
- Gateway-reported cost (for example `usage.cost` from routers) isn't covered yet.
- tokencost was considered and left out: its built-in prices cover none of these models, and it fills them from LiteLLM's list, so it would re-test LiteLLM.
- traceroot, Helicone and SigNoz run as servers and need Docker; their adapters are next.
- Langfuse is tested self-hosted. Langfuse Cloud may run a different version.

Found a case a tool gets wrong? Open an issue with the provider's usage block and the doc that says how it's billed.

## License

MIT
