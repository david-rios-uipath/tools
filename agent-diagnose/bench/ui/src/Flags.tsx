import { useState } from "react";
import {
  Badge, Table, TableBody, TableCell, TableHead, TableHeader, TableRow, ToggleGroup, ToggleGroupItem,
} from "@uipath/apollo-wind";
import type { FlagRow } from "./api";

// The Automate page's feature flags on each side, as the runs saved them.
export function Flags({ rows }: { rows: FlagRow[] }) {
  const differing = rows.filter((r) => r.differs);
  const [show, setShow] = useState<"differ" | "all">("differ");
  if (!rows.length) return <p className="text-sm text-muted-foreground">No feature flags were recorded for these runs.</p>;
  const shown = show === "all" ? rows : differing;
  return (
    <div className="flex flex-col gap-3">
      <ToggleGroup type="single" variant="outline" size="sm" value={show} onValueChange={(v) => v && setShow(v as "differ" | "all")} className="self-start">
        <ToggleGroupItem value="differ">Different ({differing.length})</ToggleGroupItem>
        <ToggleGroupItem value="all">All ({rows.length})</ToggleGroupItem>
      </ToggleGroup>
      {shown.length === 0 ? (
        <p className="text-sm text-muted-foreground">Every flag had the same value on both sides in every run.</p>
      ) : (
        <div className="max-h-[32rem] overflow-y-auto">
          <Table>
            <TableHeader><TableRow>
              <TableHead>Flag</TableHead><TableHead>Before</TableHead><TableHead>After</TableHead>
            </TableRow></TableHeader>
            <TableBody>
              {shown.map((r) => (
                <TableRow key={r.key}>
                  <TableCell className="font-mono text-sm">
                    <span className="flex items-center gap-2">{r.key}{r.differs && <Badge variant="info">differs</Badge>}</span>
                  </TableCell>
                  <TableCell className="max-w-xs font-mono text-sm [overflow-wrap:anywhere]">{r.before}</TableCell>
                  <TableCell className="max-w-xs font-mono text-sm [overflow-wrap:anywhere]">{r.after}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      )}
    </div>
  );
}
