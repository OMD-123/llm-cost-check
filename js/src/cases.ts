// The shared cases. They are edited in llm_cost_check/cases.py and exported to cases.json,
// so the Python and TypeScript runners always test the same thing.

import { readFileSync } from "node:fs";

export type Provider = "openai" | "anthropic" | "gemini";

export interface Charge {
  tokens: number;
  /** Token type in the tool's price table, with "@long" for long-prompt prices. */
  price: string;
  multiplier: number;
}

export interface Case {
  id: string;
  provider: Provider;
  model: string;
  title: string;
  /** The usage block, exactly as the provider's API returns it. */
  usage: Record<string, unknown>;
  bill: Charge[];
  prompt_length: number;
  source: string;
  tags: string[];
}

/** A tool's own unit prices, in dollars per token. */
export type Prices = Record<string, number>;

export class MissingPrice extends Error {
  constructor(readonly price: string) {
    super(`no price for ${price}`);
  }
}

export const CASES: Case[] = JSON.parse(
  readFileSync(new URL("../../cases.json", import.meta.url), "utf8"),
);

/**
 * What the provider bills, using the tool's own unit prices. A missing price is an error,
 * so a case is never scored against a made-up one.
 */
export function expectedCost(c: Case, prices: Prices): number {
  return c.bill.reduce((sum, charge) => {
    const price = prices[charge.price];
    if (price === undefined) throw new MissingPrice(charge.price);
    return sum + charge.tokens * price * charge.multiplier;
  }, 0);
}
