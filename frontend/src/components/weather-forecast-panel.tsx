"use client";

import { ForecastPanel } from "@/components/forecast-panel";
import { HourlyPlot, type Series } from "@/components/hourly-plot";
import { getPaddedTicks } from "@/lib/axis";
import { getHourlyWeather, type WeatherHour } from "@/lib/api";

const temperature: Series<WeatherHour> = {
  key: "temperature_c",
  label: "Temperature",
  unit: "°C",
  color: "var(--color-data-temperature)",
  shape: "line",
};
const rain: Series<WeatherHour> = {
  key: "rain_mm",
  label: "Rainfall",
  unit: "mm",
  color: "var(--color-data-rain)",
  shape: "bar",
};

/** A top value of at least 1 mm keeps the scale usable when little rain is due. */
function getRainAxisTop(hours: WeatherHour[]): number {
  return Math.ceil(Math.max(1, ...hours.map(({ rain_mm }) => rain_mm ?? 0)));
}

/** The two units have separate plots over one time axis instead of two y-axes. */
export function WeatherForecastPanel() {
  return (
    <ForecastPanel
      title="Temperature and rainfall, next 24 hours"
      request={getHourlyWeather}
      series={[temperature, rain]}
    >
      {(hours, timeZone) => {
        const rainTop = getRainAxisTop(hours);
        return (
          <>
            <HourlyPlot
              title="Hourly temperature"
              hours={hours}
              series={[temperature]}
              axisLabel="Temperature (°C)"
              ticks={getPaddedTicks(hours.map((hour) => hour.temperature_c))}
              height={160}
              timeZone={timeZone}
              showTimeAxis={false}
              syncId="weather"
              tooltipSeries={[temperature, rain]}
            />
            <HourlyPlot
              title="Hourly rainfall"
              hours={hours}
              series={[rain]}
              axisLabel="Rain (mm)"
              ticks={[0, rainTop / 2, rainTop]}
              height={128}
              timeZone={timeZone}
              syncId="weather"
              tooltipSeries={[]}
            />
          </>
        );
      }}
    </ForecastPanel>
  );
}
