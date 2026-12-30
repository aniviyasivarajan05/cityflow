"use client";

import { CircleDot, Gauge, Grip } from "lucide-react";
import { Measurement, MeasurementGrid } from "@/components/measurement";
import { Panel } from "@/components/panel";
import { Loading, Skeleton, Unavailable } from "@/components/request-state";
import { SourceNote } from "@/components/source-note";
import { StatusLabel } from "@/components/status-label";
import { getAqiCategory } from "@/lib/air-quality";
import { getAirQuality, type CurrentAirQuality } from "@/lib/api";
import { useRequest } from "@/lib/use-request";

function AirQualityDetails({ airQuality }: { airQuality: CurrentAirQuality }) {
  const { us_aqi: aqi, pm2_5, pm10 } = airQuality;

  return (
    <>
      <MeasurementGrid>
        <Measurement
          icon={Gauge}
          label="US AQI, all pollutants"
          value={aqi}
          className="col-span-2"
        >
          {aqi !== null && <StatusLabel {...getAqiCategory(aqi)} />}
        </Measurement>
        <Measurement icon={CircleDot} label="PM2.5" value={pm2_5} unit="µg/m³" />
        <Measurement icon={Grip} label="PM10" value={pm10} unit="µg/m³" />
      </MeasurementGrid>
      <SourceNote data={airQuality} kind="Modelled values" />
    </>
  );
}

export function AirQualityPanel() {
  const { state, retry } = useRequest(getAirQuality);

  return (
    <Panel title="Air quality">
      {state.status === "loading" && (
        <Loading label="Loading air quality…">
          <Skeleton className="m-4 min-h-32 flex-1" />
        </Loading>
      )}
      {state.status === "error" && (
        <Unavailable
          title="Air quality unavailable"
          description="Current values could not be loaded."
          retryLabel="Reload air quality"
          onRetry={retry}
        />
      )}
      {state.status === "success" && (
        <AirQualityDetails airQuality={state.data} />
      )}
    </Panel>
  );
}
