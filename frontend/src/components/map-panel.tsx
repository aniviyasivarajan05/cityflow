"use client";

import { CityMap } from "@/components/city-map";
import { useCity } from "@/components/city-provider";
import { Loading, Skeleton, Unavailable } from "@/components/request-state";

export function MapPanel() {
  const { state, retry } = useCity();

  return (
    <section
      aria-label="City map"
      className="flex h-[26rem] min-w-0 flex-col overflow-hidden rounded-md border border-line bg-white md:h-[32rem] lg:h-auto"
    >
      {state.status === "loading" && (
        <Loading label="Loading map…">
          <Skeleton className="flex-1" />
        </Loading>
      )}
      {state.status === "error" && (
        <Unavailable
          title="Map unavailable"
          description="The city location could not be loaded from the CityFlow API."
          retryLabel="Reload map"
          onRetry={retry}
        />
      )}
      {state.status === "success" && <CityMap city={state.data} />}
    </section>
  );
}
