"use client";

import { Panel } from "@/components/panel";
import { ErrorMessage, LoadingMessage } from "@/components/request-message";
import { getCity, type City } from "@/lib/api";
import { useRequest } from "@/lib/use-request";

function CityDetails({ city }: { city: City }) {
  return (
    <>
      <p className="text-xl font-semibold text-slate-900">{city.name}</p>
      <p className="mt-1 text-slate-700">
        {city.state}, {city.country}
      </p>
      <dl className="mt-4 flex flex-wrap gap-x-8 gap-y-2 text-sm">
        <div>
          <dt className="text-slate-600">Latitude</dt>
          <dd className="font-medium tabular-nums">{city.latitude}°</dd>
        </div>
        <div>
          <dt className="text-slate-600">Longitude</dt>
          <dd className="font-medium tabular-nums">{city.longitude}°</dd>
        </div>
      </dl>
    </>
  );
}

export function CityPanel() {
  const { state, retry } = useRequest(getCity);

  return (
    <Panel title="Configured city">
      {state.status === "loading" && (
        <LoadingMessage>Loading the city…</LoadingMessage>
      )}
      {state.status === "error" && (
        <ErrorMessage
          title="City not loaded"
          description="The city configuration comes from the API, which could not be reached."
          retryLabel="Load city again"
          onRetry={retry}
        />
      )}
      {state.status === "success" && <CityDetails city={state.data} />}
    </Panel>
  );
}
