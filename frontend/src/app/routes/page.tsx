import type { Metadata } from "next";
import { RoutePlanner } from "@/components/routes/route-planner";

export const metadata: Metadata = {
  title: "Route Planner | CityFlow",
  description: "Compare routes by car by time, distance and estimated CO₂",
};

export default function RoutesPage() {
  return <RoutePlanner />;
}
