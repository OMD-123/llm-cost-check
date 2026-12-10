# llm-cost-check

**Does your LLM observability tool get your bill right?**

Every provider reports token usage its own way. OpenAI counts cached tokens *inside* `prompt_tokens`; Anthropic counts them *outside* `input_tokens`; Gemini reports thinking tokens *apart from* the answer. Cache writes, cache reads, reasoning and long prompts are each priced differently. A tool that mixes these up shows you the wrong cost, and you find out when the invoice arrives.

This project sends the same set of real-format provider responses through each tool, the way an app would, and checks the cost the tool shows against what the provider actually bills.

## Results

| Tool | Kind | Version | Cases matching the bill | Date |
| --- | --- | --- | --- | --- |
| [LiteLLM](https://github.com/BerriAI/litellm) | gateway / SDK cost tracking | 1.113.1 | **13 / 13** | 2026-12-10 |
| [genai-prices](https://github.com/pydantic/genai-prices) | price library (Pydantic) | 0.3.0 | **13 / 13** | 2026-12-10 |
| [Arize Phoenix](https://github.com/Arize-ai/phoenix) | tracing + observability | 22.2.0 | **12 / 13** | 2026-12-10 |
| Langfuse | tracing + observability | | not run yet | |
| traceroot | tracing + observability | | not run yet | |
| Helicone | gateway + observability | | not run yet | |
| SigNoz | tracing + observability | | not run yet | |

| Case | LiteLLM | genai-prices | Phoenix |
| --- | --- | --- | --- |
| OpenAI: plain, cache hit, reasoning, prompt over 272k | ✅ | ✅ | ✅ |
| Anthropic: plain, cache hit, 5-minute cache write | ✅ | ✅ | ✅ |
| **Anthropic: 1-hour cache write** | ✅ $0.0394 | ✅ $0.0394 | ❌ $0.0259 (−34.3%) |
| Anthropic: Haiku 5.5 over 100k only when cache reads count | ✅ | ✅ | ✅ |
| Gemini: plain, thinking tokens, cache hit, prompt over 200k | ✅ | ✅ | ✅ |

**The one miss:** Anthropic bills a 1-hour cache write at 2× the input price and a 5-minute one at 1.25×. The API reports the split (`usage.cache_creation.ephemeral_1h_input_tokens`). LiteLLM and genai-prices read it. OpenInference, the tracing layer Phoenix uses, records only the total cache-write count, so Phoenix prices every write at the 5-minute rate, and an app that relies on 1-hour caching sees cache-write spend about 37% lower than it is. Tracked upstream in [Arize-ai/openinference#4462](https://github.com/Arize-ai/openinference/issues/4462).

All three tools got the cases that commonly go wrong right: cached tokens counted once, Gemini thinking tokens included, long-prompt prices applied, and Haiku's long-prompt threshold counting cache reads.

Raw results are in [`results/`](results/).

## How it works

```
case usage block ──> local fake provider API ──> official SDK (openai / anthropic / google-genai)
                                                     │  traced by the official OpenInference instrumentor
                                                     ▼
                                        tool under test (run locally) ──> cost it computes
                                                                              │
                     provider's billing rules × the tool's own unit prices ──> expected cost ──> compare
```

- **Real code path, no API keys, no cost.** A small local server answers in each provider's real response format. Phoenix gets traces from the official SDKs and OpenInference instrumentors; LiteLLM makes its own `litellm.completion()` call and reports `response_cost`; genai-prices reads the raw response body with `extract_usage()`. Each tool sees exactly what it would see from a live call.
- **Fair to the tool.** The expected cost uses the tool's *own* price table. A tool is judged on its arithmetic and billing rules, not on whether its price list is up to date.
- **Every rule is sourced.** Each case links to the provider document that defines how it is billed ([`cases.py`](llm_cost_check/cases.py)).
- **Cases are self-checked.** [`tests/test_cases.py`](tests/test_cases.py) checks that every case bills each token exactly once and that long-prompt cases sit on the right side of the threshold, so a typo can't look like a tool bug.

## The cases

| Provider | Model | Cases |
| --- | --- | --- |
| OpenAI | gpt-6.1-sol | plain, cache hit, reasoning, prompt over 272k |
| Anthropic | claude-sonnet-5-5, claude-haiku-5-5 | plain, cache hit, 5-minute write, 1-hour write, long prompt only counting cache reads |
| Gemini | gemini-3.5-flash, gemini-3.1-pro-preview | plain, thinking tokens, cache hit, prompt over 200k |

## Run it

Needs Python 3.10+ and [uv](https://docs.astral.sh/uv/).

```sh
uv venv .venv && uv pip install --python .venv -e .
uv venv .tools/phoenix-venv && uv pip install --python .tools/phoenix-venv arize-phoenix==22.2.0
python -m unittest discover -s tests -t .      # check the cases
python -m llm_cost_check.run                   # every tool; or name some: run litellm genai-prices
```

Every tool runs offline with the prices shipped in its version (`LITELLM_LOCAL_MODEL_COST_MAP=True` for LiteLLM). Phoenix also has its startup downloads and price updates turned off (`PHOENIX_ALLOW_EXTERNAL_RESOURCES=false`, `PHOENIX_DISABLE_MODEL_COST_AUTO_UPDATE=true`). So a run is repeatable. Phoenix takes a few minutes to start the first time.

## Next

- Langfuse, traceroot, Helicone and SigNoz adapters
- Streaming responses, the OpenAI Responses API, gateway-reported cost (`usage.cost`)
- A results page

Found a case a tool gets wrong? Open an issue with the provider's usage block and the doc that says how it's billed.

## License

MIT
