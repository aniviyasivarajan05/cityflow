export const API_BASE_URL =
  process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://127.0.0.1:8000";
// Longer than the backend's own limit for calls to the data provider.
const REQUEST_TIMEOUT_MS = 10_000;

interface Health {
  status: "ok";
}

export interface ServiceStatus {
  status: "up" | "down";
}

export interface Services {
  postgres: ServiceStatus;
  redis: ServiceStatus;
}

interface Readiness {
  services: Services;
}

export interface City {
  name: string;
  state: string;
  country: string;
  latitude: number;
  longitude: number;
  timezone: string;
}

export interface LiveData {
  updated_at: string;
  source: { name: string; url: string };
}

export interface CurrentWeather extends LiveData {
  temperature_c: number | null;
  rain_mm: number | null;
  rain_interval_minutes: number;
  wind_speed_kmh: number | null;
  visibility_m: number | null;
}

export interface CurrentAirQuality extends LiveData {
  pm2_5: number | null;
  pm10: number | null;
  us_aqi: number | null;
}

export interface WeatherHour {
  time: string;
  temperature_c: number | null;
  rain_mm: number | null;
}

export interface AirQualityHour {
  time: string;
  pm2_5: number | null;
  pm10: number | null;
}

export interface Hourly<T> extends LiveData {
  hours: T[];
  /** True when values were interpolated to fall on the city's local hours. */
  interpolated?: boolean;
}

/** Carries the message of the API, which is written for users. */
export class ApiError extends Error {}

async function readError(
  response: Response,
  path: string,
  method = "GET",
): Promise<Error> {
  const body = await response.json().catch(() => null);
  const message = body?.error?.message;
  return typeof message === "string"
    ? new ApiError(message)
    : new Error(`${method} ${path} returned ${response.status}`);
}

/** Rejects unless the response has an accepted status and contains `field`. */
export async function get<T extends object>(
  path: string,
  field: keyof T & string,
  acceptedErrorStatus?: number,
): Promise<T> {
  const response = await fetch(`${API_BASE_URL}${path}`, {
    cache: "no-store",
    signal: AbortSignal.timeout(REQUEST_TIMEOUT_MS),
  });
  if (!response.ok && response.status !== acceptedErrorStatus) {
    throw await readError(response, path);
  }
  const body = await response.json();
  if (!(field in body)) {
    throw new Error(`GET ${path} returned an unexpected response`);
  }
  return body;
}

/** Sends a change. Rejects unless it was accepted and the response contains `field`. */
export async function post<T extends object>(
  path: string,
  field: keyof T & string,
  content?: object,
): Promise<T> {
  const response = await fetch(`${API_BASE_URL}${path}`, {
    method: "POST",
    headers: content && { "Content-Type": "application/json" },
    body: content && JSON.stringify(content),
    signal: AbortSignal.timeout(REQUEST_TIMEOUT_MS),
  });
  if (!response.ok) throw await readError(response, path, "POST");
  const body = await response.json();
  if (!(field in body)) {
    throw new Error(`POST ${path} returned an unexpected response`);
  }
  return body;
}

export const getCity = () => get<City>("/api/v1/city", "name");
export const getWeather = () =>
  get<CurrentWeather>("/api/v1/weather/current", "updated_at");
export const getAirQuality = () =>
  get<CurrentAirQuality>("/api/v1/air-quality/current", "updated_at");
export const getHourlyWeather = () =>
  get<Hourly<WeatherHour>>("/api/v1/weather/hourly", "hours");
export const getHourlyAirQuality = () =>
  get<Hourly<AirQualityHour>>("/api/v1/air-quality/hourly", "hours");

const getHealth = () => get<Health>("/api/v1/health", "status");
// The readiness report is also returned with status 503 when a service is down.
const getReadiness = () =>
  get<Readiness>("/api/v1/health/ready", "services", 503);

/** Rejects if the API is unreachable. Resolves to null if only readiness is unknown. */
export async function getServices(): Promise<Services | null> {
  await getHealth();
  return getReadiness().then(
    ({ services }) => services,
    () => null,
  );
}
