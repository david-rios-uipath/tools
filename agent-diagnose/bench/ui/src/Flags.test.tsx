import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Flags } from "./Flags";

const rows = [
  { key: "canvas.agent-diff.enabled", values: { a: "false", b: "true", c: "true" }, differs: true },
  { key: "canvas.zoom", values: { a: "1", b: "1", c: "1" }, differs: false },
];

it("shows the flags that differ first, and all of them on request", async () => {
  render(<Flags rows={rows} sides={["a", "b", "c"]} />);
  expect(screen.getAllByRole("columnheader").map((h) => h.textContent)).toEqual(["Flag", "A", "B", "C"]);
  expect(screen.getByText("canvas.agent-diff.enabled")).toBeInTheDocument();
  expect(screen.queryByText("canvas.zoom")).toBeNull();
  await userEvent.click(screen.getByRole("radio", { name: /All \(2\)/ }));
  expect(screen.getByText("canvas.zoom")).toBeInTheDocument();
});

it("filters the flags by name or value", async () => {
  render(<Flags rows={rows} sides={["a", "b", "c"]} />);
  await userEvent.click(screen.getByRole("radio", { name: /All \(2\)/ }));
  await userEvent.type(screen.getByRole("searchbox", { name: "Search flags" }), "ZOOM");
  expect(screen.getByText("canvas.zoom")).toBeInTheDocument();
  expect(screen.queryByText("canvas.agent-diff.enabled")).toBeNull();
  await userEvent.clear(screen.getByRole("searchbox"));
  await userEvent.type(screen.getByRole("searchbox"), "nothing");
  expect(screen.getByText(/No flag matches/)).toBeInTheDocument();
});

it("says when the runs saved no flags", () => {
  render(<Flags rows={[]} sides={["a", "b"]} />);
  expect(screen.getByText(/No feature flags were recorded/)).toBeInTheDocument();
});
