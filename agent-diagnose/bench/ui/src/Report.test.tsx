import { render, screen } from "@testing-library/react";
import fixture from "./fixtures/report.json";
import { Report } from "./Report";
import type { ComparisonResponse } from "./api";

const data = fixture as unknown as ComparisonResponse;

function noAfterRuns(): ComparisonResponse {
  const copy = structuredClone(data);
  copy.comparison.runs_state = copy.comparison.runs_state.map((r) => (r.side === "after" ? { ...r, status: "failed" } : r));
  copy.report.completed.after = 0;
  copy.report.trust = "5 of 5 before runs and 0 of 5 after runs completed. The after side has no completed runs, so there is nothing to compare yet.";
  copy.report.headline = copy.report.headline.map((h) => ({ ...h, values: { ...h.values, after: null }, changes: { after: null } }));
  return copy;
}

// The fixture's after side copied as a third version.
function threeSides(): ComparisonResponse {
  const copy = structuredClone(data);
  const c = copy.comparison, r = copy.report;
  c.sides.c = c.sides.after;
  c.runs_state.push(...c.runs_state.filter((x) => x.side === "after").map((x) => ({ ...x, side: "c" })));
  r.sides = [...r.sides, "c"];
  r.headline.forEach((h) => { h.values.c = h.values.after; h.ranges.c = h.ranges.after; if ("after" in h.changes) h.changes.c = h.changes.after; });
  r.by_command.forEach((b) => { b.calls.c = b.calls.after; b.seconds.c = b.seconds.after; });
  r.time_split.c = r.time_split.after;
  r.completed.c = r.completed.after;
  r.timelines.c = r.timelines.after;
  return copy;
}

it("compares three versions, each against the first", () => {
  render(<Report data={threeSides()} />);
  expect(screen.getByRole("heading", { level: 2 })).toHaveTextContent(/After used 44% fewer uip calls.* than Before; C used 44% fewer uip calls/);
  expect(screen.getByRole("row", { name: /^uip calls/ })).toHaveTextContent("uip calls" + "25" + "24 to 30" + "14-44% less13 to 15".repeat(2));
  expect(screen.getByRole("columnheader", { name: "Before (baseline)" })).toBeInTheDocument();
  expect(screen.getByTestId("by-command").querySelectorAll("thead th")).toHaveLength(4);
  expect(screen.getAllByRole("row", { name: /^(before|after|c) \d+ (passed|failed)/i })).toHaveLength(15);
});

function withPrompt(prompt: string): ComparisonResponse {
  const copy = structuredClone(data);
  copy.comparison.prompt = prompt;
  return copy;
}

it("leads with the change and shows every run", () => {
  render(<Report data={data} />);
  expect(screen.getByText(/44% fewer uip calls/)).toBeInTheDocument();
  expect(screen.getAllByRole("row", { name: /^(before|after) \d+ (passed|failed)/i })).toHaveLength(10);
  expect(screen.getByText("failed")).toBeInTheDocument();
});

it("says so when a side has no completed runs", () => {
  render(<Report data={noAfterRuns()} />);
  expect(screen.getAllByText(/no completed runs/i).length).toBeGreaterThan(0);
});

it("renders transcript text as text, not HTML", () => {
  render(<Report data={withPrompt("<img src=x onerror=alert(1)>")} />);
  expect(document.querySelector("img[src='x']")).toBeNull();
  expect(screen.getByText("<img src=x onerror=alert(1)>")).toBeInTheDocument();
});

it("marks each change as less or more, colored by whether that is an improvement", () => {
  render(<Report data={data} />);
  const calls = screen.getByRole("row", { name: /^uip calls/ });
  expect(calls).toHaveTextContent("-44% less");
  const worse = structuredClone(data);
  worse.report.headline[0].changes.after = "+12%";
  render(<Report data={worse} />);
  expect(screen.getAllByRole("row", { name: /^uip calls/ })[1]).toHaveTextContent("+12% more");
});

it("draws each side's median run in order next to the totals", () => {
  render(<Report data={data} />);
  expect(screen.getByText("In order (each side's median-length run)")).toBeInTheDocument();
  expect(screen.getByText(/Before, run 1/)).toBeInTheDocument();
  expect(screen.getAllByTestId("segment")).toHaveLength(8 + 6); // 2 timelines of 4, then 2 totals bars of 3
});

it("uses Apollo tooltips on the timeline, not native title boxes", () => {
  render(<Report data={data} />);
  const segment = screen.getAllByTestId("segment")[0];
  expect(segment).not.toHaveAttribute("title");
  expect(segment).toHaveAttribute("data-state"); // set by the tooltip trigger
});

it("shows the setup as a table with Before and After columns", () => {
  render(<Report data={data} />);
  const cli = screen.getByRole("row", { name: /^CLI 1.208.0/ });
  expect(cli).toHaveTextContent("1.208.0" + "1.209.0-preview.587" + "changed");
  expect(screen.getByRole("row", { name: /^Builder SDK/ })).not.toHaveTextContent("changed");
});

it("links only to https automation pages", () => {
  const bad = structuredClone(data);
  bad.comparison.runs_state[0].url = "javascript:alert(1)";
  render(<Report data={bad} />);
  expect(screen.getAllByRole("link", { name: "Automation" })).toHaveLength(9);
  screen.getAllByRole("link", { name: "Automation" }).forEach((a) => expect(a.getAttribute("href")).toMatch(/^https:\/\/maestro\.alpha\.uipath\.com\/automations\//));
});

it("draws the totals with the same bars, labelled by side", () => {
  render(<Report data={data} />);
  const totals = screen.getByTestId("totals");
  expect(totals).toHaveTextContent("Before");
  expect(totals.querySelectorAll("[data-testid=segment]")).toHaveLength(6);
  expect(totals.querySelector(".recharts-surface")).toBeNull();
});

it("shows the setup before every other section", () => {
  render(<Report data={data} />);
  const titles = [...document.querySelectorAll("[data-section]")].map((e) => e.getAttribute("data-section"));
  expect(titles[0]).toBe("Setup");
});

it("filters calls by command between uip commands and MCP tools", async () => {
  const { default: userEvent } = await import("@testing-library/user-event");
  render(<Report data={data} />);
  const table = screen.getByTestId("by-command");
  const rows = () => [...table.querySelectorAll("tbody tr")].map((r) => r.textContent ?? "");
  expect(rows().some((r) => r.startsWith("MCP"))).toBe(true);
  await userEvent.click(screen.getAllByRole("radio", { name: /uip commands/ })[0]);
  expect(rows().every((r) => r.startsWith("uip"))).toBe(true);
  await userEvent.click(screen.getAllByRole("radio", { name: /MCP tools/ })[0]);
  expect(rows().every((r) => r.startsWith("MCP"))).toBe(true);
});

it("ranks commands by time with the same filter", async () => {
  const { default: userEvent } = await import("@testing-library/user-event");
  render(<Report data={data} />);
  const table = screen.getByTestId("time-by-command");
  const first = () => table.querySelector("tbody tr")?.textContent ?? "";
  expect(first()).toMatch(/^MCP run-flow/); // 40 s after beats 9 s before
  expect(first()).toContain("40.0 s");
  const toggles = screen.getAllByRole("radio", { name: /uip commands/ });
  await userEvent.click(toggles[1]);
  expect(first()).toMatch(/^uip maestro flow check/);
});

it("changes the sort order of both command tables", async () => {
  const { default: userEvent } = await import("@testing-library/user-event");
  render(<Report data={data} />);
  const first = (id: string) => screen.getByTestId(id).querySelector("tbody tr")?.textContent ?? "";
  expect(first("by-command")).toMatch(/^MCP list-issues/);
  await userEvent.click(screen.getByRole("combobox", { name: "Sort calls" }));
  await userEvent.click(await screen.findByRole("option", { name: "Least first" }));
  expect(first("by-command")).toMatch(/^MCP run-flow/);
  await userEvent.click(screen.getByRole("combobox", { name: "Sort time" }));
  await userEvent.click(await screen.findByRole("option", { name: "Biggest change" }));
  const rows = [...screen.getByTestId("time-by-command").querySelectorAll("tbody tr")].map((r) => r.textContent ?? "");
  expect(rows[0]).toMatch(/^MCP run-flow/);
  expect(rows[1]).toMatch(/^uip maestro flow check/);
  await userEvent.click(screen.getByRole("combobox", { name: "Sort time" }));
  await userEvent.click(await screen.findByRole("option", { name: "Name" }));
  expect(first("time-by-command")).toMatch(/^MCP list-issues/);
});
