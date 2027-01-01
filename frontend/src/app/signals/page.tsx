import type { Metadata } from "next";
import { Signals } from "@/components/signals/signals";

export const metadata: Metadata = {
  title: "Signals | CityFlow",
  description: "Simulated comparison of traffic signal plans in central Thrissur",
};

export default function SignalsPage() {
  return <Signals />;
}
