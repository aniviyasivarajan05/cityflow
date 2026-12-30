import { ApiStatusPanel } from "@/components/api-status-panel";
import { CityPanel } from "@/components/city-panel";

export default function OverviewPage() {
  return (
    <>
      <h1 className="text-2xl font-semibold">Overview</h1>
      <p className="mt-3 max-w-2xl leading-relaxed text-slate-700">
        CityFlow is an urban mobility platform being built for traffic
        forecasting, congestion analysis, routing and simulation. This release
        provides the platform foundation: city configuration and service
        monitoring.
      </p>
      <div className="mt-8 grid gap-4 lg:grid-cols-2">
        <CityPanel />
        <ApiStatusPanel />
      </div>
    </>
  );
}
