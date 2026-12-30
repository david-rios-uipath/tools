import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Flags } from "./Flags";

const rows = [
  { key: "canvas.agent-diff.enabled", before: "false", after: "true", differs: true },
  { key: "canvas.zoom", before: "1", after: "1", differs: false },
];

it("shows the flags that differ first, and all of them on request", async () => {
  render(<Flags rows={rows} />);
  expect(screen.getByText("canvas.agent-diff.enabled")).toBeInTheDocument();
  expect(screen.queryByText("canvas.zoom")).toBeNull();
  await userEvent.click(screen.getByRole("radio", { name: /All \(2\)/ }));
  expect(screen.getByText("canvas.zoom")).toBeInTheDocument();
});

it("says when the runs saved no flags", () => {
  render(<Flags rows={[]} />);
  expect(screen.getByText(/No feature flags were recorded/)).toBeInTheDocument();
});
