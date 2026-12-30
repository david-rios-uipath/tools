import { useEffect, useRef, useState } from "react";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@uipath/apollo-wind";
import { fileUrl, type Comparison, type Run } from "./api";

type Line = { t: number; kind: "text" | "call" | "result"; text: string; error: boolean };

const KIND_STYLE = {
  text: "text-sky-300",
  call: "text-zinc-50",
  result: "text-zinc-400",
} as const;

const clock = (s: number) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;

// The run's browser video beside a terminal rebuilt from its transcript, kept in step with each other.
export function Watch({ comparison }: { comparison: Comparison }) {
  const runs = comparison.runs_state.filter((r) => r.status !== "queued" && r.status !== "running");
  const [key, setKey] = useState(runs[0] ? `${runs[0].side}-${runs[0].n}` : "");
  const run = runs.find((r) => `${r.side}-${r.n}` === key);
  if (!run) return <p className="text-sm text-muted-foreground">No finished runs to watch yet.</p>;
  return (
    <div className="flex flex-col gap-3">
      <Select value={key} onValueChange={setKey}>
        <SelectTrigger className="w-56" aria-label="Run to watch"><SelectValue /></SelectTrigger>
        <SelectContent>
          {runs.map((r) => (
            <SelectItem key={`${r.side}-${r.n}`} value={`${r.side}-${r.n}`}>
              {r.side === "before" ? "Before" : "After"} run {r.n} ({r.status})
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
      <Player key={key} id={comparison.id} run={run} />
    </div>
  );
}

function Player({ id, run }: { id: string; run: Run }) {
  const video = useRef<HTMLVideoElement>(null);
  const [lines, setLines] = useState<Line[] | null>(null);
  const [now, setNow] = useState(0);
  const current = useRef<HTMLDivElement>(null);

  useEffect(() => {
    fetch(fileUrl(id, run, "steps.json"))
      .then((r) => (r.ok ? r.json() : []))
      .then(setLines, () => setLines([]));
  }, [id, run]);

  const last = lines ? lines.filter((l) => l.t <= now).length - 1 : -1; // lines arrive in time order
  // Follow the video inside the terminal only; scrollIntoView would move the whole page.
  useEffect(() => {
    const line = current.current, box = line?.parentElement;
    if (line && box) box.scrollTop = line.offsetTop - box.offsetTop - box.clientHeight / 2;
  }, [last]);

  const seek = (t: number) => {
    if (video.current) video.current.currentTime = t;
    setNow(t);
  };

  return (
    <div className="grid gap-3 lg:grid-cols-[3fr_2fr]">
      <video data-testid="run-video" ref={video} controls className="w-full rounded border bg-black"
        src={fileUrl(id, run, "video.webm")} onTimeUpdate={(e) => setNow(e.currentTarget.currentTime)} />
      <div className="h-[28rem] overflow-y-auto overflow-x-hidden rounded border bg-zinc-950 p-3 font-mono text-xs leading-relaxed" aria-label="Terminal">
        {lines === null && <p className="text-zinc-400">Loading…</p>}
        {lines?.length === 0 && <p className="text-zinc-400">No terminal lines for this run.</p>}
        {lines?.map((l, i) => (
          <div key={i} data-line data-past={String(l.t <= now)} ref={i === last ? current : undefined}
            onClick={() => seek(l.t)} title={`Jump to ${clock(l.t)}`}
            className={`flex cursor-pointer gap-3 rounded px-1 hover:bg-zinc-800 ${l.t <= now ? "" : "opacity-40"} ${i === last ? "bg-zinc-800" : ""}`}>
            <span className="shrink-0 text-zinc-500 tabular-nums">{clock(l.t)}</span>
            <span className={`min-w-0 whitespace-pre-wrap [overflow-wrap:anywhere] ${l.error ? "text-red-400" : KIND_STYLE[l.kind]}`}>
              {l.kind === "result" ? l.text.split("\n").slice(0, 12).join("\n") : l.text}
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}
