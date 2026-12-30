import { render, screen } from "@testing-library/react";
import { Progress } from "./Progress";
import { Comparison } from "./api";

const now = Date.now() / 1000;
const pins = { cli: "1.208.1", skills: "1.208.0", sdk: "6.141.17", claude: "2.1.358" };
const metrics = {
  uip_calls: 25, fix_calls: 10, first_issue_errors: 0, uip_failed: 0, agent_s: 88, tool_s: null, other_s: null, pair_s: null,
  tokens: { input: 0, output: 0, cache_read: 0, cache_write: 0 }, by_command: {}, status: "passed", model: null,
};
const comparison = Comparison.parse({
  id: "20261229-120000-ab12", created: new Date().toISOString(), prompt: "make a flow", runs: 2,
  model: "claude-sonnet-5-6", timeout_s: 600, status: "running", reason: null,
  sides: { before: { ...pins, tag: "t", resolved: pins }, after: { ...pins, cli: "1.209.0", tag: "t", resolved: { ...pins, cli: "1.209.0" } } },
  phases: [
    { name: "build", started: now - 200, ended: now - 110 },
    { name: "sign_in", started: now - 110, ended: now - 100 },
    { name: "runs", started: now - 100, ended: null },
  ],
  runs_state: [
    { side: "before", n: 1, status: "passed", reason: null, url: null, deleted: false, started: now - 100, ended: now - 25,
      metrics },
    { side: "after", n: 1, status: "running", reason: null, metrics: null, url: null, deleted: false, started: now - 100 },
    { side: "before", n: 2, status: "running", reason: null, metrics: null, url: null, deleted: false, started: now - 10 },
    { side: "after", n: 2, status: "queued", reason: null, metrics: null, url: null, deleted: false },
  ],
});

it("shows the steps, both sides by column, and numbers for finished runs", () => {
  render(<Progress comparison={comparison} buildTail={{ before: null, after: null }} />);
  expect(screen.getByText("Build each setup")).toBeInTheDocument();
  expect(screen.getByText("Sign in the test account")).toBeInTheDocument();
  expect(screen.getByText(/CLI 1.209.0/)).toBeInTheDocument();
  expect(screen.getByText(/25 uip calls · 10 fix calls/)).toBeInTheDocument();
  expect(screen.getByText("1 min 15 s")).toBeInTheDocument(); // before run 1 took 75 s
  expect(screen.getByText(/1 of 4 runs finished/)).toBeInTheDocument();
  expect(screen.getAllByRole("img", { name: /live view/i })).toHaveLength(2);
});

it("shows the last build line while building", () => {
  const building: Comparison = { ...comparison, status: "building", phases: [{ name: "build", started: now - 5, ended: null }],
    runs_state: comparison.runs_state.map((r) => ({ side: r.side, n: r.n, status: "queued", reason: null, metrics: null, url: null, deleted: false })) };
  render(<Progress comparison={building} buildTail={{ before: "STEP 7/15: RUN npm i", after: null }} />);
  expect(screen.getByText(/STEP 7\/15: RUN npm i/)).toBeInTheDocument();
});

it("shows steps under 10 s to a tenth of a second", async () => {
  const { clock } = await import("./Progress");
  expect([clock(0.04), clock(0.4), clock(9.94), clock(53.4), clock(125)]).toEqual(["0.0 s", "0.4 s", "9.9 s", "53 s", "2 min 5 s"]);
});
