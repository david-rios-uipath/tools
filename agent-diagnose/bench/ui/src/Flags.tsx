import { useState } from "react";
import {
  Badge, Input, Table, TableBody, TableCell, TableHead, TableHeader, TableRow, ToggleGroup, ToggleGroupItem,
} from "@uipath/apollo-wind";
import { isOneOf, sideName, type FlagRow, type Side } from "./api";

const SHOW = ["differ", "all"] as const;

// The Automate page's feature flags on each side, as the runs saved them.
export function Flags({ rows, sides }: { rows: FlagRow[]; sides: Side[] }) {
  const differing = rows.filter((r) => r.differs);
  const [show, setShow] = useState<(typeof SHOW)[number]>("differ");
  const [query, setQuery] = useState("");
  if (!rows.length) return <p className="text-sm text-muted-foreground">No feature flags were recorded for these runs.</p>;
  const q = query.trim().toLowerCase();
  const shown = (show === "all" ? rows : differing)
    .filter((r) => !q || [r.key, ...Object.values(r.values)].some((v) => v?.toLowerCase().includes(q)));
  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center gap-3">
        <Input type="search" aria-label="Search flags" placeholder="Search flags or values" value={query}
          onChange={(e) => setQuery(e.target.value)} className="h-8 max-w-xs" />
        <ToggleGroup type="single" variant="outline" size="sm" value={show} onValueChange={(v) => { if (isOneOf(SHOW, v)) setShow(v); }} className="ml-auto">
          <ToggleGroupItem value="differ">Different ({differing.length})</ToggleGroupItem>
          <ToggleGroupItem value="all">All ({rows.length})</ToggleGroupItem>
        </ToggleGroup>
      </div>
      {shown.length === 0 ? (
        <p className="text-sm text-muted-foreground">
          {q ? `No ${show === "all" ? "" : "differing "}flag matches “${query.trim()}”.` : "Every flag had the same value on every side in every run."}
        </p>
      ) : (
        <div className="max-h-[32rem] overflow-y-auto">
          <Table>
            <TableHeader><TableRow>
              <TableHead>Flag</TableHead>{sides.map((s) => <TableHead key={s}>{sideName(s)}</TableHead>)}
            </TableRow></TableHeader>
            <TableBody>
              {shown.map((r) => (
                <TableRow key={r.key}>
                  <TableCell className="font-mono text-sm">
                    <span className="flex items-center gap-2">{r.key}{r.differs && <Badge variant="info">differs</Badge>}</span>
                  </TableCell>
                  {sides.map((s) => (
                    <TableCell key={s} className="max-w-xs font-mono text-sm [overflow-wrap:anywhere]">{r.values[s] ?? "not recorded"}</TableCell>
                  ))}
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      )}
    </div>
  );
}
