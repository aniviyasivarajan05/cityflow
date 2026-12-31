"use client";

import { usePathname } from "next/navigation";
import { useCity } from "@/components/city-provider";
import { LocalTime } from "@/components/local-time";
import { LogoMark } from "@/components/logo-mark";
import { SystemStatus } from "@/components/system-status";
import { analyticsRegion, incidentsArea } from "@/config/region";

function CityName() {
  const { state } = useCity();

  if (state.status !== "success") {
    return (
      <p className="text-ink-muted">
        {state.status === "loading" ? "Loading city…" : "City unavailable"}
      </p>
    );
  }
  const { name, state: region, country, timezone } = state.data;
  return (
    <>
      <div className="min-w-0 leading-tight">
        <p className="truncate font-semibold">{name}</p>
        <p className="truncate text-xs text-ink-muted">
          {region}, {country}
        </p>
      </div>
      <LocalTime timeZone={timezone} />
    </>
  );
}

/** Replaces the city and its clock on pages with historical data from elsewhere. */
function RegionName({ name, location }: { name: string; location: string }) {
  return (
    <div className="min-w-0 leading-tight">
      <p className="truncate font-semibold">{name}</p>
      <p className="truncate text-xs text-ink-muted">{location}</p>
    </div>
  );
}

export function TopBar() {
  const pathname = usePathname();

  return (
    <header className="sticky top-0 z-30 flex h-14 items-center border-b border-line bg-white px-4">
      <p className="flex items-center gap-2 text-base font-semibold lg:w-44">
        <LogoMark />
        <span className="max-sm:sr-only">CityFlow</span>
      </p>
      <div className="ml-3 flex min-w-0 flex-1 items-center gap-4 border-l border-line pl-3 sm:gap-8 lg:ml-0 lg:pl-4">
        {analyticsRegion.paths.includes(pathname) ? (
          <RegionName {...analyticsRegion} />
        ) : pathname === incidentsArea.path ? (
          <RegionName {...incidentsArea} />
        ) : (
          <CityName />
        )}
      </div>
      <SystemStatus />
    </header>
  );
}
