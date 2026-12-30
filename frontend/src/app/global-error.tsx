"use client";

import { Unavailable } from "@/components/request-state";
import "./globals.css";

/** Replaces the whole layout, because the error may come from the layout itself. */
export default function GlobalError() {
  return (
    <html lang="en">
      <body className="min-h-screen bg-page p-4 text-sm text-ink">
        <title>Something went wrong | CityFlow</title>
        <main className="rounded-md border border-line bg-white">
          <Unavailable
            title="Something went wrong"
            description="CityFlow could not show this page."
            retryLabel="Reload page"
            onRetry={() => window.location.reload()}
          />
        </main>
      </body>
    </html>
  );
}
