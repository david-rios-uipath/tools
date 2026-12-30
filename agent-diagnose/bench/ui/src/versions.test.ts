import { DEFAULT, channel, published, toRequest, versionItems } from "./versions";
import type { Versions } from "./api";

const pkg = { tags: { latest: "1.2.0", preview: "1.3.0-preview.1" }, versions: ["1.3.0-preview.1", "1.2.1", "1.2.0", "1.1.0"] };
const versions: Versions = { cli: pkg, skills: pkg, sdk: pkg, claude: pkg };

it("lists tagged versions first with their tags, then the rest newest first", () => {
  expect(versionItems(versions, "cli").map((i) => i.label)).toEqual(["1.3.0-preview.1 · preview", "1.2.0 · latest", "1.2.1", "1.1.0"]);
});

it("puts the default choice first and sends nothing for it", () => {
  const items = versionItems(versions, "skills", "What this CLI installs");
  expect(items[0]).toEqual({ value: DEFAULT, label: "What this CLI installs" });
  expect(toRequest(items[0]?.value ?? "")).toBe("");
  expect(toRequest("1.2.0")).toBe("1.2.0");
});

it("sorts GitHub builds into dev, previews into preview and releases into stable", () => {
  expect(["1.211.0-dev.11104", "1.197.0-alpha.20260626.7673", "1.196.3-beta.20260630.7715"].map(channel)).toEqual(["dev", "dev", "dev"]);
  expect(channel("1.207.2-preview.590")).toBe("preview");
  expect(channel("1.208.1")).toBe("stable");
});

it("shows today and yesterday with the time, older versions by date", () => {
  const now = new Date(2026, 11, 30, 18, 0);
  expect(published(new Date(2026, 11, 30, 15, 41).toISOString(), now)).toMatch(/^today, 3:41/);
  expect(published(new Date(2026, 11, 29, 23, 0).toISOString(), now)).toMatch(/^yesterday, /);
  expect(published(new Date(2026, 11, 28, 10, 0).toISOString(), now)).toBe("12/28/26");
  expect(published(undefined, now)).toBe("");
});
