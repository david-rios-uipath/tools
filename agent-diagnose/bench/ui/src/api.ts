// The key comes from the link the server printed once, then from this browser's storage for this origin only.
const fromLink = new URLSearchParams(location.hash.replace(/^#/, "")).get("key");
if (fromLink) {
  localStorage.setItem("bench-key", fromLink);
  history.replaceState(null, "", location.pathname + "#/");
}
const key = fromLink ?? localStorage.getItem("bench-key") ?? "";

export type Status = "queued" | "running" | "passed" | "failed" | "not verified" | "interrupted";
export type Pins = { cli: string; skills: string | null; sdk: string; claude: string };
export type Metrics = {
  uip_calls: number; fix_calls: number; first_issue_errors: number; uip_failed: number;
  agent_s: number | null; tool_s: number | null; other_s: number | null; pair_s: number | null;
  tokens: { input: number; output: number; cache_read: number; cache_write: number };
  by_command: Record<string, number>; status: Status; model: string | null;
};
export type Run = {
  side: "before" | "after"; n: number; status: Status; reason: string | null;
  metrics: Metrics | null; url: string | null; deleted: boolean; started?: number; ended?: number;
};
export type Comparison = {
  id: string; created: string; prompt: string; runs: number; model: string; timeout_s: number; no_run?: boolean;
  status: "building" | "running" | "done" | "stopped" | "interrupted"; reason: string | null;
  sides: Record<"before" | "after", Pins & { tag: string | null; resolved: Pins | null }>;
  runs_state: Run[];
  phases?: Phase[];
};
export type HeadlineRow = {
  measure: string; before: number | string | null; after: number | string | null; change: string | null;
  before_range: string | null; after_range: string | null;
};
export type Split = { tool_s: number | null; other_s: number | null; pair_s: number | null };
export type ReportData = {
  headline: HeadlineRow[]; by_command: { command: string; before: number; after: number; before_s?: number; after_s?: number }[];
  time_split: Record<"before" | "after", Split>;
  completed: Record<"before" | "after", number>; trust: string;
  timelines: Partial<Record<"before" | "after", { n: number; segments: Segment[] }>>;
};
export type Segment = { kind: "pair" | "model" | "tool"; start: number; end: number };
export type FlagRow = { key: string; before: string; after: string; differs: boolean };
export type ComparisonResponse = { comparison: Comparison; report: ReportData; build_tail?: BuildTail; flags?: FlagRow[] };
export type Summary = Pick<Comparison, "id" | "created" | "prompt" | "status" | "runs"> & {
  completed: Record<"before" | "after", number>; headline_change: string | null;
};
export type PackageVersions = { tags: Record<string, string>; versions: string[]; times?: Record<string, string> };
export type Versions = Record<"cli" | "skills" | "sdk" | "claude", PackageVersions>;
export type Phase = { name: "build" | "sign_in" | "runs"; started: number; ended: number | null };
export type BuildTail = Record<"before" | "after", string | null>;

async function call<T>(path: string, body?: unknown): Promise<T> {
  const response = await fetch(path, body === undefined ? { headers: { "X-Bench-Key": key } } : {
    method: "POST", headers: { "Content-Type": "application/json", "X-Bench-Key": key }, body: JSON.stringify(body),
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    if (response.status === 403) {
      localStorage.removeItem("bench-key");
      throw new Error("This page has no valid key. Open the link agent-benchmark-web printed in the terminal.");
    }
    throw new Error(data.error ?? `Request failed (${response.status}).`);
  }
  return data as T;
}

export const api = {
  // Sets the cookie that lets img, video and link requests through.
  session: () => call<{ ok: true }>("/api/session", {}),
  versions: () => call<Versions>("/api/versions"),
  models: () => call<{ value: string; label: string }[]>("/api/models"),
  list: () => call<Summary[]>("/api/comparisons"),
  get: (id: string) => call<ComparisonResponse>(`/api/comparisons/${id}`),
  start: (inputs: unknown) => call<{ id: string }>("/api/comparisons", inputs),
  stop: (id: string) => call<{ ok: true }>(`/api/comparisons/${id}/stop`, {}),
  deleteAutomations: (id: string) => call<{ deleted: number; failed: number }>(`/api/comparisons/${id}/delete-automations`, {}),
};

export const FINAL = ["done", "stopped", "interrupted"];
export const fileUrl = (id: string, run: Run, name: string) => `/files/${id}/${run.side}-${run.n}/${name}`;
export const seconds = (s: number | null | undefined) => (s == null ? "–" : s >= 100 ? `${Math.round(s)} s` : `${s.toFixed(1)} s`);
