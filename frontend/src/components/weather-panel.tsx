"use client";

import { CloudRain, Eye, Thermometer, Wind } from "lucide-react";
import { Measurement, MeasurementGrid } from "@/components/measurement";
import { Panel } from "@/components/panel";
import { Loading, Skeleton, Unavailable } from "@/components/request-state";
import { SourceNote } from "@/components/source-note";
import { getWeather, type CurrentWeather } from "@/lib/api";
import { useRequest } from "@/lib/use-request";

function WeatherDetails({ weather }: { weather: CurrentWeather }) {
  const visibilityKm =
    weather.visibility_m === null ? null : weather.visibility_m / 1000;

  return (
    <>
      <MeasurementGrid>
        <Measurement
          icon={Thermometer}
          label="Temperature"
          value={weather.temperature_c}
          unit="°C"
        />
        <Measurement
          icon={CloudRain}
          label={`Rain, ${weather.rain_interval_minutes} min`}
          value={weather.rain_mm}
          unit="mm"
        />
        <Measurement
          icon={Wind}
          label="Wind"
          value={weather.wind_speed_kmh}
          unit="km/h"
        />
        <Measurement
          icon={Eye}
          label="Visibility"
          value={visibilityKm}
          unit="km"
        />
      </MeasurementGrid>
      <SourceNote data={weather} kind="Modelled values" />
    </>
  );
}

export function WeatherPanel() {
  const { state, retry } = useRequest(getWeather);

  return (
    <Panel title="Weather">
      {state.status === "loading" && (
        <Loading label="Loading weather…">
          <Skeleton className="m-4 min-h-32 flex-1" />
        </Loading>
      )}
      {state.status === "error" && (
        <Unavailable
          title="Weather unavailable"
          description="Current conditions could not be loaded."
          retryLabel="Reload weather"
          onRetry={retry}
        />
      )}
      {state.status === "success" && <WeatherDetails weather={state.data} />}
    </Panel>
  );
}
