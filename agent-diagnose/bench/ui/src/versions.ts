import type { Versions } from "./api";

export type Package = keyof Versions;
export const DEFAULT = "default";

// One item per version, newest first; tagged versions lead and carry their tags in the label.
export function versionItems(versions: Versions | null, pkg: Package, defaultLabel?: string) {
  if (!versions) return [];
  const { tags, versions: all, times = {} } = versions[pkg];
  const tagsOf = (v: string) => Object.entries(tags).filter(([, t]) => t === v).map(([name]) => name);
  const tagged = all.filter((v) => tagsOf(v).length);
  const rest = all.filter((v) => !tagsOf(v).length);
  const items = [...tagged, ...rest].map((v) => ({ value: v, label: tagsOf(v).length ? `${v} · ${tagsOf(v).join(", ")}` : v, published: times[v] }));
  return defaultLabel ? [{ value: DEFAULT, label: defaultLabel }, ...items] : items;
}

// The default choice sends nothing, so the server picks it (the CLI's own skills, or the latest version).
export const toRequest = (value: string) => (value === DEFAULT ? "" : value);

export const CHANNELS = ["dev", "preview", "stable"] as const;
export type Channel = (typeof CHANNELS)[number];

// Dev, alpha and beta builds come from GitHub Packages; previews and releases from npm.
export function channel(version: string): Channel {
  if (/-(dev|alpha|beta)\./.test(version)) return "dev";
  return version.includes("-preview.") ? "preview" : "stable";
}

// "today, 3:41 PM", "yesterday, 9:02 AM", or "12/28/26".
export function published(stamp: string | undefined, now = new Date()) {
  if (!stamp) return "";
  const at = new Date(stamp);
  const days = Math.round((startOfDay(now) - startOfDay(at)) / 86_400_000);
  const time = at.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  if (days === 0) return `today, ${time}`;
  if (days === 1) return `yesterday, ${time}`;
  return at.toLocaleDateString([], { year: "2-digit", month: "numeric", day: "numeric" });
}

const startOfDay = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
