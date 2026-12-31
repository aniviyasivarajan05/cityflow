import { existsSync, readFileSync } from "node:fs";
import path from "node:path";
import type { NextConfig } from "next";

// Next.js only reads .env files in this folder; the project keeps one at its root.
const rootEnvFile = path.resolve(process.cwd(), "../.env");
if (existsSync(rootEnvFile)) {
  process.loadEnvFile(rootEnvFile);
}

// The levels are defined once for the whole project, outside this folder.
const levelsFile = path.resolve(process.cwd(), "../shared/congestion-levels.json");

const nextConfig: NextConfig = {
  agentRules: false,
  experimental: { agentUpgrade: false },
  env: {
    NEXT_PUBLIC_API_BASE_URL:
      process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://127.0.0.1:8000",
    NEXT_PUBLIC_LIVE_DATA_REFRESH_SECONDS:
      process.env.LIVE_DATA_CACHE_SECONDS ?? "900",
    NEXT_PUBLIC_CONGESTION_LEVELS: readFileSync(levelsFile, "utf8"),
  },
};

export default nextConfig;
