# llm-cost-check

**Does your LLM observability tool get your bill right?**

Every provider reports token usage its own way. OpenAI counts cached tokens *inside* `prompt_tokens`; Anthropic counts them *outside* `input_tokens`; Gemini reports thinking tokens *apart from* the answer. Cache writes, cache reads, reasoning and long prompts are each priced differently. A tool that mixes these up shows you the wrong cost, and you find out when the invoice arrives.

This project sends the same set of real-format provider responses through each tool, the way an app would, and checks the cost the tool shows against what the provider actually bills.

## Results

| Tool | Version | Cases matching the bill | Date |
| --- | --- | --- | --- |
| Arize Phoenix | 22.2.0 | **12 / 13** | 2026-12-09 |
| Langfuse | | not run yet | |
| traceroot | | not run yet | |
| Helicone | | not run yet | |
| SigNoz | | not run yet | |

### Phoenix 22.2.0

| Case | Expected | Phoenix | Difference |
| --- | --- | --- | --- |
| OpenAI: plain, cache hit, reasoning, prompt over 272k | | | ✅ all match |
| Anthropic: plain, cache hit, 5-minute cache write | | | ✅ all match |
| Anthropic: Haiku 5.5 over 100k only when cache reads count | | | ✅ match |
| **Anthropic: 1-hour cache write** | **$0.039400** | **$0.025900** | **−34.3%** ❌ |
| Gemini: plain, thinking tokens, cache hit, prompt over 200k | | | ✅ all match |

**The miss:** Anthropic bills a 1-hour cache write at 2× the input price and a 5-minute one at 1.25×. The API reports the split (`usage.cache_creation.ephemeral_1h_input_tokens`), but OpenInference records only the total cache-write count, so Phoenix prices every write at the 5-minute rate. An app that relies on 1-hour caching sees cache-write spend about 37% lower than it is. Tracked upstream in [Arize-ai/openinference#4462](https://github.com/Arize-ai/openinference/issues/4462).

Everything else, including the cases tools commonly get wrong (cached tokens counted twice, Gemini thinking tokens dropped, long-prompt prices), Phoenix got exactly right.

Raw results: [`results/phoenix-22.2.0.json`](results/phoenix-22.2.0.json).

## How it works

```
case usage block ──> local fake provider API ──> official SDK (openai / anthropic / google-genai)
                                                     │  traced by the official OpenInference instrumentor
                                                     ▼
                                        tool under test (run locally) ──> cost it computes
                                                                              │
                     provider's billing rules × the tool's own unit prices ──> expected cost ──> compare
```

- **Real code path, no API keys, no cost.** A small local server answers in each provider's real response format, and the official SDKs are pointed at it. The tool sees exactly what it would see from a live call.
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
python -m llm_cost_check.run                   # start Phoenix, run every case, print the table
```

Phoenix runs offline with its shipped price table (`PHOENIX_ALLOW_EXTERNAL_RESOURCES=false`, `PHOENIX_DISABLE_MODEL_COST_AUTO_UPDATE=true`), so a run is repeatable.

## Next

- Langfuse, traceroot, Helicone and SigNoz adapters
- Streaming responses, the OpenAI Responses API, gateway-reported cost (`usage.cost`)
- A results page

Found a case a tool gets wrong? Open an issue with the provider's usage block and the doc that says how it's billed.

## License

MIT
