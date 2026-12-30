import { readFileSync } from "node:fs";
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, test } from "vitest";
import NotFound from "./not-found";

afterEach(cleanup);

test("explains that the page is missing and links to the overview", () => {
  render(<NotFound />);

  expect(screen.getByRole("heading", { level: 1 }).textContent).toBe(
    "Page not found",
  );
  expect(
    screen.getByRole("link", { name: "Go to Overview" }).getAttribute("href"),
  ).toBe("/");
});

test("the styles allow only the light theme", () => {
  const styles = readFileSync("src/app/globals.css", "utf8");

  expect(styles).toMatch(/:root\s*{\s*color-scheme: only light;/);
  expect(styles).not.toContain("prefers-color-scheme");
});
