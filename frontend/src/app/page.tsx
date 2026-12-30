import { AirQualityForecastPanel } from "@/components/air-quality-forecast-panel";
import { AirQualityPanel } from "@/components/air-quality-panel";
import { DataSources } from "@/components/data-sources";
import { MapPanel } from "@/components/map-panel";
import { WeatherForecastPanel } from "@/components/weather-forecast-panel";
import { WeatherPanel } from "@/components/weather-panel";

export default function OverviewPage() {
  return (
    <div className="space-y-4">
      <h1 className="text-[22px] leading-8 font-semibold">Overview</h1>
      <div className="grid gap-4 lg:h-[calc(100dvh-12rem)] lg:min-h-[35rem] lg:grid-cols-[minmax(0,1fr)_20rem]">
        <MapPanel />
        <div className="grid min-w-0 gap-4 md:grid-cols-2 lg:grid-cols-1 lg:grid-rows-2">
          <WeatherPanel />
          <AirQualityPanel />
        </div>
      </div>
      <div className="grid gap-4 xl:grid-cols-2">
        <WeatherForecastPanel />
        <AirQualityForecastPanel />
      </div>
      <DataSources />
    </div>
  );
}
