import type { Metadata } from "next";
import { ForecastCenter } from "@/components/forecasts/forecast-center";

export const metadata: Metadata = {
  title: "Forecast Center | CityFlow",
  description:
    "Replay of speed forecasts for past times on San Francisco Bay Area freeways",
};

export default function ForecastsPage() {
  return <ForecastCenter />;
}
