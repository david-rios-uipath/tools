import {
  Alert, AlertDescription, Button, Card, CardContent, CardHeader, CardTitle, Collapsible, CollapsibleContent,
  CollapsibleTrigger, Combobox, Input, Label, Textarea,
} from "@uipath/apollo-wind";
import { useEffect, useState } from "react";
import { api, type Versions } from "./api";
import { CliVersionPicker } from "./CliVersionPicker";
import { DEFAULT, toRequest, versionItems } from "./versions";

type SideInput = { cli: string; skills: string; sdk: string; claude: string };
const EMPTY: SideInput = { cli: "", skills: DEFAULT, sdk: DEFAULT, claude: DEFAULT };
const MORE = [
  ["skills", "Skills", "What this CLI installs"],
  ["sdk", "Builder SDK", "Latest"],
  ["claude", "Claude Code", "Latest"],
] as const;

function SideFields({ name, value, onChange, versions }: {
  name: string; value: SideInput; onChange: (v: SideInput) => void; versions: Versions | null;
}) {
  const id = name.toLowerCase();
  const set = (k: keyof SideInput) => (v: string) => onChange({ ...value, [k]: v });
  const latest = (k: "sdk" | "claude") => (versions ? `Latest (${versions[k].tags.latest})` : "Latest");
  return (
    <div className="flex flex-col gap-3">
      <h3 className="font-medium">{name}</h3>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor={`${id}-cli`}>CLI version</Label>
        <CliVersionPicker id={`${id}-cli`} items={versionItems(versions, "cli")} value={value.cli} onValueChange={set("cli")}
          placeholder={versions ? "Pick a version" : "Loading versions…"} />
      </div>
      <Collapsible>
        <CollapsibleTrigger asChild>
          <Button variant="ghost" size="sm" className="self-start px-0">More versions</Button>
        </CollapsibleTrigger>
        <CollapsibleContent className="flex flex-col gap-3 pt-2">
          {MORE.map(([k, label, fallback]) => (
            <div key={k} className="flex flex-col gap-1.5">
              <Label htmlFor={`${id}-${k}`}>{label}</Label>
              <Combobox className="w-full" id={`${id}-${k}`} value={value[k]} onValueChange={set(k)} searchPlaceholder="Search versions"
                items={versionItems(versions, k, k === "skills" ? fallback : latest(k))} emptyText="No published version matches" />
            </div>
          ))}
        </CollapsibleContent>
      </Collapsible>
    </div>
  );
}

export function NewComparison() {
  const [versions, setVersions] = useState<Versions | null>(null);
  const [before, setBefore] = useState<SideInput>(EMPTY);
  const [after, setAfter] = useState<SideInput>(EMPTY);
  const [prompt, setPrompt] = useState("");
  const [runsText, setRunsText] = useState("5");
  const runs = Math.min(20, Math.max(1, Math.round(Number(runsText)) || 1));
  const [model, setModel] = useState("sonnet");
  const [models, setModels] = useState([{ value: "sonnet", label: "sonnet" }]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api.models().then(setModels, () => {});
    api.versions().then((v) => {
      setVersions(v);
      setBefore((s) => (s.cli ? s : { ...s, cli: v.cli.tags.latest ?? "" }));
      setAfter((s) => (s.cli ? s : { ...s, cli: v.cli.tags.preview ?? "" }));
    }, (e) => setError(e.message));
  }, []);

  const request = (s: SideInput) => ({ cli: s.cli, skills: toRequest(s.skills), sdk: toRequest(s.sdk), claude: toRequest(s.claude) });

  async function start(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const { id } = await api.start({ before: request(before), after: request(after), prompt, runs, model, timeout_s: 600 });
      location.hash = `#/c/${id}`;
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card>
      <CardHeader><CardTitle className="text-base">New comparison</CardTitle></CardHeader>
      <CardContent>
        <form className="flex flex-col gap-4" onSubmit={start}>
          <div className="grid gap-6 md:grid-cols-2">
            <SideFields name="Before" value={before} onChange={setBefore} versions={versions} />
            <SideFields name="After" value={after} onChange={setAfter} versions={versions} />
          </div>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="prompt">Prompt</Label>
            <Textarea id="prompt" rows={4} placeholder="What the agent is asked to build in the new automation" value={prompt} onChange={(e) => setPrompt(e.target.value)} />
          </div>
          <div className="grid gap-4 sm:grid-cols-2">
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="runs">Runs per side</Label>
              <Input id="runs" type="number" min={1} max={20} value={runsText} onChange={(e) => setRunsText(e.target.value)}
                onBlur={() => setRunsText(String(runs))} />
            </div>
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="model">Model</Label>
              <Combobox className="w-full" id="model" items={models} value={model} onValueChange={setModel} searchPlaceholder="Search models" emptyText="No model matches" />
            </div>
          </div>
          {error && <Alert variant="destructive"><AlertDescription>{error}</AlertDescription></Alert>}
          <div className="flex flex-wrap items-center gap-3">
            <Button type="submit" disabled={busy || !prompt.trim()}>{busy ? "Checking versions…" : "Start"}</Button>
            <span className="text-sm text-muted-foreground">
              This will make {runs * 2} agent runs, each in a new automation in the test account.
            </span>
          </div>
        </form>
      </CardContent>
    </Card>
  );
}
