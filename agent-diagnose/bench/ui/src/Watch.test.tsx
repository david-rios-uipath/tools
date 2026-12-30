import { act, fireEvent, render, screen } from "@testing-library/react";
import { vi } from "vitest";
import fixture from "./fixtures/report.json";
import { Watch } from "./Watch";
import { ComparisonResponse } from "./api";
import { must } from "./test-utils";

const c = ComparisonResponse.parse(fixture).comparison;
const lines = [
  { t: 2, kind: "text", text: "Checking login.", error: false },
  { t: 3, kind: "call", text: "$ uip login status", error: false },
  { t: 40, kind: "result", text: "boom", error: true },
];

beforeEach(() => {
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify(lines))));
});
afterEach(() => vi.unstubAllGlobals());

it("plays the run's video beside its terminal, marking what has happened so far", async () => {
  render(<Watch comparison={c} />);
  const video = screen.getByTestId<HTMLVideoElement>("run-video");
  expect(video.getAttribute("src")).toMatch(/\/files\/.+\/before-1\/video.webm$/);
  await screen.findByText("$ uip login status");
  Object.defineProperty(video, "currentTime", { value: 5, writable: true });
  act(() => { fireEvent.timeUpdate(video); });
  expect(must(screen.getByText("$ uip login status").closest("[data-line]")).getAttribute("data-past")).toBe("true");
  expect(must(screen.getByText("boom").closest("[data-line]")).getAttribute("data-past")).toBe("false");
});

it("seeks the video when a line is clicked", async () => {
  render(<Watch comparison={c} />);
  const video = screen.getByTestId<HTMLVideoElement>("run-video");
  fireEvent.click(await screen.findByText("boom"));
  expect(video.currentTime).toBe(40);
});
