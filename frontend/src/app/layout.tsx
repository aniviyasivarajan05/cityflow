import type { Metadata } from "next";
import { IBM_Plex_Sans } from "next/font/google";
import type { ReactNode } from "react";
import { CityProvider } from "@/components/city-provider";
import { Sidebar } from "@/components/sidebar";
import { TopBar } from "@/components/top-bar";
import "./globals.css";

const plexSans = IBM_Plex_Sans({
  subsets: ["latin"],
  weight: ["400", "500", "600"],
  variable: "--font-plex",
});

export const metadata: Metadata = {
  title: "CityFlow",
  description:
    "City map, current conditions and 24-hour weather and air quality forecasts",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en" className={plexSans.variable}>
      <body className="min-h-screen bg-page text-sm text-ink">
        <CityProvider>
          <TopBar />
          <div className="lg:flex">
            <Sidebar />
            <main className="min-w-0 flex-1 p-4">{children}</main>
          </div>
        </CityProvider>
      </body>
    </html>
  );
}
