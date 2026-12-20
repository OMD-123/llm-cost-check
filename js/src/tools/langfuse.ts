// Langfuse, through the JavaScript integrations its guides document:
//
// - OpenAI: observeOpenAI() from @langfuse/openai
// - Anthropic: AnthropicInstrumentation from OpenInference
//
// Its docs have no JavaScript guide for the Google GenAI SDK, so the Gemini cases are skipped.
// The server is the same Docker stack the Python runner uses.

import { execFile } from "node:child_process";
import { setTimeout as sleep } from "node:timers/promises";
import { fileURLToPath } from "node:url";
import { promisify } from "node:util";
import Anthropic from "@anthropic-ai/sdk";
import { AnthropicInstrumentation } from "@arizeai/openinference-instrumentation-anthropic";
import { observeOpenAI } from "@langfuse/openai";
import { isDefaultExportSpan, LangfuseSpanProcessor } from "@langfuse/otel";
import { startActiveObservation } from "@langfuse/tracing";
import { NodeSDK } from "@opentelemetry/sdk-node";
import OpenAI from "openai";
import { type Case, MissingPrice, type Prices } from "../cases.ts";
import type { OtherRecord, Tool } from "../tool.ts";

const run = promisify(execFile);

const SERVER_VERSION = "4.101.0";
const COMPOSE = fileURLToPath(new URL("../../../docker/langfuse.yml", import.meta.url));
const URL_BASE = "http://127.0.0.1:3100";
// Throwaway keys, set in docker/langfuse.yml.
const PUBLIC_KEY = "pk-lf-llm-cost-check";
const SECRET_KEY = "sk-lf-llm-cost-check";

// The name the documented integration gives its record. The Anthropic SDK can add one of its own.
const RECORDED_BY = { openai: undefined, anthropic: "Anthropic Messages", gemini: undefined };

const PRICE_NAMES: Record<string, string[]> = {
  input: ["input"],
  output: ["output"],
  cache_read: ["input_cached_tokens", "input_cache_read"],
  cache_write: ["input_cache_creation", "cache_creation_input_tokens"],
};

export interface PricingTier {
  isDefault: boolean;
  conditions?: Record<string, unknown>[];
  prices: Record<string, number>;
}

interface Model {
  matchPattern: string;
  pricingTiers: PricingTier[];
}

interface Generation {
  name: string;
  totalCost: number | null;
  usageDetails: Record<string, number>;
}

/**
 * One model's prices, from its pricing tiers. The default tier gives the normal prices, and a
 * tier whose only condition is a token count gives the long-prompt ones. Tiers for other
 * service levels don't apply here.
 */
export function unitPrices(tiers: PricingTier[]): Prices {
  const prices: Prices = {};
  for (const tier of tiers) {
    const conditions = tier.conditions ?? [];
    const [only] = conditions;
    const isLong = conditions.length === 1 && only !== undefined && "usageDetailPattern" in only;
    if (!tier.isDefault && !isLong) continue;
    for (const [ours, theirs] of Object.entries(PRICE_NAMES)) {
      const found = new Set(theirs.map((n) => tier.prices[n]).filter((p) => p !== undefined));
      if (found.size > 1) throw new Error(`Langfuse lists different ${ours} prices: ${[...found]}`);
      for (const price of found) prices[tier.isDefault ? ours : `${ours}@long`] = price;
    }
  }
  return prices;
}

async function compose(...args: string[]): Promise<void> {
  await run("docker", ["compose", "-f", COMPOSE, ...args], {
    env: { ...process.env, LANGFUSE_VERSION: SERVER_VERSION },
    maxBuffer: 32 * 1024 * 1024,
  });
}

async function get<T>(path: string, params: Record<string, string>): Promise<T> {
  const res = await fetch(`${URL_BASE}${path}?${new URLSearchParams(params)}`, {
    headers: { authorization: `Basic ${btoa(`${PUBLIC_KEY}:${SECRET_KEY}`)}` },
    signal: AbortSignal.timeout(20_000),
  });
  if (!res.ok) throw new Error(`GET ${path}: ${res.status} ${await res.text()}`);
  return (await res.json()) as T;
}

/** Calls `check` until it returns true. Returns whether it did before the time ran out. */
async function until(seconds: number, check: () => Promise<boolean>): Promise<boolean> {
  const deadline = Date.now() + seconds * 1000;
  while (Date.now() < deadline) {
    if (await check()) return true;
    await sleep(3000);
  }
  return false;
}

export class Langfuse implements Tool {
  readonly name = "Langfuse JS";
  readonly version = SERVER_VERSION;
  #models: Model[] = [];
  #others = new Map<string, OtherRecord[]>();

  covers(c: Case): boolean {
    return c.provider !== "gemini";
  }

  prices(c: Case): Prices {
    const model = this.#findModel(c);
    if (!model) throw new MissingPrice(c.model);
    return unitPrices(model.pricingTiers);
  }

  otherRecords(c: Case): OtherRecord[] {
    return this.#others.get(c.id) ?? [];
  }

  async costs(cases: Case[], mockUrl: string): Promise<Map<string, number | null>> {
    try {
      await compose("up", "-d");
      const ready = await until(600, async () => {
        const res = await fetch(`${URL_BASE}/api/public/ready`).catch(() => undefined);
        return res?.ok ?? false;
      });
      if (!ready) throw new Error("Langfuse did not start within 10 minutes");
      await this.#waitForModels(cases);
      return await this.#readCosts(cases, await this.#send(cases, mockUrl));
    } finally {
      await compose("down", "--volumes");
    }
  }

  #findModel(c: Case): Model | undefined {
    return this.#models.find(({ matchPattern: p }) =>
      p.startsWith("(?i)") ? new RegExp(p.slice(4), "i").test(c.model) : new RegExp(p).test(c.model),
    );
  }

  /**
   * A new server starts with an old price list and loads the current one soon after. A trace
   * that arrives before its model's price is stored with no cost for good.
   */
  async #waitForModels(cases: Case[]): Promise<void> {
    await until(120, async () => {
      const before = this.#models.length;
      const models: Model[] = [];
      for (let page = 1, pages = 1; page <= pages; page++) {
        const body = await get<{ data: Model[]; meta: { totalPages: number } }>(
          "/api/public/models",
          { page: String(page), limit: "100" },
        );
        models.push(...body.data);
        pages = body.meta.totalPages;
      }
      this.#models = models;
      return models.length === before && cases.every((c) => this.#findModel(c));
    });
    // One missing model is a real gap in the price list. All of them missing is a broken setup.
    if (!cases.some((c) => this.#findModel(c))) {
      throw new Error("Langfuse did not load its default prices; see the worker container's log");
    }
  }

  /** Makes each call inside its own trace. Returns case id -> trace id. */
  async #send(cases: Case[], mockUrl: string): Promise<Map<string, string>> {
    // Set up as in https://langfuse.com/integrations/model-providers/anthropic-js
    const instrumentation = new AnthropicInstrumentation();
    instrumentation.manuallyInstrument(Anthropic);
    const sdk = new NodeSDK({
      spanProcessors: [
        new LangfuseSpanProcessor({
          baseUrl: URL_BASE,
          publicKey: PUBLIC_KEY,
          secretKey: SECRET_KEY,
          shouldExportSpan: ({ otelSpan }) =>
            isDefaultExportSpan(otelSpan) ||
            otelSpan.instrumentationScope.name === "@arizeai/openinference-instrumentation-anthropic",
        }),
      ],
      instrumentations: [instrumentation],
    });
    sdk.start();

    const traces = new Map<string, string>();
    try {
      for (const c of cases) {
        const base = `${mockUrl}/case/${c.id}`;
        await startActiveObservation(c.id, async (span) => {
          traces.set(c.id, span.traceId);
          const messages = [{ role: "user" as const, content: "hi" }];
          if (c.provider === "openai") {
            const client = observeOpenAI(
              new OpenAI({ apiKey: "test", baseURL: `${base}/v1`, maxRetries: 0 }),
            );
            await client.chat.completions.create({ model: c.model, messages });
          } else {
            const client = new Anthropic({ apiKey: "test", baseURL: base, maxRetries: 0 });
            await client.messages.create({ model: c.model, max_tokens: 64, messages });
          }
        });
      }
    } finally {
      await sdk.shutdown(); // sends what is still queued
    }
    return traces;
  }

  async #readCosts(cases: Case[], traces: Map<string, string>): Promise<Map<string, number | null>> {
    const read = (c: Case) => this.#generations(traces.get(c.id)!);
    await until(90, async () => {
      const all = await Promise.all(cases.map(read));
      return all.every((found) => found.length > 0 && found.every((g) => g.totalCost !== null));
    });
    await sleep(5000); // let a late second record arrive

    const costs = new Map<string, number | null>();
    for (const c of cases) {
      const found = await read(c);
      if (process.env.LLM_COST_CHECK_DEBUG) console.log(c.id, JSON.stringify(found));
      const wanted = RECORDED_BY[c.provider];
      const [ours, ...extra] = found.filter((g) => wanted === undefined || g.name === wanted);
      if (!ours || extra.length > 0) {
        throw new Error(`expected one generation for ${c.id}, got ${found.map((g) => g.name)}`);
      }
      costs.set(c.id, ours.totalCost);
      this.#others.set(
        c.id,
        found.filter((g) => g !== ours).map((g) => ({ name: g.name, tool_usd: g.totalCost })),
      );
    }
    return costs;
  }

  async #generations(traceId: string): Promise<Generation[]> {
    const body = await get<{
      data: { name: string; totalCost?: number | string | null; usageDetails?: Record<string, number> }[];
    }>("/api/public/v2/observations", {
      traceId,
      type: "GENERATION",
      fields: "core,basic,model,usage",
    });
    return body.data.map((g) => ({
      name: g.name,
      totalCost: g.totalCost == null ? null : Number(g.totalCost),
      usageDetails: g.usageDetails ?? {},
    }));
  }
}
