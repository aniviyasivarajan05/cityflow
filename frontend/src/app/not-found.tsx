import type { Metadata } from "next";
import Link from "next/link";

export const metadata: Metadata = {
  title: "Page not found | CityFlow",
};

export default function NotFound() {
  return (
    <div className="rounded-md border border-line bg-white p-4">
      <h1 className="text-[22px] leading-8 font-semibold">Page not found</h1>
      <p className="mt-1 mb-4 text-ink-muted">
        This address does not match any page in CityFlow.
      </p>
      <Link
        href="/"
        className="inline-flex h-8 items-center rounded-md border border-line bg-white px-3 font-medium hover:bg-page"
      >
        Go to Overview
      </Link>
    </div>
  );
}
