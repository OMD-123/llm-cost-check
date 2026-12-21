// A local stand-in for the OpenAI and Anthropic APIs. Each case is served under /case/<id>/
// and answers with that case's usage block, so the official SDKs run their normal code path
// with no API key and no cost. Streams put the usage where the real APIs put it.

import { createServer, type IncomingMessage } from "node:http";
import type { AddressInfo } from "node:net";
import { type Case, CASES } from "./cases.ts";
import { toResponsesUsage } from "./modes.ts";

interface RequestBody {
  stream?: boolean;
  stream_options?: { include_usage?: boolean };
}

type Event = { type?: string } & Record<string, unknown>;

const now = () => Math.floor(Date.now() / 1000);

function chatCompletion(c: Case) {
  return {
    id: `chatcmpl-${c.id}`,
    object: "chat.completion",
    created: now(),
    model: c.model,
    choices: [{ index: 0, message: { role: "assistant", content: "ok" }, finish_reason: "stop" }],
    usage: c.usage,
  };
}

/** Usage is sent only on request, in a last chunk that has no choices. */
function chatCompletionStream(c: Case, includeUsage: boolean): Event[] {
  const chunk = (choices: unknown[], usage: unknown = null) => ({
    id: `chatcmpl-${c.id}`,
    object: "chat.completion.chunk",
    created: now(),
    model: c.model,
    choices,
    ...(includeUsage ? { usage } : {}),
  });
  return [
    chunk([{ index: 0, delta: { role: "assistant", content: "ok" }, finish_reason: null }]),
    chunk([{ index: 0, delta: {}, finish_reason: "stop" }]),
    ...(includeUsage ? [chunk([], c.usage)] : []),
  ];
}

function response(c: Case, done = true) {
  const message = {
    id: `msg_${c.id}`,
    type: "message",
    status: "completed",
    role: "assistant",
    content: [{ type: "output_text", text: "ok", annotations: [] }],
  };
  return {
    id: `resp_${c.id}`,
    object: "response",
    created_at: now(),
    status: done ? "completed" : "in_progress",
    model: c.model,
    output: done ? [message] : [],
    usage: done ? toResponsesUsage(c.usage) : null,
  };
}

/** The first event has no usage yet. The last one repeats the whole response, with it. */
function responseStream(c: Case): Event[] {
  const at = { item_id: `msg_${c.id}`, output_index: 0, content_index: 0 };
  return [
    { type: "response.created", sequence_number: 0, response: response(c, false) },
    { type: "response.output_text.delta", sequence_number: 1, ...at, delta: "ok", logprobs: [] },
    { type: "response.completed", sequence_number: 2, response: response(c) },
  ];
}

function anthropicMessage(c: Case) {
  return {
    id: `msg_${c.id}`,
    type: "message",
    role: "assistant",
    model: c.model,
    content: [{ type: "text", text: "ok" }],
    stop_reason: "end_turn",
    stop_sequence: null,
    usage: c.usage,
  };
}

/**
 * The input counts come first, with a placeholder output count. The real output count comes at
 * the end, with the cache totals again but not their 5-minute / 1-hour split.
 */
function anthropicStream(c: Case): Event[] {
  const { output_tokens, cache_creation: _split, ...input } = c.usage;
  const start = { ...anthropicMessage(c), content: [], stop_reason: null, usage: { ...c.usage, output_tokens: 1 } };
  return [
    { type: "message_start", message: start },
    { type: "content_block_start", index: 0, content_block: { type: "text", text: "" } },
    { type: "content_block_delta", index: 0, delta: { type: "text_delta", text: "ok" } },
    { type: "content_block_stop", index: 0 },
    {
      type: "message_delta",
      delta: { stop_reason: "end_turn", stop_sequence: null },
      usage: { ...input, output_tokens },
    },
    { type: "message_stop" },
  ];
}

/** Server-sent events. Chat Completions doesn't name its events, and ends with [DONE]. */
function sse(events: Event[]): string {
  const lines = events.map((e) => `${e.type ? `event: ${e.type}\n` : ""}data: ${JSON.stringify(e)}\n\n`);
  return lines.join("") + (events[0]?.type ? "" : "data: [DONE]\n\n");
}

function answer(c: Case, path: string, request: RequestBody): unknown | Event[] {
  if (path.endsWith("/responses")) return request.stream ? responseStream(c) : response(c);
  if (path.endsWith("/chat/completions")) {
    const includeUsage = request.stream_options?.include_usage ?? false;
    return request.stream ? chatCompletionStream(c, includeUsage) : chatCompletion(c);
  }
  if (path.endsWith("/messages")) return request.stream ? anthropicStream(c) : anthropicMessage(c);
  return undefined;
}

async function readJson(req: IncomingMessage): Promise<RequestBody> {
  let text = "";
  for await (const part of req) text += part;
  return text ? JSON.parse(text) : {};
}

export interface MockProvider {
  url: string;
  close(): void;
}

export async function startMockProvider(): Promise<MockProvider> {
  const server = createServer(async (req, res) => {
    const request = await readJson(req);
    const path = (req.url ?? "").split("?")[0]!;
    const [, prefix, id] = path.split("/");
    const found = prefix === "case" ? CASES.find((c) => c.id === id) : undefined;
    const body = found && answer(found, path, request);
    if (Array.isArray(body)) {
      res.writeHead(200, { "content-type": "text/event-stream" }).end(sse(body));
      return;
    }
    res.writeHead(body ? 200 : 404, { "content-type": "application/json" });
    res.end(JSON.stringify(body ?? { error: { message: `nothing at ${path}` } }));
  });
  await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
  const { port } = server.address() as AddressInfo;
  return {
    url: `http://127.0.0.1:${port}`,
    close: () => {
      server.close();
      server.closeAllConnections();
    },
  };
}
