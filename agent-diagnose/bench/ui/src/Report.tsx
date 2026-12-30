import {
  Alert, AlertDescription, AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent,
  AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle, AlertDialogTrigger,
  Button, Card, CardContent, CardHeader, CardTitle, Table, TableBody, TableCell, TableHead, TableHeader, TableRow,
} from "@uipath/apollo-wind";
import { Lock } from "lucide-react";
import { useState } from "react";
import { api, fileUrl, seconds, type ComparisonResponse, type HeadlineRow, type Pins, type ReportData, type Segment } from "./api";
import { StatusBadge } from "./StatusBadge";
import { Watch } from "./Watch";
import { Flags } from "./Flags";
import { Badge, Select, SelectContent, SelectItem, SelectTrigger, SelectValue, ToggleGroup, ToggleGroupItem, Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from "@uipath/apollo-wind";

const SPLIT = {
  tool_s: { label: "Running tools", color: "var(--chart-1)" },
  other_s: { label: "Model thinking and writing", color: "var(--chart-2)" },
  pair_s: { label: "Pairing and opening", color: "var(--chart-3)" },
};

function phrase(row: HeadlineRow | undefined, more: string, less: string, noun: string) {
  if (!row?.change) return null;
  const n = parseInt(row.change.replace(/[+%]/g, ""), 10);
  if (n === 0) return `the same ${noun}`;
  return `${Math.abs(n)}% ${n < 0 ? less : more} ${noun}`;
}

// Every headline measure is better when lower, so a negative change is an improvement.
function Change({ value }: { value: string | null }) {
  if (!value) return <>–</>;
  const n = parseFloat(value.replace("%", ""));
  if (!n) return <Badge variant="secondary">{value} same</Badge>;
  return <Badge variant={n < 0 ? "success" : "error"}>{value} {n < 0 ? "less" : "more"}</Badge>;
}

export function conclusion({ report, comparison }: ComparisonResponse) {
  const calls = report.headline.find((h) => h.measure === "uip calls");
  const time = report.headline.find((h) => h.measure === "Agent time");
  const parts = [phrase(calls, "more", "fewer", "uip calls"), phrase(time, "more", "less", "agent time")].filter(Boolean);
  if (!parts.length) return "Nothing to compare yet: a side has no completed runs.";
  return `After used ${parts.join(" and ")} than before (medians of ${comparison.runs} runs per side).`;
}

const KIND = { tool: "tool_s", model: "other_s", pair: "pair_s" } as const;

type Row = { label: string; side: string; segments: Segment[] };

// Horizontal bars of colored segments on one shared time axis, with Apollo tooltips.
function Bars({ rows }: { rows: Row[] }) {
  if (!rows.length) return <p className="text-sm text-muted-foreground">No completed runs to show.</p>;
  const span = Math.max(...rows.map((r) => r.segments.at(-1)?.end ?? 0), 1);
  const step = [10, 15, 30, 60, 120].find((t) => span / t <= 8) ?? 300;
  const ticks = Array.from({ length: Math.floor(span / step) + 1 }, (_, i) => i * step);
  return (
    <TooltipProvider delayDuration={0}>
      <div className="flex flex-col gap-2">
        {rows.map((row) => (
          <div key={row.label} className="grid grid-cols-[7rem_1fr] items-center gap-2">
            <span className="text-sm">{row.label}</span>
            <div className="relative h-6 rounded bg-muted">
              {row.segments.map((seg, i) => {
                const kind = SPLIT[KIND[seg.kind]];
                return (
                  <Tooltip key={i}>
                    <TooltipTrigger asChild>
                      <div data-testid="segment" className="absolute inset-y-0 hover:opacity-80"
                        style={{ left: `${(seg.start / span) * 100}%`, width: `${((seg.end - seg.start) / span) * 100}%`, background: kind.color }} />
                    </TooltipTrigger>
                    <TooltipContent>
                      <div className="font-medium">{kind.label}: {seconds(seg.end - seg.start)}</div>
                      <div>{row.side}, from {seconds(seg.start)} to {seconds(seg.end)}</div>
                    </TooltipContent>
                  </Tooltip>
                );
              })}
            </div>
          </div>
        ))}
        <div className="grid grid-cols-[7rem_1fr] gap-2">
          <span />
          <div className="relative h-4 text-xs text-muted-foreground">
            {ticks.map((t) => (
              <span key={t} className="absolute -translate-x-1/2 whitespace-nowrap" style={{ left: `${(t / span) * 100}%` }}>{t} s</span>
            ))}
          </div>
        </div>
        <div className="flex flex-wrap gap-4 text-sm">
          {Object.values(SPLIT).map((k) => (
            <span key={k.label} className="flex items-center gap-1.5"><span className="size-2.5 rounded-sm" style={{ background: k.color }} />{k.label}</span>
          ))}
        </div>
      </div>
    </TooltipProvider>
  );
}

const SIDE_NAME = { before: "Before", after: "After" } as const;

function timelineRows(timelines: ReportData["timelines"]): Row[] {
  return (["before", "after"] as const).flatMap((s) => {
    const t = timelines[s];
    return t ? [{ label: `${SIDE_NAME[s]}, run ${t.n}`, side: SIDE_NAME[s], segments: t.segments }] : [];
  });
}

// Totals as three segments in a row: tools, then model, then pairing.
function totalRows(split: ReportData["time_split"]): Row[] {
  return (["before", "after"] as const).flatMap((s) => {
    let at = 0;
    const segments = (["tool", "model", "pair"] as const).flatMap((kind) => {
      const value = split[s][KIND[kind]];
      if (!value) return [];
      const seg = { kind, start: at, end: at + value };
      at += value;
      return [seg];
    });
    return segments.length ? [{ label: SIDE_NAME[s], side: SIDE_NAME[s], segments }] : [];
  });
}

// Run URLs come from the agent's container: link only to real automation pages.
function automationUrl(url: string | null) {
  try {
    const u = new URL(url ?? "");
    return u.protocol === "https:" && u.hostname === "maestro.alpha.uipath.com" && u.pathname.startsWith("/automations/") ? u.href : null;
  } catch {
    return null;
  }
}

const KINDS = { all: "All", uip: "uip commands", mcp: "MCP tools" } as const;

type CommandRow = ReportData["by_command"][number];

const SORTS = { most: "Most first", least: "Least first", change: "Biggest change", name: "Name" } as const;

type Sides = (r: CommandRow) => [number, number];

function sortRows(rows: CommandRow[], sort: keyof typeof SORTS, sides: Sides) {
  const key = (r: CommandRow) => {
    const [b, a] = sides(r);
    return sort === "least" ? Math.max(b, a) : sort === "change" ? -Math.abs(a - b) : -Math.max(b, a);
  };
  return [...rows].sort((x, y) => (sort === "name" ? 0 : key(x) - key(y)) || x.command.localeCompare(y.command));
}

function KindFilter({ rows, sides, label, children }: {
  rows: CommandRow[]; sides: Sides; label: string; children: (shown: CommandRow[]) => React.ReactNode;
}) {
  const [kind, setKind] = useState<keyof typeof KINDS>("all");
  const [sort, setSort] = useState<keyof typeof SORTS>("most");
  const isMcp = (c: string) => c.startsWith("MCP ");
  const count = { all: rows.length, uip: rows.filter((r) => !isMcp(r.command)).length, mcp: rows.filter((r) => isMcp(r.command)).length };
  const shown = sortRows(rows.filter((r) => kind === "all" || (kind === "mcp") === isMcp(r.command)), sort, sides);
  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <ToggleGroup type="single" variant="outline" size="sm" value={kind} onValueChange={(v) => v && setKind(v as keyof typeof KINDS)}>
          {(Object.keys(KINDS) as (keyof typeof KINDS)[]).map((k) => (
            <ToggleGroupItem key={k} value={k}>{KINDS[k]} ({count[k]})</ToggleGroupItem>
          ))}
        </ToggleGroup>
        <Select value={sort} onValueChange={(v) => setSort(v as keyof typeof SORTS)}>
          <SelectTrigger className="h-8 w-40" aria-label={label}><SelectValue /></SelectTrigger>
          <SelectContent>
            {(Object.keys(SORTS) as (keyof typeof SORTS)[]).map((k) => <SelectItem key={k} value={k}>{SORTS[k]}</SelectItem>)}
          </SelectContent>
        </Select>
      </div>
      {children(shown)}
    </div>
  );
}

function ByCommand({ rows }: { rows: CommandRow[] }) {
  return (
    <KindFilter rows={rows} label="Sort calls" sides={(r) => [r.before, r.after]}>
      {(shown) => (
        <Table data-testid="by-command">
          <TableHeader><TableRow>
            <TableHead>Command</TableHead><TableHead>Before</TableHead><TableHead>After</TableHead>
          </TableRow></TableHeader>
          <TableBody>
            {shown.map((r) => (
              <TableRow key={r.command}>
                <TableCell className="font-mono text-sm">{r.command}</TableCell>
                <TableCell>{r.before}</TableCell><TableCell>{r.after}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}
    </KindFilter>
  );
}

const BEFORE_COLOR = "var(--muted-foreground)";
const AFTER_COLOR = "var(--chart-1)";

// Each row draws before and after on one scale so lengths compare across rows.
function TimeByCommand({ rows }: { rows: CommandRow[] }) {
  const timed = rows.filter((r) => (r.before_s ?? 0) + (r.after_s ?? 0) > 0);
  const most = Math.max(...timed.map((r) => Math.max(r.before_s ?? 0, r.after_s ?? 0)), 1);
  const bar = (value: number, color: string) => (
    <div className="flex items-center gap-2">
      <div className="h-2.5 rounded-sm" style={{ width: `${(value / most) * 100}%`, minWidth: value ? 2 : 0, background: color }} />
      <span className="whitespace-nowrap text-xs">{value ? seconds(value) : "–"}</span>
    </div>
  );
  return (
    <KindFilter rows={timed} label="Sort time" sides={(r) => [r.before_s ?? 0, r.after_s ?? 0]}>
      {(shown) => (
        <>
          <div className="flex flex-wrap gap-4 text-sm">
            <span className="flex items-center gap-1.5"><span className="size-2.5 rounded-sm" style={{ background: BEFORE_COLOR }} />Before</span>
            <span className="flex items-center gap-1.5"><span className="size-2.5 rounded-sm" style={{ background: AFTER_COLOR }} />After</span>
          </div>
          <Table data-testid="time-by-command">
            <TableHeader><TableRow>
              <TableHead>Command</TableHead><TableHead className="w-1/2">Time (median per run)</TableHead>
            </TableRow></TableHeader>
            <TableBody>
              {shown.map((r) => (
                <TableRow key={r.command}>
                  <TableCell className="font-mono text-sm">{r.command}</TableCell>
                  <TableCell className="flex flex-col gap-1">
                    {bar(r.before_s ?? 0, BEFORE_COLOR)}
                    {bar(r.after_s ?? 0, AFTER_COLOR)}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
          <p className="text-xs text-muted-foreground">
            MCP calls are timed exactly. When the agent chains several uip commands in one shell call, that call's time is split evenly between them.
          </p>
        </>
      )}
    </KindFilter>
  );
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <Card data-section={title}>
      <CardHeader><CardTitle className="text-base">{title}</CardTitle></CardHeader>
      <CardContent className="overflow-x-auto">{children}</CardContent>
    </Card>
  );
}

const PIN_LABELS = [["cli", "CLI"], ["skills", "Skills"], ["sdk", "Builder SDK"], ["claude", "Claude Code"]] as const;

function SetupTable({ before, after }: { before: Pins | null; after: Pins | null }) {
  return (
    <Table>
      <TableHeader><TableRow>
        <TableHead>Package</TableHead><TableHead>Before</TableHead><TableHead>After</TableHead>
      </TableRow></TableHeader>
      <TableBody>
        {PIN_LABELS.map(([k, label]) => {
          const b = before?.[k] ?? "–", a = after?.[k] ?? "–";
          return (
            <TableRow key={k}>
              <TableCell>{label}</TableCell>
              <TableCell className="font-mono text-sm">{b}</TableCell>
              <TableCell className="font-mono text-sm">
                <span className="flex items-center gap-2">{a}{b !== a && <Badge variant="info">changed</Badge>}</span>
              </TableCell>
            </TableRow>
          );
        })}
      </TableBody>
    </Table>
  );
}

export function Report({ data }: { data: ComparisonResponse }) {
  const { comparison: c, report } = data;
  const [message, setMessage] = useState<string | null>(null);
  const split = (["before", "after"] as const).map((side) => ({ side, ...report.time_split[side] }));
  const runs = [...c.runs_state].sort((a, b) => a.side.localeCompare(b.side) * -1 || a.n - b.n);
  const urls = runs.filter((r) => r.url && !r.deleted).length;

  async function remove() {
    setMessage("Deleting… this takes about a minute.");
    try {
      const result = await api.deleteAutomations(c.id);
      setMessage(`Deleted ${result.deleted} automations${result.failed ? `; ${result.failed} could not be deleted` : ""}.`);
    } catch (error) {
      setMessage((error as Error).message);
    }
  }

  return (
    <div className="flex flex-col gap-4">
      <div>
        <h2 className="text-xl font-semibold">{conclusion(data)}</h2>
      </div>
      <Alert className="max-w-3xl" variant={report.trust.includes("no completed runs") ? "warning" : "info"}>
        <AlertDescription>{report.trust}</AlertDescription>
      </Alert>

      <div className="grid gap-4 xl:grid-cols-[2fr_3fr]">
      <Section title="Setup">
        <div className="flex flex-col gap-3">
          <SetupTable before={c.sides.before.resolved} after={c.sides.after.resolved} />
          <div className="flex flex-col gap-2">
            <div className="font-medium">Your prompt</div>
            <p className="max-w-prose whitespace-pre-wrap border-l-2 border-primary pl-3 text-sm">{c.prompt}</p>
            {c.no_run && <>
              <div className="mt-1 flex items-center gap-1.5 font-medium"><Lock className="size-3.5" />House rules</div>
              <ul className="max-w-prose list-disc border-l-2 border-dashed border-border pl-7 text-sm text-muted-foreground">
                <li>Every run is told not to run, debug or test the flow</li>
                <li>The run-flow and run-node tools are blocked</li>
                <li>A run passes when its last Issues check is clear</li>
              </ul>
            </>}
          </div>
          <div className="text-sm text-muted-foreground">Model {c.model} · time limit {c.timeout_s} s per run</div>
        </div>
      </Section>

      <Section title="Medians">
        <Table>
          <TableHeader><TableRow>
            <TableHead>Measure</TableHead><TableHead>Before</TableHead><TableHead>After</TableHead>
            <TableHead>Change</TableHead><TableHead className="whitespace-nowrap">Before range</TableHead><TableHead className="whitespace-nowrap">After range</TableHead>
          </TableRow></TableHeader>
          <TableBody>
            {report.headline.map((h) => (
              <TableRow key={h.measure}>
                <TableCell>{h.measure}</TableCell>
                <TableCell className="whitespace-nowrap">{h.measure === "Agent time" && typeof h.before === "number" ? seconds(h.before) : h.before ?? "–"}</TableCell>
                <TableCell className="whitespace-nowrap">{h.measure === "Agent time" && typeof h.after === "number" ? seconds(h.after) : h.after ?? "–"}</TableCell>
                <TableCell className="whitespace-nowrap"><Change value={h.change} /></TableCell>
                <TableCell className="whitespace-nowrap text-muted-foreground">{h.before_range ?? "–"}</TableCell>
                <TableCell className="whitespace-nowrap text-muted-foreground">{h.after_range ?? "–"}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </Section>
      </div>

      <Section title="Feature flags">
        <Flags rows={data.flags ?? []} />
      </Section>

      <Section title="In order (each side's median-length run)">
        <Bars rows={timelineRows(report.timelines)} />
      </Section>

      <Section title="Where the time went, in total (medians, seconds)">
        <div className="grid items-start gap-4 lg:grid-cols-2">
          <div data-testid="totals"><Bars rows={totalRows(report.time_split)} /></div>
          <Table>
            <TableHeader><TableRow>
              <TableHead>Side</TableHead>
              {Object.values(SPLIT).map((s) => <TableHead key={s.label}>{s.label}</TableHead>)}
            </TableRow></TableHeader>
            <TableBody>
              {split.map((s) => (
                <TableRow key={s.side}>
                  <TableCell>{s.side === "before" ? "Before" : "After"}</TableCell>
                  <TableCell>{seconds(s.tool_s)}</TableCell>
                  <TableCell>{seconds(s.other_s)}</TableCell>
                  <TableCell>{seconds(s.pair_s)}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      </Section>

      <div className="grid gap-4 xl:grid-cols-2">
      <Section title="Calls by command (medians)">
        <ByCommand rows={report.by_command} />
      </Section>

      <Section title="Time by command (medians)">
        <TimeByCommand rows={report.by_command} />
      </Section>
      </div>

      <Section title="Watch a run">
        <Watch comparison={c} />
      </Section>

      <Section title="Every run">
        <Table>
          <TableHeader><TableRow>
            <TableHead>Side</TableHead><TableHead>Run</TableHead><TableHead>Result</TableHead>
            <TableHead>uip calls</TableHead><TableHead>Fix calls</TableHead><TableHead>Agent time</TableHead>
            <TableHead>Output tokens</TableHead><TableHead>Links</TableHead>
          </TableRow></TableHeader>
          <TableBody>
            {runs.map((r) => (
              <TableRow key={`${r.side}-${r.n}`}>
                <TableCell>{r.side}</TableCell>
                <TableCell>{r.n}</TableCell>
                <TableCell>
                  <StatusBadge status={r.status} />
                  {r.reason && <div className="text-xs text-muted-foreground">{r.reason}</div>}
                </TableCell>
                <TableCell>{r.metrics?.uip_calls ?? "–"}</TableCell>
                <TableCell>{r.metrics?.fix_calls ?? "–"}</TableCell>
                <TableCell>{seconds(r.metrics?.agent_s)}</TableCell>
                <TableCell>{r.metrics?.tokens.output.toLocaleString() ?? "–"}</TableCell>
                <TableCell className="space-x-3 whitespace-nowrap text-sm">
                  <a className="underline" href={fileUrl(c.id, r, "report.html")} target="_blank" rel="noreferrer">Report</a>
                  <a className="underline" href={fileUrl(c.id, r, "video.webm")} target="_blank" rel="noreferrer">Video</a>
                  {!r.deleted && automationUrl(r.url) && <a className="underline" href={automationUrl(r.url)!} target="_blank" rel="noreferrer">Automation</a>}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </Section>


      <div className="flex items-center gap-3">
        <AlertDialog>
          <AlertDialogTrigger asChild>
            <Button variant="outline" disabled={!urls}>Delete this comparison's automations</Button>
          </AlertDialogTrigger>
          <AlertDialogContent>
            <AlertDialogHeader>
              <AlertDialogTitle>Delete {urls} automations?</AlertDialogTitle>
              <AlertDialogDescription>
                This deletes the automations these runs made in the test account. The report stays.
              </AlertDialogDescription>
            </AlertDialogHeader>
            <AlertDialogFooter>
              <AlertDialogCancel>Cancel</AlertDialogCancel>
              <AlertDialogAction onClick={remove}>Delete</AlertDialogAction>
            </AlertDialogFooter>
          </AlertDialogContent>
        </AlertDialog>
        {message && <span className="text-sm">{message}</span>}
      </div>
    </div>
  );
}
