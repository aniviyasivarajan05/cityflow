const API_BASE_URL =
  process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://127.0.0.1:8000";
const REQUEST_TIMEOUT_MS = 5000;

export interface Health {
  status: "ok";
}

export interface City {
  name: string;
  state: string;
  country: string;
  latitude: number;
  longitude: number;
}

async function get<T>(path: string): Promise<T> {
  const response = await fetch(`${API_BASE_URL}${path}`, {
    cache: "no-store",
    signal: AbortSignal.timeout(REQUEST_TIMEOUT_MS),
  });
  if (!response.ok) {
    throw new Error(`GET ${path} returned ${response.status}`);
  }
  return response.json();
}

export const getHealth = () => get<Health>("/api/v1/health");
export const getCity = () => get<City>("/api/v1/city");
