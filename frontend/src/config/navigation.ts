import { ChartColumn, LayoutDashboard, type LucideIcon } from "lucide-react";

export interface NavigationItem {
  label: string;
  href: string;
  icon: LucideIcon;
}

export const navigation: NavigationItem[] = [
  { label: "Overview", href: "/", icon: LayoutDashboard },
  { label: "Traffic Analytics", href: "/analytics", icon: ChartColumn },
];
