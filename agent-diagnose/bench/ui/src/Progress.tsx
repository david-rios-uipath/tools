import { Alert, AlertDescription, Badge, Button, Card, CardContent, CardHeader, CardTitle, Spinner } from "@uipath/apollo-wind";
import { useEffect, useState } from "react";
import { api, fileUrl, messageOf, sideName, sidesOf, type BuildTail, type Comparison, type Phase, type Run, type Side } from "./api";
import { StatusBadge } from "./StatusBadge";

const STEPS: [Phase["name"], string][] = [
  ["build", "Build each setup"],
  ["sign_in", "Sign in the test account"],
  ["runs", "Run the agents"],
];
const COLUMNS: Record<number, string> = { 2: "md:grid-cols-2", 3: "md:grid-cols-3" };

export function clock(s: number) {
  const m = Math.floor(s / 60);
  return m ? `${m} min ${Math.round(s % 60)} s` : s < 10 ? `${s.toFixed(1)} s` : `${Math.round(s)} s`;
}

function Steps({ phases, now, tail, sides }: { phases: Phase[]; now: number; tail: BuildTail; sides: Side[] }) {
  return (
    <ol className="flex flex-col gap-2 sm:flex-row sm:gap-6">
      {STEPS.map(([name, label]) => {
        const p = phases.find((x) => x.name === name);
        const state = p == null ? "waiting" : p.ended != null ? "done" : "active";
        return (
          <li key={name} className="flex flex-col gap-1">
            <div className="flex items-center gap-2 text-sm">
              {state === "done" ? <span aria-hidden>✓</span> : state === "active" ? <Spinner className="size-4" /> : <span aria-hidden className="text-muted-foreground">○</span>}
              <span className={state === "waiting" ? "text-muted-foreground" : "font-medium"}>{label}</span>
              {p != null && <span className="text-muted-foreground">{clock((p.ended ?? now) - p.started)}</span>}
            </div>
            {name === "build" && state === "active" && sides.map((s) => tail[s] != null && tail[s] !== "" && (
              <div key={s} className="max-w-md truncate font-mono text-xs text-muted-foreground">{sideName(s)}: {tail[s]}</div>
            ))}
          </li>
        );
      })}
    </ol>
  );
}

function RunRow({ id, run, now, tick }: { id: string; run: Run; now: number; tick: number }) {
  const live = `${fileUrl(id, run, "live.png")}?t=${tick}`;
  return (
    <div className="flex flex-col gap-2 border-t py-3 first:border-t-0">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <span className="font-medium">Run {run.n}</span>
        <StatusBadge status={run.status} />
        {run.started != null && <span className="text-muted-foreground">{clock((run.ended ?? now) - run.started)}</span>}
      </div>
      {run.metrics != null && run.status !== "running" && (
        <div className="text-sm">{run.metrics.uip_calls} uip calls · {run.metrics.fix_calls} fix calls · agent {run.metrics.agent_s == null ? "–" : clock(run.metrics.agent_s)}</div>
      )}
      {run.reason != null && run.reason !== "" && <div className="text-xs text-muted-foreground">{run.reason}</div>}
      {run.status === "running" && (
        <a href={live} target="_blank" rel="noreferrer" title="Open the live view full size">
          <img className="w-full max-w-md rounded border" src={live} alt={`Live view of ${sideName(run.side)} run ${run.n}`}
            onError={(e) => { e.currentTarget.style.visibility = "hidden"; }}
            onLoad={(e) => { e.currentTarget.style.visibility = "visible"; }} />
        </a>
      )}
    </div>
  );
}

export function Progress({ comparison: c, buildTail }: { comparison: Comparison; buildTail: BuildTail }) {
  const [now, setNow] = useState(() => Date.now() / 1000);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now() / 1000), 1000);
    return () => clearInterval(timer);
  }, []);
  const tick = Math.floor(now / 5); // live screenshots refresh every 5 s
  const sides = sidesOf(c);

  const total = c.runs_state.length;
  const finished = c.runs_state.flatMap((r) => (r.started != null && r.ended != null ? [r.ended - r.started] : []));
  const done = c.runs_state.filter((r) => !["queued", "running"].includes(r.status)).length;
  const started = new Date(c.created).getTime() / 1000;
  // All sides run at once, so what is left is the slowest side's remaining runs at the average run length.
  const average = finished.length > 0 ? finished.reduce((t, s) => t + s, 0) / finished.length : null;
  const left = average == null ? null : Math.max(...sides.map((s) => c.runs_state.filter((r) => r.side === s && r.ended == null).length)) * average;

  async function stop() {
    try {
      await api.stop(c.id);
    } catch (e) {
      setError(messageOf(e));
    }
  }

  return (
    <Card>
      <CardHeader className="flex flex-row items-start justify-between gap-4">
        <div className="flex min-w-0 flex-col gap-1">
          <CardTitle className="text-base">{done} of {total} runs finished</CardTitle>
          <p className="truncate text-sm text-muted-foreground" title={c.prompt}>{c.prompt}</p>
          <p className="text-sm text-muted-foreground">
            Started {new Date(c.created).toLocaleTimeString()} · {clock(now - started)} so far
            {left != null && left > 0 ? ` · about ${clock(left)} left` : ""}
          </p>
        </div>
        <Button variant="outline" onClick={() => void stop()}>Stop</Button>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        {error != null && <Alert variant="destructive"><AlertDescription>{error}</AlertDescription></Alert>}
        <Steps phases={c.phases ?? []} now={now} tail={buildTail} sides={sides} />
        <div className={`grid gap-4 ${COLUMNS[sides.length] ?? ""}`}>
          {sides.map((side) => {
            const setup = c.sides[side];
            if (setup == null) return null;
            const pins = setup.resolved ?? setup;
            return (
              <section key={side} className="flex flex-col rounded-lg border p-4">
                <div className="flex items-center gap-2">
                  <h3 className="font-medium">{sideName(side)}</h3>
                  <Badge variant="secondary">CLI {pins.cli}</Badge>
                </div>
                <p className="mb-2 text-xs text-muted-foreground">
                  Skills {pins.skills ?? "from the CLI"} · Builder SDK {pins.sdk} · Claude Code {pins.claude}
                </p>
                {c.runs_state.filter((r) => r.side === side).map((r) => (
                  <RunRow key={r.n} id={c.id} run={r} now={now} tick={tick} />
                ))}
              </section>
            );
          })}
        </div>
      </CardContent>
    </Card>
  );
}
