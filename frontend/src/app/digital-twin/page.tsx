import type { Metadata } from "next";
import { DigitalTwin } from "@/components/twin/digital-twin";

export const metadata: Metadata = {
  title: "Digital Twin | CityFlow",
  description: "Simulated effect of closed roads on the traffic in central Thrissur",
};

export default function DigitalTwinPage() {
  return <DigitalTwin />;
}
