import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { defineConfig } from "vitest/config";

export default defineConfig({
  resolve: {
    alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) },
  },
  test: {
    environment: "jsdom",
    env: {
      NEXT_PUBLIC_CONGESTION_LEVELS: readFileSync(
        new URL("../shared/congestion-levels.json", import.meta.url),
        "utf8",
      ),
    },
    include: ["src/**/*.test.{ts,tsx}"],
  },
});
