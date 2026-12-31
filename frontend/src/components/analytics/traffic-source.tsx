import { ExternalLink } from "@/components/external-link";
import type { Dataset } from "@/lib/analytics";

type Source = Pick<Dataset, "name" | "source_url" | "licence" | "licence_url">;

/** Credits the traffic data and the map, as their licences require. */
export function TrafficSource({ source }: { source: Source }) {
  return (
    <p>
      Traffic: <ExternalLink href={source.source_url}>{source.name}</ExternalLink> by
      Semin Kwak (
      <ExternalLink href={source.licence_url}>{source.licence}</ExternalLink>), cleaned
      and aggregated by CityFlow. Map:{" "}
      <ExternalLink href="https://openfreemap.org">OpenFreeMap</ExternalLink>, ©{" "}
      <ExternalLink href="https://www.openmaptiles.org/">OpenMapTiles</ExternalLink>,
      data from{" "}
      <ExternalLink href="https://www.openstreetmap.org/copyright">
        OpenStreetMap
      </ExternalLink>
      .
    </p>
  );
}
