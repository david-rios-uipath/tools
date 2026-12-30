import {
  Button, Command, CommandEmpty, CommandGroup, CommandInput, CommandItem, CommandList, Popover, PopoverContent,
  PopoverTrigger, Tabs, TabsList, TabsTrigger,
} from "@uipath/apollo-wind";
import { Check, ChevronDown } from "lucide-react";
import { useState } from "react";
import { CHANNELS, channel, published, type Channel } from "./versions";

type Item = { value: string; label: string; published?: string };
const TITLES: Record<Channel, string> = { dev: "Dev", preview: "Preview", stable: "Stable" };

// The library Combobox with Dev / Preview / Stable tabs above the list.
export function CliVersionPicker({ id, items, value, onValueChange, placeholder }: {
  id: string; items: Item[]; value: string; onValueChange: (v: string) => void; placeholder: string;
}) {
  const [open, setOpen] = useState(false);
  const [tab, setTab] = useState<Channel>("preview");
  const selected = items.find((i) => i.value === value);
  const toggle = (next: boolean) => {
    if (next && value) setTab(channel(value));
    setOpen(next);
  };
  return (
    <Popover open={open} onOpenChange={toggle}>
      <PopoverTrigger asChild>
        <Button id={id} role="combobox" aria-expanded={open} variant="outline"
          className="w-full justify-between future:h-10 future:rounded-xl future:border-0 future:bg-surface-overlay future:px-4 future:font-normal future:text-foreground future:hover:bg-surface-hover">
          {selected ? selected.label : <span className="text-foreground-muted">{placeholder}</span>}
          <ChevronDown className="opacity-50" />
        </Button>
      </PopoverTrigger>
      <PopoverContent className="w-[320px] p-0">
        <Tabs value={tab} onValueChange={(t) => setTab(t as Channel)} className="p-2 pb-0">
          <TabsList className="w-full">
            {CHANNELS.map((c) => <TabsTrigger key={c} value={c} className="flex-1">{TITLES[c]}</TabsTrigger>)}
          </TabsList>
        </Tabs>
        <Command>
          <CommandInput placeholder="Search, e.g. 461" />
          <CommandList>
            <CommandEmpty>No published version matches</CommandEmpty>
            <CommandGroup>
              {items.filter((i) => channel(i.value) === tab).map((i) => (
                <CommandItem key={i.value} value={i.value} onSelect={() => { onValueChange(i.value); setOpen(false); }}>
                  {i.label}
                  <span className="ml-auto text-xs text-foreground-muted">{published(i.published)}</span>
                  <Check className={value === i.value ? "opacity-100" : "opacity-0"} />
                </CommandItem>
              ))}
            </CommandGroup>
          </CommandList>
        </Command>
      </PopoverContent>
    </Popover>
  );
}
