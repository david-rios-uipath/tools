import { Card, CardContent, CardHeader, CardTitle, Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@uipath/apollo-wind";
import type { Summary } from "./api";
import { StatusBadge } from "./StatusBadge";

export function Past({ items }: { items: Summary[] }) {
  return (
    <Card>
      <CardHeader><CardTitle className="text-base">Past comparisons</CardTitle></CardHeader>
      <CardContent className="overflow-x-auto">
        {items.length === 0 ? (
          <p className="text-sm text-muted-foreground">No comparisons yet.</p>
        ) : (
          <Table>
            <TableHeader><TableRow>
              <TableHead>Date</TableHead><TableHead>Prompt</TableHead><TableHead>Status</TableHead>
              <TableHead>Runs completed</TableHead><TableHead>uip calls</TableHead>
            </TableRow></TableHeader>
            <TableBody>
              {items.map((c) => (
                <TableRow key={c.id} className="cursor-pointer" onClick={() => (location.hash = `#/c/${c.id}`)}>
                  <TableCell className="whitespace-nowrap">
                    <a className="underline" href={`#/c/${c.id}`}>{new Date(c.created).toLocaleString()}</a>
                  </TableCell>
                  <TableCell className="max-w-80 truncate">{c.prompt}</TableCell>
                  <TableCell><StatusBadge status={c.status} /></TableCell>
                  <TableCell className="whitespace-nowrap">{c.completed.before} and {c.completed.after} of {c.runs}</TableCell>
                  <TableCell>{c.headline_change ?? "–"}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
      </CardContent>
    </Card>
  );
}
