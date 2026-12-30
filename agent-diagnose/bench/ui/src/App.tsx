import { Alert, AlertDescription, Button } from "@uipath/apollo-wind";
import { useEffect, useState } from "react";
import { api, FINAL, messageOf, type ComparisonResponse, type Summary } from "./api";
import { NewComparison } from "./NewComparison";
import { Past } from "./Past";
import { Progress } from "./Progress";
import { Report } from "./Report";

function useHash() {
  const [hash, setHash] = useState(location.hash);
  useEffect(() => {
    const on = () => setHash(location.hash);
    addEventListener("hashchange", on);
    return () => removeEventListener("hashchange", on);
  }, []);
  return hash;
}

function Home() {
  const [items, setItems] = useState<Summary[] | null>(null);
  useEffect(() => {
    void api.list().then(setItems, () => setItems([]));
  }, []);
  return (
    <>
      <NewComparison />
      {items && <Past items={items} />}
    </>
  );
}

function ComparisonPage({ id }: { id: string }) {
  const [data, setData] = useState<ComparisonResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let timer: ReturnType<typeof setTimeout>;
    const load = () => {
      api.get(id).then((d) => {
        setData(d);
        if (!FINAL.includes(d.comparison.status)) timer = setTimeout(load, 2000);
      }, (e: unknown) => setError(messageOf(e)));
    };
    load();
    return () => clearTimeout(timer);
  }, [id]);
  if (error != null) return <Alert variant="destructive"><AlertDescription>{error}</AlertDescription></Alert>;
  if (!data) return <p className="text-sm text-muted-foreground">Loading…</p>;
  const c = data.comparison;
  return (
    <>
      {c.reason != null && c.reason !== "" && <Alert variant="destructive"><AlertDescription>{c.reason}</AlertDescription></Alert>}
      {FINAL.includes(c.status) ? <Report data={data} /> : <Progress comparison={c} buildTail={data.build_tail ?? {}} />}
    </>
  );
}

export function App() {
  const hash = useHash();
  const id = hash.match(/^#\/c\/([\w-]+)/)?.[1];
  return (
    <main className="mx-auto flex w-full max-w-[90rem] flex-col gap-4 p-4 sm:p-6">
      <header className="flex items-center justify-between gap-4">
        <h1 className="text-lg font-semibold">Agent bench: compare uip CLI versions</h1>
        {id != null && <Button variant="ghost" asChild><a href="#/">All comparisons</a></Button>}
      </header>
      {id != null ? <ComparisonPage key={id} id={id} /> : <Home />}
    </main>
  );
}
