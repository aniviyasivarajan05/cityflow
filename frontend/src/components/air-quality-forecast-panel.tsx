"use client";

import { ForecastPanel } from "@/components/forecast-panel";
import { HourlyPlot, type Series } from "@/components/hourly-plot";
import { getHourlyAirQuality, type AirQualityHour } from "@/lib/api";

const series: Series<AirQualityHour>[] = [
  {
    key: "pm2_5",
    label: "PM2.5",
    unit: "µg/m³",
    color: "var(--color-data-pm2-5)",
    shape: "line",
  },
  {
    key: "pm10",
    label: "PM10",
    unit: "µg/m³",
    color: "var(--color-data-pm10)",
    shape: "line",
  },
];

export function AirQualityForecastPanel() {
  return (
    <ForecastPanel
      title="PM2.5 and PM10, next 24 hours"
      request={getHourlyAirQuality}
      series={series}
    >
      {(hours, timeZone) => (
        <HourlyPlot
          title="Hourly PM2.5 and PM10"
          hours={hours}
          series={series}
          axisLabel="Concentration (µg/m³)"
          domain={[0, "auto"]}
          height={288}
          timeZone={timeZone}
        />
      )}
    </ForecastPanel>
  );
}
