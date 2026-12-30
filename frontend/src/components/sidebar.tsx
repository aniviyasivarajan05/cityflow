"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { navigation } from "@/config/navigation";

export function Sidebar() {
  const pathname = usePathname();

  return (
    <aside className="bg-slate-900 text-white md:w-60 md:shrink-0">
      <div className="flex items-center gap-6 px-4 py-3 md:sticky md:top-0 md:flex-col md:items-stretch md:px-4 md:py-6">
        <p className="text-lg font-semibold md:px-3">CityFlow</p>
        <nav aria-label="Main">
          <ul className="flex gap-1 md:flex-col">
            {navigation.map(({ label, href }) => (
              <li key={href}>
                <Link
                  href={href}
                  aria-current={pathname === href ? "page" : undefined}
                  className="block rounded-md px-3 py-2 text-sm font-medium text-slate-200 hover:bg-slate-800 focus-visible:outline-2 focus-visible:outline-white aria-[current=page]:bg-teal-800 aria-[current=page]:text-white"
                >
                  {label}
                </Link>
              </li>
            ))}
          </ul>
        </nav>
      </div>
    </aside>
  );
}
