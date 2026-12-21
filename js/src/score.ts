import { expectedCost, MissingPrice } from "./cases.ts";
import type { Mode, Run } from "./modes.ts";
import type { OtherRecord, Tool } from "./tool.ts";

const TOLERANCE = 1e-9; // dollars; anything above is a real difference, not float noise

/** One line of a results file: the Python runner's fields, and the mode. */
export interface Row {
  case: string;
  mode: Mode;
  provider: string;
  model: string;
  title: string;
  source: string;
  status: "pass" | "fail" | "gap" | "not_covered";
  missing_price?: string;
  expected_usd: number | null;
  tool_usd: number | null;
  difference_pct: number | null;
  pass: boolean;
  other_records?: OtherRecord[];
}

const round = (n: number, digits: number) => Number(n.toFixed(digits));

export function score(run: Run, tool: Pick<Tool, "covers" | "prices" | "otherRecords">, got: number | null): Row {
  const c = run.case;
  const row: Row = {
    case: c.id,
    mode: run.mode,
    provider: c.provider,
    model: c.model,
    title: c.title,
    source: c.source,
    status: "not_covered",
    expected_usd: null,
    tool_usd: got === null ? null : round(got, 10),
    difference_pct: null,
    pass: false,
  };
  if (!tool.covers(c)) return row;
  const others = tool.otherRecords(run);
  if (others.length > 0) row.other_records = others;

  let expected: number;
  try {
    expected = expectedCost(c, tool.prices(c));
  } catch (error) {
    if (!(error instanceof MissingPrice)) throw error;
    return { ...row, status: "gap", missing_price: error.price };
  }
  const pass = got !== null && Math.abs(got - expected) <= TOLERANCE;
  return {
    ...row,
    status: pass ? "pass" : "fail",
    expected_usd: round(expected, 10),
    difference_pct: got === null || expected === 0 ? null : round(((got - expected) / expected) * 100, 2),
    pass,
  };
}
