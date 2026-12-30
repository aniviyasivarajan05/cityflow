const HOUR_COUNT = 24;
const source = { name: "Open-Meteo", url: "https://open-meteo.com/" };

const hourTimes = Array.from({ length: HOUR_COUNT }, (_, hour) =>
  // Whole hours in Asia/Kolkata, starting at midnight on 5 January.
  new Date(Date.UTC(2026, 0, 4, 18 + hour, 30)).toISOString(),
);

export const city = {
  name: "Thrissur",
  state: "Kerala",
  country: "India",
  latitude: 10.5276,
  longitude: 76.2144,
  timezone: "Asia/Kolkata",
};

export const weather = {
  updated_at: "2026-01-05T04:45:00Z",
  source,
  temperature_c: 31.4,
  rain_mm: 0,
  rain_interval_minutes: 15,
  wind_speed_kmh: 12.5,
  visibility_m: 17580,
};

export const airQuality = {
  updated_at: "2026-01-05T04:00:00Z",
  source,
  pm2_5: 18.3,
  pm10: 27.9,
  us_aqi: 64,
};

export const hourlyWeather = {
  updated_at: "2026-01-05T00:05:00Z",
  source,
  hours: hourTimes.map((time, hour) => ({
    time,
    temperature_c: 20 + hour / 10,
    rain_mm: hour === 1 ? null : 0.4,
  })),
};

export const hourlyAirQuality = {
  updated_at: "2026-01-05T00:05:00Z",
  source,
  interpolated: true,
  hours: hourTimes.map((time, hour) => ({ time, pm2_5: 10 + hour, pm10: 40 + hour })),
};

export const servicesUp = {
  services: { postgres: { status: "up" }, redis: { status: "up" } },
};

const responses: Record<string, object> = {
  "/api/v1/health": { status: "ok" },
  "/api/v1/health/ready": servicesUp,
  "/api/v1/city": city,
  "/api/v1/weather/current": weather,
  "/api/v1/weather/hourly": hourlyWeather,
  "/api/v1/air-quality/current": airQuality,
  "/api/v1/air-quality/hourly": hourlyAirQuality,
};

/** Stands in for the CityFlow API when every service is working. */
export async function respond(url: string): Promise<Response> {
  return Response.json(responses[new URL(url).pathname]);
}
