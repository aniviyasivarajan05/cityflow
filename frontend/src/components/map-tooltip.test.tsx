import { cleanup, render, screen } from "@testing-library/react";
import type { Map as MapLibreMap } from "maplibre-gl";
import { afterEach, expect, test, vi } from "vitest";
import { MapTooltip, placeTooltip } from "./map-tooltip";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

test("opens towards the centre of the map", () => {
  expect(placeTooltip(100, 80, 600)).toBe(112);
  expect(placeTooltip(500, 80, 600)).toBe(408);
});

test("a wide info box on a narrow map stays inside", () => {
  // The map card on City Traffic at a page width of 375 px
  const start = placeTooltip(85, 272, 341);
  expect(start).toBe(65);
  expect(start + 272).toBeLessThanOrEqual(341);
  expect(placeTooltip(300, 330, 341)).toBeGreaterThanOrEqual(0);
});

test("uses the drawn size of the info box", () => {
  vi.spyOn(HTMLElement.prototype, "offsetWidth", "get").mockReturnValue(272);
  vi.spyOn(HTMLElement.prototype, "offsetHeight", "get").mockReturnValue(50);
  const map = { getContainer: () => ({ clientWidth: 341, clientHeight: 416 }) };
  render(
    <MapTooltip map={map as unknown as MapLibreMap} x={85} y={400}>
      High Road
    </MapTooltip>,
  );
  const { left, top } = screen.getByText("High Road").style;
  expect([left, top]).toEqual(["65px", "338px"]);
});
