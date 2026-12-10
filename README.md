# llm-cost-check

**Does your LLM observability tool get your bill right?**

Every provider reports token usage its own way. OpenAI counts cached tokens *inside* `prompt_tokens`; Anthropic counts them *outside* `input_tokens`; Gemini reports thinking tokens *apart from* the answer. Cache writes, cache reads, reasoning and long prompts are each priced differently. A tool that mixes these up shows you the wrong cost, and you find out when the invoice arrives.

This project sends the same set of real-format provider responses through each tool, the way an app would, and checks the cost the tool shows against what the provider actually bills.

## Results

Run on 2026-12-10, 14 cases. **Wrong cost** means the tool broke a billing rule. **Missing price** means its price list has no price for that model or token type, so it can't bill the call correctly; that is counted apart and never as a pass.

| Tool | Kind | Version | Matches the bill | Wrong cost | Missing price |
| --- | --- | --- | --- | --- | --- |
| [LiteLLM](https://github.com/BerriAI/litellm) | gateway / SDK cost tracking | 1.113.1 | **14 / 14** | 0 | 0 |
| [genai-prices](https://github.com/pydantic/genai-prices) | price library (Pydantic) | 0.3.0 | **14 / 14** | 0 | 0 |
| [Arize Phoenix](https://github.com/Arize-ai/phoenix) | tracing + observability | 22.2.0 | **13 / 14** | 1 | 0 |
| [OpenLIT](https://github.com/openlit/openlit) | OpenTelemetry SDK + observability | 1.45.0 | **3 / 14** | 2 | 9 |
| Langfuse, traceroot, Helicone, SigNoz | | | not run yet | | |

| Case | LiteLLM | genai-prices | Phoenix | OpenLIT |
| --- | --- | --- | --- | --- |
| OpenAI: plain, cache hit, reasoning, prompt over 272k | ✅ | ✅ | ✅ | no price for the model |
| Anthropic: plain, cache hit, 5-minute cache write | ✅ | ✅ | ✅ | ✅ |
| **Anthropic: 1-hour cache write** (bill $0.0394) | ✅ | ✅ | ❌ $0.0259 (−34.3%) | ❌ $0.0259 (−34.3%) |
| Anthropic: Haiku 5.5 over 100k only when cache reads count (bill $0.0305) | ✅ | ✅ | ✅ | no long-prompt price; shows $0.0061 |
| Gemini Flash: plain, thinking tokens, cache hit | ✅ | ✅ | ✅ | no price for the model |
| **Gemini Pro: thinking tokens** (bill $0.0220) | ✅ | ✅ | ✅ | ❌ $0.0076 (−65.5%) |
| Gemini Pro: prompt over 200k (bill $1.0180) | ✅ | ✅ | ✅ | no long-prompt price; shows $0.5120 |

### What goes wrong

**1-hour cache writes priced at the 5-minute rate (Phoenix, OpenLIT).** Anthropic bills a 1-hour cache write at 2× the input price and a 5-minute one at 1.25×, and reports the split in `usage.cache_creation.ephemeral_1h_input_tokens`. LiteLLM and genai-prices read it. OpenInference (the tracing layer Phoenix uses) and OpenLIT keep only the total, so every write is priced at the 5-minute rate: cache-write spend shows about 37% lower than it is. Tracked for OpenInference in [Arize-ai/openinference#4462](https://github.com/Arize-ai/openinference/issues/4462); still the case on OpenLIT `main`.

**Gemini thinking tokens left out (OpenLIT 1.45.0).** Google bills thinking at the output rate. OpenLIT records `reasoning_tokens` on the span but prices only the answer tokens. Fixed on `main` in [openlit/openlit#1694](https://github.com/openlit/openlit/pull/1694), but not yet released: 1.45.0 (Aug 2026) is still the newest version on PyPI.

**No long-prompt prices (OpenLIT).** Its price format has one price per token type, so prompts over a model's long-context threshold are billed at the short-prompt rate: here 80% low on Haiku 5.5 and 50% low on Gemini 3.1 Pro.

### Also found along the way

- **OpenLIT price list:** it has Sonnet 5.5 cache reads at $0.20 per million tokens; Anthropic charges $0.10. Since the test uses each tool's own prices, this doesn't show in the table, but a real cache-heavy Sonnet 5.5 app would see cache reads at twice their cost. It also has no prices for `gpt-6.1-sol` or `gemini-3.5-flash`, so those calls show $0.
- **OpenLIT on Windows:** 1.45.0 reads an absolute `pricing_json` path such as `C:\prices.json` as a URL, fails to fetch it, and prices every call at $0. Fixed on `main`, not yet released. The test passes a relative path to work around it.

Raw results, with every expected and reported cost, are in [`results/`](results/).

## How it works

```
case usage block ──> local fake provider API ──> official SDK (openai / anthropic / google-genai)
                                                     │  traced by the official OpenInference instrumentor
                                                     ▼
                                        tool under test (run locally) ──> cost it computes
                                                                              │
                     provider's billing rules × the tool's own unit prices ──> expected cost ──> compare
```

- **Real code path, no API keys, no cost.** A small local server answers in each provider's real response format. Phoenix gets traces from the official SDKs and OpenInference instrumentors; OpenLIT instruments the same SDKs and puts `gen_ai.usage.cost` on each span; LiteLLM makes its own `litellm.completion()` call and reports `response_cost`; genai-prices reads the raw response body with `extract_usage()`. Each tool sees exactly what it would see from a live call.
- **Fair to the tool.** The expected cost uses the tool's *own* price table. A tool is judged on its arithmetic and billing rules, not on whether its price list is up to date. When it has no price at all for what the bill needs, the case is a *missing price*, never a pass.
- **Every rule is sourced.** Each case links to the provider document that defines how it is billed ([`cases.py`](llm_cost_check/cases.py)).
- **Cases are self-checked.** [`tests/test_cases.py`](tests/test_cases.py) checks that every case bills each token exactly once and that long-prompt cases sit on the right side of the threshold, so a typo can't look like a tool bug.

## The cases

| Provider | Model | Cases |
| --- | --- | --- |
| OpenAI | gpt-6.1-sol | plain, cache hit, reasoning, prompt over 272k |
| Anthropic | claude-sonnet-5-5, claude-haiku-5-5 | plain, cache hit, 5-minute write, 1-hour write, long prompt only counting cache reads |
| Gemini | gemini-3.5-flash, gemini-3.1-pro-preview | plain, thinking tokens (Flash and Pro), cache hit, prompt over 200k |

## Run it

Needs Python 3.10+ and [uv](https://docs.astral.sh/uv/).

```sh
uv venv .venv && uv pip install --python .venv -e .
uv venv .tools/phoenix-venv && uv pip install --python .tools/phoenix-venv arize-phoenix==22.2.0
uv venv .tools/openlit-venv && uv pip install --python .tools/openlit-venv openlit==1.45.0 openai anthropic google-genai
python -m unittest discover -s tests -t .      # check the cases
python -m llm_cost_check.run                   # every tool; or name some: run litellm genai-prices
```

Every tool runs offline with the prices shipped in its version (`LITELLM_LOCAL_MODEL_COST_MAP=True` for LiteLLM). OpenLIT normally downloads prices from its GitHub `main` branch at startup, so the test uses a pinned copy ([`pricing/`](pricing/)). Phoenix also has its startup downloads and price updates turned off (`PHOENIX_ALLOW_EXTERNAL_RESOURCES=false`, `PHOENIX_DISABLE_MODEL_COST_AUTO_UPDATE=true`). So a run is repeatable. Phoenix takes a few minutes to start the first time.

## Next

- Langfuse, traceroot, Helicone and SigNoz adapters (need Docker)
- tokencost: skipped for now; its built-in prices cover none of these models, and it fills them from LiteLLM's list
- Streaming responses, the OpenAI Responses API, gateway-reported cost (`usage.cost`)
- A results page

Found a case a tool gets wrong? Open an issue with the provider's usage block and the doc that says how it's billed.

## License

MIT
