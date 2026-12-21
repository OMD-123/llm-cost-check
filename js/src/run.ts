// Runs the cases through a tool's JavaScript SDK and reports where its cost differs from the bill.
//
//   npm run check            # every tool
//   npm run check langfuse   # one of them

import { mkdirSync, writeFileSync } from "node:fs";
import { CASES } from "./cases.ts";
import { startMockProvider } from "./mock-provider.ts";
import { runsOf } from "./modes.ts";
import { type Row, score } from "./score.ts";
import type { Tool } from "./tool.ts";
import { Langfuse } from "./tools/langfuse.ts";

const TOOLS: Record<string, () => Tool> = { langfuse: () => new Langfuse() };

function cell(row: Row): string {
  switch (row.status) {
    case "pass":
      return "PASS";
    case "gap":
      return `gap: no ${row.missing_price === row.model ? "model" : row.missing_price}`;
    case "not_covered":
      return "not covered";
    case "fail":
      if (row.difference_pct === null) return "no cost";
      return `FAIL ${row.difference_pct > 0 ? "+" : ""}${row.difference_pct.toFixed(1)}%`;
  }
}

const names = process.argv.length > 2 ? process.argv.slice(2) : Object.keys(TOOLS);
const tools = names.map((name) => {
  const make = TOOLS[name];
  if (!make) {
    console.error(`unknown tool "${name}"; use ${Object.keys(TOOLS).join(", ")}`);
    process.exit(2);
  }
  return make();
});

const results = new URL("../../results/", import.meta.url);
mkdirSync(results, { recursive: true });
const mock = await startMockProvider();
let allPass = true;
try {
  for (const tool of tools) {
    console.log(`Running ${tool.name} ${tool.version} ...`);
    const runs = runsOf(CASES);
    const covered = runs.filter((run) => tool.covers(run.case));
    const costs = await tool.costs(covered, mock.url);
    const rows = runs.map((run) => score(run, tool, costs.get(run.id) ?? null));

    const slug = tool.name.toLowerCase().replaceAll(" ", "-");
    const date = new Date().toISOString().slice(0, 10);
    writeFileSync(
      new URL(`${slug}-${tool.version}.json`, results),
      `${JSON.stringify({ tool: tool.name, version: tool.version, date, results: rows }, null, 2)}\n`,
    );

    console.log();
    for (const row of rows) {
      const copies = row.other_records?.length ? `  (recorded ${row.other_records.length + 1} times)` : "";
      console.log(`${`${row.case}/${row.mode}`.padEnd(44)}${cell(row).padStart(22)}${copies}`);
    }
    const passed = rows.filter((r) => r.pass).length;
    console.log(`${"matches the bill".padEnd(44)}${`${passed}/${covered.length}`.padStart(22)}`);
    if (passed < covered.length) allPass = false;
  }
} finally {
  mock.close();
}
process.exitCode = allPass ? 0 : 1;
