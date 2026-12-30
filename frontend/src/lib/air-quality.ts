import type { Status } from "@/components/status-label";

/** Categories defined by the US Environmental Protection Agency. */
export function getAqiCategory(aqi: number): Status {
  if (aqi <= 50) return { label: "Good", tone: "success" };
  if (aqi <= 100) return { label: "Moderate", tone: "warning" };
  if (aqi <= 150)
    return { label: "Unhealthy for sensitive groups", tone: "warning" };
  if (aqi <= 200) return { label: "Unhealthy", tone: "danger" };
  if (aqi <= 300) return { label: "Very unhealthy", tone: "danger" };
  return { label: "Hazardous", tone: "danger" };
}
