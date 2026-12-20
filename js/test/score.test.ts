import assert from "node:assert/strict";
import { test } from "node:test";
import Anthropic from "@anthropic-ai/sdk";
import OpenAI from "openai";
import { type Case, CASES, expectedCost, MissingPrice, type Prices } from "../src/cases.ts";
import { startMockProvider } from "../src/mock-provider.ts";
import { score } from "../src/score.ts";
import { unitPrices } from "../src/tools/langfuse.ts";

const oneHourWrite = CASES.find((c) => c.id === "anthropic-cache-write-1h")!;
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
  assert.equal(score(oneHourWrite, tool(PRICES), 0.0394).status, "pass");
  const wrong = score(oneHourWrite, tool(PRICES), 0.0259);
  assert.equal(wrong.status, "fail");
  assert.equal(wrong.difference_pct, -34.26);
  assert.equal(score(oneHourWrite, tool(PRICES), null).status, "fail");
  const gap = score(oneHourWrite, tool({ input: 2e-6 }), 0.0394);
  assert.deepEqual([gap.status, gap.missing_price, gap.pass], ["gap", "output", false]);
  assert.equal(score(oneHourWrite, tool(PRICES, false), null).status, "not_covered");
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

test("the official SDKs read each case's usage from the mock provider unchanged", async () => {
  const mock = await startMockProvider();
  const messages = [{ role: "user" as const, content: "hi" }];
  const usageOf = async (c: Case): Promise<unknown> => {
    const base = `${mock.url}/case/${c.id}`;
    if (c.provider === "openai") {
      const client = new OpenAI({ apiKey: "test", baseURL: `${base}/v1`, maxRetries: 0 });
      return (await client.chat.completions.create({ model: c.model, messages })).usage;
    }
    const client = new Anthropic({ apiKey: "test", baseURL: base, maxRetries: 0 });
    return (await client.messages.create({ model: c.model, max_tokens: 64, messages })).usage;
  };
  try {
    for (const c of CASES.filter((c) => c.provider !== "gemini")) {
      assert.deepEqual(await usageOf(c), c.usage, c.id);
    }
  } finally {
    mock.close();
  }
});
