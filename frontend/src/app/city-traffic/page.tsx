import type { Metadata } from "next";
import { CityTraffic } from "@/components/traffic/city-traffic";

export const metadata: Metadata = {
  title: "City Traffic | CityFlow",
  description: "Simulated weekday traffic on the roads of central Thrissur",
};

export default function CityTrafficPage() {
  return <CityTraffic />;
}
