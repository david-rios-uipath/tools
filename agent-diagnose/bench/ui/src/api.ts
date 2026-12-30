import { z } from "zod";

// The key comes from the link the server printed once, then from this browser's storage for this origin only.
const fromLink = new URLSearchParams(location.hash.replace(/^#/, "")).get("key");
if (fromLink != null && fromLink !== "") {
  localStorage.setItem("bench-key", fromLink);
  history.replaceState(null, "", location.pathname + "#/");
}
const key = fromLink ?? localStorage.getItem("bench-key") ?? "";

const Status = z.enum(["queued", "running", "passed", "failed", "not verified", "interrupted"]);
export type Status = z.infer<typeof Status>;
const Pins = z.object({ cli: z.string(), skills: z.string().nullable(), sdk: z.string(), claude: z.string() });
export type Pins = z.infer<typeof Pins>;
const Secs = z.number().nullable();
const Metrics = z.object({
  uip_calls: z.number(), fix_calls: z.number(), first_issue_errors: z.number(), uip_failed: z.number(),
  agent_s: Secs, tool_s: Secs, other_s: Secs, pair_s: Secs,
  tokens: z.object({ input: z.number(), output: z.number(), cache_read: z.number(), cache_write: z.number() }),
  by_command: z.record(z.string(), z.number()), status: Status, model: z.string().nullable(),
});
export type Metrics = z.infer<typeof Metrics>;
// Old comparisons have sides before and after; new ones have versions a, b and c, the first being the baseline.
export type Side = string;
const LEGACY: Record<string, string> = { before: "Before", after: "After" };
export const sideName = (side: Side) => LEGACY[side] ?? side.toUpperCase();
export const sidesOf = (c: Comparison): Side[] => Object.keys(c.sides);

const Run = z.object({
  side: z.string(), n: z.number(), status: Status, reason: z.string().nullable(),
  metrics: Metrics.nullable(), url: z.string().nullable(), deleted: z.boolean(),
  started: z.number().optional(), ended: z.number().optional(),
});
export type Run = z.infer<typeof Run>;
const Phase = z.object({ name: z.enum(["build", "sign_in", "runs"]), started: z.number(), ended: z.number().nullable() });
export type Phase = z.infer<typeof Phase>;
export const Comparison = z.object({
  id: z.string(), created: z.string(), prompt: z.string(), runs: z.number(), model: z.string(), timeout_s: z.number(),
  no_run: z.boolean().optional(),
  status: z.enum(["building", "running", "done", "stopped", "interrupted"]), reason: z.string().nullable(),
  sides: z.record(z.string(), Pins.extend({ tag: z.string().nullable(), resolved: Pins.nullable() })),
  runs_state: z.array(Run),
  phases: z.array(Phase).optional(),
});
export type Comparison = z.infer<typeof Comparison>;
const HeadlineRow = z.object({
  measure: z.string(), values: z.record(z.string(), z.union([z.number(), z.string()]).nullable()),
  ranges: z.record(z.string(), z.string().nullable()),
  changes: z.record(z.string(), z.string().nullable()), // every side but the first, against the first
});
export type HeadlineRow = z.infer<typeof HeadlineRow>;
const Split = z.object({ tool_s: Secs, other_s: Secs, pair_s: Secs });
export type Split = z.infer<typeof Split>;
const Segment = z.object({ kind: z.enum(["pair", "model", "tool"]), start: z.number(), end: z.number() });
export type Segment = z.infer<typeof Segment>;
const ReportData = z.object({
  sides: z.array(z.string()),
  headline: z.array(HeadlineRow),
  by_command: z.array(z.object({
    command: z.string(), calls: z.record(z.string(), z.number()), seconds: z.record(z.string(), z.number()),
  })),
  time_split: z.record(z.string(), Split),
  completed: z.record(z.string(), z.number()), trust: z.string(),
  timelines: z.partialRecord(z.string(), z.object({ n: z.number(), segments: z.array(Segment) })),
});
export type ReportData = z.infer<typeof ReportData>;
const FlagRow = z.object({ key: z.string(), values: z.record(z.string(), z.string()), differs: z.boolean() });
export type FlagRow = z.infer<typeof FlagRow>;
const BuildTail = z.record(z.string(), z.string().nullable());
export type BuildTail = z.infer<typeof BuildTail>;
export const ComparisonResponse = z.object({
  comparison: Comparison, report: ReportData, build_tail: BuildTail.optional(), flags: z.array(FlagRow).optional(),
});
export type ComparisonResponse = z.infer<typeof ComparisonResponse>;
const Summary = Comparison.pick({ id: true, created: true, prompt: true, status: true, runs: true }).extend({
  completed: z.record(z.string(), z.number()), headline_change: z.string().nullable(),
});
export type Summary = z.infer<typeof Summary>;
const PackageVersions = z.object({
  tags: z.record(z.string(), z.string()), versions: z.array(z.string()), times: z.record(z.string(), z.string()).optional(),
});
export type PackageVersions = z.infer<typeof PackageVersions>;
const Versions = z.object({ cli: PackageVersions, skills: PackageVersions, sdk: PackageVersions, claude: PackageVersions });
export type Versions = z.infer<typeof Versions>;
const Ok = z.object({ ok: z.literal(true) });
const ErrorBody = z.object({ error: z.string() });

async function call<T>(schema: z.ZodType<T>, path: string, body?: unknown): Promise<T> {
  const response = await fetch(path, body === undefined ? { headers: { "X-Bench-Key": key } } : {
    method: "POST", headers: { "Content-Type": "application/json", "X-Bench-Key": key }, body: JSON.stringify(body),
  });
  const data: unknown = await response.json().catch(() => ({}));
  if (!response.ok) {
    if (response.status === 403) {
      localStorage.removeItem("bench-key");
      throw new Error("This page has no valid key. Open the link agent-benchmark-web printed in the terminal.");
    }
    throw new Error(ErrorBody.safeParse(data).data?.error ?? `Request failed (${response.status}).`);
  }
  const parsed = schema.safeParse(data);
  if (!parsed.success) throw new Error(`The server sent an unexpected ${path} response: ${z.prettifyError(parsed.error)}`);
  return parsed.data;
}

export const api = {
  // Sets the cookie that lets img, video and link requests through.
  session: () => call(Ok, "/api/session", {}),
  versions: () => call(Versions, "/api/versions"),
  models: () => call(z.array(z.object({ value: z.string(), label: z.string() })), "/api/models"),
  list: () => call(z.array(Summary), "/api/comparisons"),
  get: (id: string) => call(ComparisonResponse, `/api/comparisons/${id}`),
  start: (inputs: unknown) => call(z.object({ id: z.string() }), "/api/comparisons", inputs),
  stop: (id: string) => call(Ok, `/api/comparisons/${id}/stop`, {}),
  deleteAutomations: (id: string) => call(z.object({ deleted: z.number(), failed: z.number() }), `/api/comparisons/${id}/delete-automations`, {}),
};

// Narrows a UI callback's string to one of the allowed values.
export const isOneOf = <T extends string>(values: readonly T[], v: string): v is T => values.some((x) => x === v);

export const messageOf = (e: unknown) => (e instanceof Error ? e.message : String(e));

export const FINAL: readonly Comparison["status"][] = ["done", "stopped", "interrupted"];
export const fileUrl = (id: string, run: Run, name: string) => `/files/${id}/${run.side}-${run.n}/${name}`;
export const seconds = (s: number | null | undefined) => (s == null ? "–" : s >= 100 ? `${Math.round(s)} s` : `${s.toFixed(1)} s`);
