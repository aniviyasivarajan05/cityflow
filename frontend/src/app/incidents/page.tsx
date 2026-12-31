import type { Metadata } from "next";
import { IncidentCenter } from "@/components/incidents/incident-center";

export const metadata: Metadata = {
  title: "Incident Center | CityFlow",
  description: "Unusual traffic in historical readings from 2017 and on simulated days",
};

export default function IncidentsPage() {
  return <IncidentCenter />;
}
