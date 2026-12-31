"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { navigation } from "@/config/navigation";

export function Sidebar() {
  const pathname = usePathname();

  return (
    <nav
      aria-label="Main"
      className="border-b border-line bg-white px-2 lg:sticky lg:top-14 lg:h-[calc(100dvh-3.5rem)] lg:w-48 lg:shrink-0 lg:border-r lg:border-b-0 lg:px-0 lg:py-4"
    >
      <ul className="flex lg:flex-col">
        {navigation.map(({ label, href, icon: Icon }) => (
          <li key={href}>
            <Link
              href={href}
              aria-current={pathname === href ? "page" : undefined}
              className="group flex h-10 items-center gap-2 border-b-2 border-transparent px-2 font-medium whitespace-nowrap text-ink-muted hover:text-ink aria-[current=page]:border-brand aria-[current=page]:text-ink lg:border-b-0 lg:border-l-2 lg:pl-3.5"
            >
              <Icon
                aria-hidden="true"
                className="size-4 max-sm:hidden group-aria-[current=page]:text-brand"
                strokeWidth={1.5}
              />
              {label}
            </Link>
          </li>
        ))}
      </ul>
    </nav>
  );
}
