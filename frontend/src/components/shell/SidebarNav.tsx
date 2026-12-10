"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState } from "react";

const NAV_ITEMS = [
  { href: "/", label: "Overview", description: "System counts & recent activity" },
  { href: "/portfolios", label: "Portfolios", description: "Holdings & exposure analysis" },
  { href: "/news", label: "News Explorer", description: "Ingested articles & entities" },
  { href: "/events", label: "Financial Events", description: "Deduplicated event records" },
  { href: "/sentiment", label: "Sentiment Analytics", description: "FinBERT segments & skip reasons" },
];

function isActiveRoute(pathname: string, href: string): boolean {
  if (href === "/") return pathname === "/";
  return pathname === href || pathname.startsWith(`${href}/`);
}

export function SidebarLinks({ onNavigate }: { onNavigate?: () => void }) {
  const pathname = usePathname();

  return (
    <nav aria-label="Primary navigation" className="space-y-1 px-3 py-4">
      {NAV_ITEMS.map((item) => {
        const active = isActiveRoute(pathname, item.href);
        return (
          <Link
            key={item.href}
            href={item.href}
            onClick={onNavigate}
            className={`block rounded-md px-3 py-2.5 transition-colors ${
              active
                ? "bg-[#0F2942] text-white shadow-2xs"
                : "text-slate-700 hover:bg-slate-100 hover:text-[#0F2942]"
            }`}
          >
            <div className="text-sm font-medium">{item.label}</div>
            <div
              className={`mt-0.5 text-[11px] ${
                active ? "text-slate-300" : "text-slate-500"
              }`}
            >
              {item.description}
            </div>
          </Link>
        );
      })}
    </nav>
  );
}

export function MobileNavToggle() {
  const [open, setOpen] = useState(false);

  return (
    <div className="lg:hidden">
      <button
        type="button"
        onClick={() => setOpen((prev) => !prev)}
        aria-expanded={open}
        aria-label="Toggle navigation menu"
        className="inline-flex items-center gap-1.5 rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-medium text-[#0F2942] hover:bg-slate-50"
      >
        <span>{open ? "Close" : "Menu"}</span>
      </button>

      {open && (
        <div className="fixed inset-x-0 top-14 z-40 border-b border-slate-200 bg-white shadow-md">
          <SidebarLinks onNavigate={() => setOpen(false)} />
        </div>
      )}
    </div>
  );
}
