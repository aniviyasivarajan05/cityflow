import {
  ChartColumn,
  ChartSpline,
  CircleDot,
  Construction,
  LayoutDashboard,
  Route,
  Siren,
  TrafficCone,
  Waypoints,
  type LucideIcon,
} from "lucide-react";

export interface NavigationItem {
  label: string;
  href: string;
  icon: LucideIcon;
}

export const navigation: NavigationItem[] = [
  { label: "Overview", href: "/", icon: LayoutDashboard },
  { label: "Traffic Analytics", href: "/analytics", icon: ChartColumn },
  { label: "Forecast Center", href: "/forecasts", icon: ChartSpline },
  { label: "Incident Center", href: "/incidents", icon: Siren },
  { label: "Road Network", href: "/network", icon: Waypoints },
  { label: "Route Planner", href: "/routes", icon: Route },
  { label: "City Traffic", href: "/city-traffic", icon: TrafficCone },
  { label: "Digital Twin", href: "/digital-twin", icon: Construction },
  { label: "Signals", href: "/signals", icon: CircleDot },
];
