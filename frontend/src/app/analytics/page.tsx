import type { Metadata } from "next";
import { AnalyticsDashboard } from "@/components/analytics/analytics-dashboard";

export const metadata: Metadata = {
  title: "Traffic Analytics | CityFlow",
  description: "Historical freeway speeds and congestion in the San Francisco Bay Area",
};

export default function AnalyticsPage() {
  return <AnalyticsDashboard />;
}
