import { ExternalLink } from "@/components/external-link";

export function DataSources() {
  return (
    <footer className="text-xs text-ink-muted">
      <p>
        Map: <ExternalLink href="https://openfreemap.org">OpenFreeMap</ExternalLink>
        , © <ExternalLink href="https://www.openmaptiles.org/">OpenMapTiles</ExternalLink>
        , data from{" "}
        <ExternalLink href="https://www.openstreetmap.org/copyright">
          OpenStreetMap
        </ExternalLink>
        . Weather and air quality:{" "}
        <ExternalLink href="https://open-meteo.com/">
          Weather data by Open-Meteo.com
        </ExternalLink>{" "}
        (
        <ExternalLink href="https://creativecommons.org/licenses/by/4.0/">
          CC BY 4.0
        </ExternalLink>
        ), with air quality from the{" "}
        <ExternalLink href="https://atmosphere.copernicus.eu/">
          Copernicus Atmosphere Monitoring Service
        </ExternalLink>
        . All values are modelled, not measured by local sensors.
      </p>
    </footer>
  );
}
