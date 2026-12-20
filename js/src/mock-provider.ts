// A local stand-in for the OpenAI and Anthropic APIs. Each case is served under /case/<id>/
// and answers with that case's usage block, so the official SDKs run their normal code path
// with no API key and no cost.

import { createServer } from "node:http";
import type { AddressInfo } from "node:net";
import { CASES, type Case } from "./cases.ts";

function body(c: Case): unknown {
  switch (c.provider) {
    case "openai":
      return {
        id: `chatcmpl-${c.id}`,
        object: "chat.completion",
        created: Math.floor(Date.now() / 1000),
        model: c.model,
        choices: [{ index: 0, message: { role: "assistant", content: "ok" }, finish_reason: "stop" }],
        usage: c.usage,
      };
    case "anthropic":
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
    case "gemini":
      return {
        candidates: [
          { content: { role: "model", parts: [{ text: "ok" }] }, finishReason: "STOP", index: 0 },
        ],
        usageMetadata: c.usage,
        modelVersion: c.model,
      };
  }
}

export interface MockProvider {
  url: string;
  close(): void;
}

export async function startMockProvider(): Promise<MockProvider> {
  const server = createServer((req, res) => {
    req.resume();
    const [, prefix, id] = (req.url ?? "").split("/");
    const found = prefix === "case" ? CASES.find((c) => c.id === id) : undefined;
    res.writeHead(found ? 200 : 404, { "content-type": "application/json" });
    res.end(JSON.stringify(found ? body(found) : { error: { message: `no case for ${req.url}` } }));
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
