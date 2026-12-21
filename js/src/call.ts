// Makes one call the way an app would, and returns the usage the app can see. Tools pass in
// the clients they have set up, so the calls themselves are the same for every tool.

import type Anthropic from "@anthropic-ai/sdk";
import type OpenAI from "openai";
import type { Run } from "./modes.ts";

export async function callOpenAI(client: OpenAI, { case: c, mode }: Run): Promise<unknown> {
  const messages = [{ role: "user" as const, content: "hi" }];
  let usage: unknown;
  switch (mode) {
    case "chat":
      return (await client.chat.completions.create({ model: c.model, messages })).usage;
    case "chat-stream": {
      // Without include_usage, OpenAI sends no token counts at all.
      const stream = await client.chat.completions.create({
        model: c.model,
        messages,
        stream: true,
        stream_options: { include_usage: true },
      });
      for await (const chunk of stream) usage = chunk.usage ?? usage;
      return usage;
    }
    case "responses":
      return (await client.responses.create({ model: c.model, input: "hi" })).usage;
    case "responses-stream": {
      const stream = await client.responses.create({ model: c.model, input: "hi", stream: true });
      for await (const event of stream) {
        if (event.type === "response.completed") usage = event.response.usage;
      }
      return usage;
    }
  }
}

export async function callAnthropic(client: Anthropic, { case: c, mode }: Run): Promise<unknown> {
  const request = { model: c.model, max_tokens: 64, messages: [{ role: "user" as const, content: "hi" }] };
  if (mode === "chat") return (await client.messages.create(request)).usage;
  // The SDK's helper, which puts the two halves of the usage together.
  return (await client.messages.stream(request).finalMessage()).usage;
}
