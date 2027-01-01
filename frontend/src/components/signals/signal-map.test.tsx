import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import type { Map as MapLibreMap } from "maplibre-gl";
import type { ReactNode } from "react";
import { afterEach, expect, test, vi } from "vitest";
import { overview } from "@/test/signal-fixtures";
import { SignalLegend, SignalMap } from "./signal-map";

const map = vi.hoisted(() => ({
  handlers: {} as Record<string, () => void>,
  offset: 0,
  on(event: string, handler: () => void) {
    this.handlers[event] = handler;
  },
  off: vi.fn(),
  project: () => ({ x: 100 + map.offset, y: 50 }),
}));

vi.mock("@/components/base-map", () => ({
  BaseMap: ({ children }: { children: (map: MapLibreMap) => ReactNode }) =>
    children(map as unknown as MapLibreMap),
}));

afterEach(cleanup);

const renderMap = (onSelect = vi.fn()) =>
  render(
    <SignalMap
      signals={overview.inventory.signals}
      junctions={overview.junctions}
      selected="north"
      onSelect={onSelect}
    />,
  );

test("names the kind of every signal, not only by its look", () => {
  renderMap();
  const names = screen.getAllByRole("button").map((mark) => mark.getAttribute("aria-label"));
  expect(names).toEqual([
    "1, Round north, mapped signal",
    "2, M.G. Road west, hypothetical signal",
  ]);
  expect(
    screen.getByRole("img", { name: "Guessed signal, not compared: College Road" }),
  ).toBeTruthy();
});

test("selects a junction with a button that the keyboard reaches", () => {
  const onSelect = vi.fn();
  renderMap(onSelect);
  const [first, second] = screen.getAllByRole("button");
  expect(first.getAttribute("aria-pressed")).toBe("true");
  fireEvent.click(second);
  expect(onSelect).toHaveBeenCalledWith("west");
});

test("the marks follow the map", () => {
  renderMap();
  const [first] = screen.getAllByRole("button");
  expect(first.style.left).toBe("100px");
  map.offset = 30;
  act(() => map.handlers["move"]());
  expect(first.style.left).toBe("130px");
});

test("the legend says that hypothetical signals do not exist", () => {
  render(<SignalLegend />);
  const items = within(screen.getByRole("list")).getAllByRole("listitem");
  expect(items.map(({ textContent }) => textContent)).toEqual([
    "Mapped signal",
    "?Guessed signal",
    "Hypothetical signal (does not exist)",
  ]);
});
