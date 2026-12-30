"use client";

import { createContext, useContext, type ReactNode } from "react";
import { getCity, type City } from "@/lib/api";
import { useRequest, type RequestState } from "@/lib/use-request";

interface CityContextValue {
  state: RequestState<City>;
  retry: () => void;
}

const CityContext = createContext<CityContextValue | null>(null);

/** Loads the city once for the top bar, the map and the time labels. */
export function CityProvider({ children }: { children: ReactNode }) {
  return <CityContext value={useRequest(getCity)}>{children}</CityContext>;
}

export function useCity(): CityContextValue {
  const value = useContext(CityContext);
  if (!value) throw new Error("useCity must be used inside CityProvider");
  return value;
}

/** Undefined until the city has loaded, which selects the visitor's own zone. */
export function useTimeZone(): string | undefined {
  const { state } = useCity();
  return state.status === "success" ? state.data.timezone : undefined;
}
