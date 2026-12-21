// The ways an app can make the same call. A provider bills them all alike, but it reports the
// token counts differently in each, so a tool can get one right and another wrong.

import type { Case, Provider } from "./cases.ts";

export type Mode =
  /** One response: Chat Completions, or Anthropic's Messages. */
  | "chat"
  /** The same call, streamed. The token counts arrive in the stream's events. */
  | "chat-stream"
  /** OpenAI's Responses API, which names the token counts differently. */
  | "responses"
  | "responses-stream";

export const MODES: Record<Provider, Mode[]> = {
  openai: ["chat", "chat-stream", "responses", "responses-stream"],
  anthropic: ["chat", "chat-stream"],
  gemini: ["chat"],
};

/** One case, called one way. */
export interface Run {
  /** The case id and the mode, such as "openai-cached/chat-stream". */
  id: string;
  case: Case;
  mode: Mode;
}

export const runsOf = (cases: Case[]): Run[] =>
  cases.flatMap((c) => MODES[c.provider].map((mode) => ({ id: `${c.id}/${mode}`, case: c, mode })));

interface ChatUsage {
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
  prompt_tokens_details?: { cached_tokens?: number; cache_write_tokens?: number };
  completion_tokens_details?: { reasoning_tokens?: number };
}

/** A Chat Completions usage block in the form the Responses API returns it. */
export function toResponsesUsage(usage: Record<string, unknown>) {
  const u = usage as unknown as ChatUsage;
  return {
    input_tokens: u.prompt_tokens,
    input_tokens_details: {
      cached_tokens: u.prompt_tokens_details?.cached_tokens ?? 0,
      cache_write_tokens: u.prompt_tokens_details?.cache_write_tokens ?? 0,
    },
    output_tokens: u.completion_tokens,
    output_tokens_details: { reasoning_tokens: u.completion_tokens_details?.reasoning_tokens ?? 0 },
    total_tokens: u.total_tokens,
  };
}
