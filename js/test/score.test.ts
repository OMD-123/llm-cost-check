import assert from "node:assert/strict";
import { test } from "node:test";
import Anthropic from "@anthropic-ai/sdk";
import OpenAI from "openai";
import { CASES, expectedCost, MissingPrice, type Prices } from "../src/cases.ts";
import { callAnthropic, callOpenAI } from "../src/call.ts";
import { startMockProvider } from "../src/mock-provider.ts";
import { type Run, runsOf, toResponsesUsage } from "../src/modes.ts";
import { score } from "../src/score.ts";
import { unitPrices } from "../src/tools/langfuse.ts";

const oneHourWrite = CASES.find((c) => c.id === "anthropic-cache-write-1h")!;
const oneHourRun: Run = { id: "x", case: oneHourWrite, mode: "chat" };
const PRICES: Prices = { input: 2e-6, output: 1e-5 };
const tool = (prices: Prices, covers = true) => ({
  covers: () => covers,
  prices: () => prices,
  otherRecords: () => [],
});

test("all 14 shared cases load", () => {
  assert.equal(CASES.length, 14);
});

test("the bill is tokens x price x multiplier", () => {
  // 200 input + 9000 written for 1 hour at 2x + 300 output
  assert.ok(Math.abs(expectedCost(oneHourWrite, PRICES) - 0.0394) < 1e-12);
});

test("an unknown price is an error, not a guess", () => {
  assert.throws(() => expectedCost(oneHourWrite, { input: 2e-6 }), MissingPrice);
});

test("scores a right cost, a wrong cost, no cost, a missing price and an uncovered case", () => {
  assert.equal(score(oneHourRun, tool(PRICES), 0.0394).status, "pass");
  const wrong = score(oneHourRun, tool(PRICES), 0.0259);
  assert.equal(wrong.status, "fail");
  assert.equal(wrong.difference_pct, -34.26);
  assert.equal(score(oneHourRun, tool(PRICES), null).status, "fail");
  const gap = score(oneHourRun, tool({ input: 2e-6 }), 0.0394);
  assert.deepEqual([gap.status, gap.missing_price, gap.pass], ["gap", "output", false]);
  assert.equal(score(oneHourRun, tool(PRICES, false), null).status, "not_covered");
});

test("Langfuse's long-prompt tier is read, and other service levels are ignored", () => {
  const prices = { input: 2, output: 10, input_cached_tokens: 0.1, input_cache_read: 0.1 };
  const over = { usageDetailPattern: "input", operator: "gt", value: 200000 };
  const priority = { source: "model_parameters", key: "service_tier" };
  const read = unitPrices([
    { isDefault: false, conditions: [priority, over], prices: { input: 9, output: 9 } },
    { isDefault: false, conditions: [priority], prices: { input: 8, output: 8 } },
    { isDefault: true, conditions: [], prices },
    { isDefault: false, conditions: [over], prices: { input: 4, output: 15 } },
  ]);
  assert.deepEqual(read, { input: 2, output: 10, cache_read: 0.1, "input@long": 4, "output@long": 15 });
});

test("two names for one price must agree", () => {
  const prices = { input_cached_tokens: 0.1, input_cache_read: 0.2 };
  assert.throws(() => unitPrices([{ isDefault: true, prices }]), /different cache_read prices/);
});

test("OpenAI is called four ways, Anthropic two, and run ids are unique", () => {
  const runs = runsOf(CASES);
  const count = (p: string) => runs.filter((run) => run.case.provider === p).length;
  assert.deepEqual([count("openai"), count("anthropic"), count("gemini")], [16, 10, 5]);
  assert.equal(new Set(runs.map((run) => run.id)).size, runs.length);
});

test("in every mode, the official SDKs hand the app that case's full usage", async () => {
  const mock = await startMockProvider();
  try {
    for (const run of runsOf(CASES).filter((run) => run.case.provider !== "gemini")) {
      const base = `${mock.url}/case/${run.case.id}`;
      const options = { apiKey: "test", maxRetries: 0 };
      if (run.case.provider === "anthropic") {
        const client = new Anthropic({ ...options, baseURL: base });
        assert.deepEqual(await callAnthropic(client, run), run.case.usage, run.id);
      } else {
        const isChat = run.mode.startsWith("chat");
        const expected = isChat ? run.case.usage : toResponsesUsage(run.case.usage);
        const client = new OpenAI({ ...options, baseURL: `${base}/v1` });
        assert.deepEqual(await callOpenAI(client, run), expected, run.id);
      }
    }
  } finally {
    mock.close();
  }
});

test("a chat stream has no usage unless the app asks for it, as with OpenAI", async () => {
  const mock = await startMockProvider();
  try {
    const client = new OpenAI({ apiKey: "test", baseURL: `${mock.url}/case/openai-basic/v1` });
    const stream = await client.chat.completions.create({ model: "m", messages: [], stream: true });
    for await (const chunk of stream) assert.equal(chunk.usage, undefined);
  } finally {
    mock.close();
  }
});
