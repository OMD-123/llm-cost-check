import type { Case, Prices } from "./cases.ts";

/** Another record the tool stored for the same call, with its own cost. */
export interface OtherRecord {
  name: string;
  tool_usd: number | null;
}

/** One tool under test. A new adapter implements this and is added to TOOLS in run.ts. */
export interface Tool {
  readonly name: string;
  readonly version: string;
  /** False for cases the tool has no documented JavaScript integration for. */
  covers(c: Case): boolean;
  /** Sends each case through the tool, pointed at `mockUrl`, and returns the cost it reports. */
  costs(cases: Case[], mockUrl: string): Promise<Map<string, number | null>>;
  /** The tool's own unit prices. Throws MissingPrice if it doesn't know the model. */
  prices(c: Case): Prices;
  otherRecords(c: Case): OtherRecord[];
}
