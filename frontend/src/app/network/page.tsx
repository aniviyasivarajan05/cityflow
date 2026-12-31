import type { Metadata } from "next";
import { NetworkPage } from "@/components/network/network-page";

export const metadata: Metadata = {
  title: "Road Network | CityFlow",
  description: "Drivable roads and junctions of the city from OpenStreetMap",
};

export default function RoadNetworkPage() {
  return <NetworkPage />;
}
