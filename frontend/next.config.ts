import { existsSync } from "node:fs";
import path from "node:path";
import type { NextConfig } from "next";

// Next.js only reads .env files in this folder; the project keeps one at its root.
const rootEnvFile = path.resolve(process.cwd(), "../.env");
if (existsSync(rootEnvFile)) {
  process.loadEnvFile(rootEnvFile);
}

const nextConfig: NextConfig = {
  agentRules: false,
  experimental: { agentUpgrade: false },
  env: {
    NEXT_PUBLIC_API_BASE_URL:
      process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://127.0.0.1:8000",
    NEXT_PUBLIC_LIVE_DATA_REFRESH_SECONDS:
      process.env.LIVE_DATA_CACHE_SECONDS ?? "900",
  },
};

export default nextConfig;
