import { TrafficSource } from "@/components/analytics/traffic-source";
import { ExternalLink } from "@/components/external-link";
import type { SourceInfo } from "@/lib/alerts";
import { LEVELS } from "@/lib/congestion";
import { formatPercent } from "@/lib/format";

/** Explains the levels and credits the sources of data and map. */
export function SourceFooter({ info }: { info: SourceInfo }) {
  const [severe, congested, slow, free] = LEVELS;
  return (
    <footer className="space-y-1 text-xs text-ink-muted">
      <p>
        Congestion levels by share of the free-flow speed: {free.label.toLowerCase()} from{" "}
        {formatPercent(free.from_ratio)}, {slow.label.toLowerCase()} from{" "}
        {formatPercent(slow.from_ratio)}, {congested.label.toLowerCase()} from{" "}
        {formatPercent(congested.from_ratio)}, and {severe.label.toLowerCase()} below. The limits
        of {formatPercent(free.from_ratio)} and {formatPercent(congested.from_ratio)} are
        assumptions. Identifier of the detection: {info.version}.
      </p>
      {info.data ? (
        <TrafficSource source={info.data} />
      ) : (
        <p>
          Roads:{" "}
          <ExternalLink href="https://www.openstreetmap.org/copyright">
            © OpenStreetMap contributors
          </ExternalLink>
          , available under the{" "}
          <ExternalLink href="https://opendatacommons.org/licenses/odbl/1-0/">
            Open Database Licence
          </ExternalLink>
          . Map: <ExternalLink href="https://openfreemap.org">OpenFreeMap</ExternalLink>, ©{" "}
          <ExternalLink href="https://www.openmaptiles.org/">OpenMapTiles</ExternalLink>.
          Simulated with{" "}
          <ExternalLink href="https://eclipse.dev/sumo/">Eclipse SUMO</ExternalLink>.
        </p>
      )}
    </footer>
  );
}
