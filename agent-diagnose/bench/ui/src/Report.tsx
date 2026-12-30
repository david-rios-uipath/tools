import {
  Alert, AlertDescription, AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent,
  AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle, AlertDialogTrigger,
  Button, Card, CardContent, CardHeader, CardTitle, Table, TableBody, TableCell, TableHead, TableHeader, TableRow,
} from "@uipath/apollo-wind";
import { Lock } from "lucide-react";
import { useState } from "react";
import { api, fileUrl, isOneOf, messageOf, seconds, sideName, type ComparisonResponse, type Pins, type ReportData, type Segment, type Side } from "./api";
import { StatusBadge } from "./StatusBadge";
import { Watch } from "./Watch";
import { Flags } from "./Flags";
import { Badge, Select, SelectContent, SelectItem, SelectTrigger, SelectValue, ToggleGroup, ToggleGroupItem, Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from "@uipath/apollo-wind";

const SPLIT = {
  pair_s: { label: "Pairing and opening", color: "var(--chart-3)" },
  tool_s: { label: "Running tools", color: "var(--chart-1)" },
  other_s: { label: "Model thinking and writing", color: "var(--chart-2)" },
};

// Lines and bars for the first, second and third version.
const SIDE_COLORS = ["var(--muted-foreground)", "var(--chart-1)", "var(--chart-4)"];

function phrase(change: string | null | undefined, more: string, less: string, noun: string) {
  if (change == null || change === "") return null;
  const n = parseInt(change.replace(/[+%]/g, ""), 10);
  if (n === 0) return `the same ${noun}`;
  return `${Math.abs(n)}% ${n < 0 ? less : more} ${noun}`;
}

// Every headline measure is better when lower, so a negative change is an improvement.
function Change({ value }: { value: string | null }) {
  if (value == null || value === "") return <>–</>;
  const n = parseFloat(value.replace("%", ""));
  if (n === 0 || Number.isNaN(n)) return <Badge variant="secondary">{value} same</Badge>;
  return <Badge variant={n < 0 ? "success" : "error"}>{value} {n < 0 ? "less" : "more"}</Badge>;
}

export function conclusion({ report, comparison }: ComparisonResponse) {
  const calls = report.headline.find((h) => h.measure === "uip calls");
  const time = report.headline.find((h) => h.measure === "Agent time");
  const [base, ...others] = report.sides;
  if (base == null) return "Nothing to compare yet: a side has no completed runs.";
  const lines = others.flatMap((s) => {
    const parts = [phrase(calls?.changes[s], "more", "fewer", "uip calls"), phrase(time?.changes[s], "more", "less", "agent time")].filter((p) => p != null);
    return parts.length ? [`${sideName(s)} used ${parts.join(" and ")} than ${sideName(base)}`] : [];
  });
  if (!lines.length) return "Nothing to compare yet: a side has no completed runs.";
  return `${lines.join("; ")} (medians of ${comparison.runs} runs per side).`;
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

function timelineRows(sides: Side[], timelines: ReportData["timelines"]): Row[] {
  return sides.flatMap((s) => {
    const t = timelines[s];
    return t ? [{ label: `${sideName(s)}, run ${t.n}`, side: sideName(s), segments: t.segments }] : [];
  });
}

// Totals as three segments in a row: tools, then model, then pairing.
function totalRows(sides: Side[], split: ReportData["time_split"]): Row[] {
  return sides.flatMap((s) => {
    let at = 0;
    const segments = (["tool", "model", "pair"] as const).flatMap((kind) => {
      const value = split[s]?.[KIND[kind]];
      if (value == null || value === 0) return [];
      const seg = { kind, start: at, end: at + value };
      at += value;
      return [seg];
    });
    return segments.length ? [{ label: sideName(s), side: sideName(s), segments }] : [];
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
const KIND_KEYS = ["all", "uip", "mcp"] as const satisfies readonly (keyof typeof KINDS)[];

type CommandRow = ReportData["by_command"][number];

const SORTS = { most: "Most first", least: "Least first", change: "Biggest change", name: "Name" } as const;
const SORT_KEYS = ["most", "least", "change", "name"] as const satisfies readonly (keyof typeof SORTS)[];

type Sides = (r: CommandRow) => number[];

function sortRows(rows: CommandRow[], sort: keyof typeof SORTS, sides: Sides) {
  const key = (r: CommandRow) => {
    const values = sides(r);
    const most = Math.max(...values);
    return sort === "least" ? most : sort === "change" ? -(most - Math.min(...values)) : -most;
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
        <ToggleGroup type="single" variant="outline" size="sm" value={kind} onValueChange={(v) => { if (isOneOf(KIND_KEYS, v)) setKind(v); }}>
          {KIND_KEYS.map((k) => (
            <ToggleGroupItem key={k} value={k}>{KINDS[k]} ({count[k]})</ToggleGroupItem>
          ))}
        </ToggleGroup>
        <Select value={sort} onValueChange={(v) => { if (isOneOf(SORT_KEYS, v)) setSort(v); }}>
          <SelectTrigger className="h-8 w-40" aria-label={label}><SelectValue /></SelectTrigger>
          <SelectContent>
            {SORT_KEYS.map((k) => <SelectItem key={k} value={k}>{SORTS[k]}</SelectItem>)}
          </SelectContent>
        </Select>
      </div>
      {children(shown)}
    </div>
  );
}

function ByCommand({ rows, sides }: { rows: CommandRow[]; sides: Side[] }) {
  return (
    <KindFilter rows={rows} label="Sort calls" sides={(r) => sides.map((s) => r.calls[s] ?? 0)}>
      {(shown) => (
        <Table data-testid="by-command">
          <TableHeader><TableRow>
            <TableHead>Command</TableHead>{sides.map((s) => <TableHead key={s}>{sideName(s)}</TableHead>)}
          </TableRow></TableHeader>
          <TableBody>
            {shown.map((r) => (
              <TableRow key={r.command}>
                <TableCell className="font-mono text-sm">{r.command}</TableCell>
                {sides.map((s) => <TableCell key={s}>{r.calls[s] ?? 0}</TableCell>)}
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}
    </KindFilter>
  );
}

// Each row draws every side on one scale so lengths compare across rows.
function TimeByCommand({ rows, sides }: { rows: CommandRow[]; sides: Side[] }) {
  const time = (r: CommandRow) => sides.map((s) => r.seconds[s] ?? 0);
  const timed = rows.filter((r) => time(r).some(Boolean));
  const most = Math.max(...timed.flatMap(time), 1);
  const bar = (value: number, color: string) => (
    <div className="flex items-center gap-2">
      <div className="h-2.5 rounded-sm" style={{ width: `${(value / most) * 100}%`, minWidth: value ? 2 : 0, background: color }} />
      <span className="whitespace-nowrap text-xs">{value ? seconds(value) : "–"}</span>
    </div>
  );
  return (
    <KindFilter rows={timed} label="Sort time" sides={time}>
      {(shown) => (
        <>
          <div className="flex flex-wrap gap-4 text-sm">
            {sides.map((s, i) => (
              <span key={s} className="flex items-center gap-1.5"><span className="size-2.5 rounded-sm" style={{ background: SIDE_COLORS[i] }} />{sideName(s)}</span>
            ))}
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
                    {sides.map((s, i) => <div key={s}>{bar(r.seconds[s] ?? 0, SIDE_COLORS[i] ?? "currentColor")}</div>)}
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

// "changed" marks a package that differs from the first version, the baseline.
function SetupTable({ sides, pins }: { sides: Side[]; pins: Record<Side, Pins | null> }) {
  return (
    <Table>
      <TableHeader><TableRow>
        <TableHead>Package</TableHead>{sides.map((s) => <TableHead key={s}>{sideName(s)}</TableHead>)}
      </TableRow></TableHeader>
      <TableBody>
        {PIN_LABELS.map(([k, label]) => {
          const first = sides[0];
          const base = first == null ? "–" : pins[first]?.[k] ?? "–";
          return (
            <TableRow key={k}>
              <TableCell>{label}</TableCell>
              {sides.map((s, i) => {
                const value = pins[s]?.[k] ?? "–";
                return (
                  <TableCell key={s} className="font-mono text-sm">
                    <span className="flex items-center gap-2">{value}{i > 0 && value !== base && <Badge variant="info">changed</Badge>}</span>
                  </TableCell>
                );
              })}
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
  const sides = report.sides;
  const split = sides.map((side) => ({ side, ...report.time_split[side] }));
  const runs = [...c.runs_state].sort((a, b) => sides.indexOf(a.side) - sides.indexOf(b.side) || a.n - b.n);
  const urls = runs.filter((r) => r.url != null && r.url !== "" && !r.deleted).length;

  async function remove() {
    setMessage("Deleting… this takes about a minute.");
    try {
      const result = await api.deleteAutomations(c.id);
      setMessage(`Deleted ${result.deleted} automations${result.failed > 0 ? `; ${result.failed} could not be deleted` : ""}.`);
    } catch (error) {
      setMessage(messageOf(error));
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
          <SetupTable sides={sides} pins={Object.fromEntries(sides.map((s) => [s, c.sides[s]?.resolved ?? null]))} />
          <div className="flex flex-col gap-2">
            <div className="font-medium">Your prompt</div>
            <p className="max-w-prose whitespace-pre-wrap border-l-2 border-primary pl-3 text-sm">{c.prompt}</p>
            {c.no_run === true && <>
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
            <TableHead>Measure</TableHead>
            {sides.map((s) => <TableHead key={s} className="whitespace-nowrap">{sideName(s)}</TableHead>)}
          </TableRow></TableHeader>
          <TableBody>
            {report.headline.map((h) => (
              <TableRow key={h.measure}>
                <TableCell>{h.measure}</TableCell>
                {sides.map((s, i) => {
                  const v = h.values[s];
                  return (
                    <TableCell key={s} className="whitespace-nowrap align-top">
                      <div>{h.measure === "Agent time" && typeof v === "number" ? seconds(v) : v ?? "–"}</div>
                      {i > 0 && h.measure !== "Runs passed" && <div className="mt-1"><Change value={h.changes[s] ?? null} /></div>}
                      {h.ranges[s] != null && h.ranges[s] !== "" && <div className="mt-1 text-xs text-muted-foreground">{h.ranges[s]}</div>}
                    </TableCell>
                  );
                })}
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </Section>
      </div>

      <Section title="Feature flags">
        <Flags rows={data.flags ?? []} sides={sides} />
      </Section>

      <Section title="In order (each side's median-length run)">
        <Bars rows={timelineRows(sides, report.timelines)} />
      </Section>

      <Section title="Where the time went, in total (medians, seconds)">
        <div className="grid items-start gap-4 lg:grid-cols-2">
          <div data-testid="totals"><Bars rows={totalRows(sides, report.time_split)} /></div>
          <Table>
            <TableHeader><TableRow>
              <TableHead>Side</TableHead>
              {Object.values(SPLIT).map((s) => <TableHead key={s.label}>{s.label}</TableHead>)}
            </TableRow></TableHeader>
            <TableBody>
              {split.map((s) => (
                <TableRow key={s.side}>
                  <TableCell>{sideName(s.side)}</TableCell>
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
        <ByCommand rows={report.by_command} sides={sides} />
      </Section>

      <Section title="Time by command (medians)">
        <TimeByCommand rows={report.by_command} sides={sides} />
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
                <TableCell>{sideName(r.side)}</TableCell>
                <TableCell>{r.n}</TableCell>
                <TableCell>
                  <StatusBadge status={r.status} />
                  {r.reason != null && r.reason !== "" && <div className="text-xs text-muted-foreground">{r.reason}</div>}
                </TableCell>
                <TableCell>{r.metrics?.uip_calls ?? "–"}</TableCell>
                <TableCell>{r.metrics?.fix_calls ?? "–"}</TableCell>
                <TableCell>{seconds(r.metrics?.agent_s)}</TableCell>
                <TableCell>{r.metrics?.tokens.output.toLocaleString() ?? "–"}</TableCell>
                <TableCell className="space-x-3 whitespace-nowrap text-sm">
                  <a className="underline" href={fileUrl(c.id, r, "report.html")} target="_blank" rel="noreferrer">Report</a>
                  <a className="underline" href={fileUrl(c.id, r, "video.webm")} target="_blank" rel="noreferrer">Video</a>
                  {!r.deleted && automationUrl(r.url) != null && <a className="underline" href={automationUrl(r.url) ?? undefined} target="_blank" rel="noreferrer">Automation</a>}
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
              <AlertDialogAction onClick={() => void remove()}>Delete</AlertDialogAction>
            </AlertDialogFooter>
          </AlertDialogContent>
        </AlertDialog>
        {message != null && <span className="text-sm">{message}</span>}
      </div>
    </div>
  );
}
