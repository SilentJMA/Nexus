"use client";

import { useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useI18n } from "@/lib/i18n";
import { NAV, locate, visiblePages } from "@/lib/navigation";
import { useCurrentUser } from "@/lib/useCurrentUser";

interface SidebarProps {
  collapsed: boolean;
  onToggle: () => void;
  mobileOpen: boolean;
  onMobileClose: () => void;
  darkMode: boolean;
  onToggleDarkMode: () => void;
}

function Icon({ d, className = "h-[18px] w-[18px]" }: { d: string; className?: string }) {
  return (
    <svg className={`shrink-0 ${className}`} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.6} aria-hidden>
      <path strokeLinecap="round" strokeLinejoin="round" d={d} />
    </svg>
  );
}

const SUN = "M12 3v2.25m6.364.386-1.591 1.591M21 12h-2.25m-.386 6.364-1.591-1.591M12 18.75V21m-4.773-4.227-1.591 1.591M5.25 12H3m4.227-4.773L5.636 5.636M15.75 12a3.75 3.75 0 1 1-7.5 0 3.75 3.75 0 0 1 7.5 0Z";
const MOON = "M21.752 15.002A9.72 9.72 0 0 1 18 15.75c-5.385 0-9.75-4.365-9.75-9.75 0-1.33.266-2.597.748-3.752A9.753 9.753 0 0 0 3 11.25C3 16.635 7.365 21 12.75 21a9.753 9.753 0 0 0 9.002-5.998Z";
const COLLAPSE = "M18.75 19.5l-7.5-7.5 7.5-7.5m-6 15L5.25 12l7.5-7.5";

export default function Sidebar({ collapsed, onToggle, mobileOpen, onMobileClose, darkMode, onToggleDarkMode }: SidebarProps) {
  const pathname = usePathname();
  const { t } = useI18n();
  const { me, isAdmin } = useCurrentUser();
  const [hovered, setHovered] = useState(false);

  // Collapsed, the rail expands while the pointer is over it.
  const expanded = !collapsed || hovered;
  const current = locate(pathname)?.section.id;
  const sections = NAV.filter((s) => visiblePages(s, isAdmin).length > 0);

  const item = "flex h-9 w-full items-center gap-3 rounded-md px-2.5 text-2sm font-medium transition-colors";
  const idle = "text-sidebar-foreground hover:bg-sidebar-hover-bg hover:text-sidebar-active";

  return (
    <>
      <div
        className={`fixed inset-0 z-40 bg-black/40 transition-opacity lg:hidden ${mobileOpen ? "opacity-100" : "pointer-events-none opacity-0"}`}
        onClick={onMobileClose}
      />

      <aside
        onMouseEnter={() => collapsed && setHovered(true)}
        onMouseLeave={() => setHovered(false)}
        className={`sidebar-transition fixed inset-y-0 start-0 z-50 flex flex-col border-e border-sidebar-border bg-sidebar-bg ${
          expanded ? "w-[var(--shell-sidebar)]" : "w-[var(--shell-sidebar-collapsed)]"
        } ${collapsed && hovered ? "shadow-xl" : ""} ${mobileOpen ? "max-lg:translate-x-0" : "max-lg:-translate-x-full"} lg:translate-x-0`}
      >
        {/* Product mark — same height as the top bar so the two read as one frame */}
        <div className="flex h-[var(--shell-header)] shrink-0 items-center gap-2.5 border-b border-sidebar-border px-4">
          <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-md bg-primary text-2xs font-bold tracking-wide text-primary-foreground">
            NX
          </div>
          {expanded && (
            <div className="min-w-0 leading-tight">
              <p className="truncate text-sm font-semibold text-sidebar-active">Nexus</p>
              <p className="truncate text-2xs text-sidebar-foreground">{t("nav.tagline")}</p>
            </div>
          )}
        </div>

        <nav className="scrollbar-thin flex-1 overflow-y-auto px-2.5 py-3">
          <ul className="flex flex-col gap-0.5">
            {sections.map((section) => {
              const active = section.id === current;
              return (
                <li key={section.id}>
                  <Link
                    href={visiblePages(section, isAdmin)[0].href}
                    onClick={onMobileClose}
                    aria-current={active ? "page" : undefined}
                    title={expanded ? undefined : t(section.labelKey)}
                    className={`${item} ${active ? "bg-accent text-primary" : idle}`}
                  >
                    <Icon d={section.icon} />
                    {expanded && <span className="truncate">{t(section.labelKey)}</span>}
                  </Link>
                </li>
              );
            })}
          </ul>
        </nav>

        <div className="shrink-0 border-t border-sidebar-border px-2.5 py-2.5">
          <button onClick={onToggleDarkMode} className={`${item} ${idle}`} title={expanded ? undefined : t(darkMode ? "nav.lightMode" : "nav.darkMode")}>
            <Icon d={darkMode ? SUN : MOON} />
            {expanded && <span className="truncate">{darkMode ? t("nav.lightMode") : t("nav.darkMode")}</span>}
          </button>
          <button onClick={onToggle} className={`${item} ${idle} hidden lg:flex`} title={expanded ? undefined : t("nav.collapse")}>
            <Icon d={COLLAPSE} className={`h-[18px] w-[18px] transition-transform ${collapsed ? "rotate-180" : ""}`} />
            {expanded && <span className="truncate">{t("nav.collapse")}</span>}
          </button>

          {/* Who is signed in, and as what */}
          {me && (
            <Link
              href="/profile"
              onClick={onMobileClose}
              className="mt-2 flex items-center gap-2.5 rounded-md border border-sidebar-border px-2 py-2 hover:bg-sidebar-hover-bg"
            >
              <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-secondary text-2xs font-semibold text-secondary-foreground">
                {(me.name || me.email || "?").trim().charAt(0).toUpperCase()}
              </span>
              {expanded && (
                <span className="min-w-0 leading-tight">
                  <span className="block truncate text-2sm font-medium text-sidebar-active">{me.name || me.email}</span>
                  <span className="block truncate text-2xs capitalize text-sidebar-foreground">{t(`role.${me.role}`)}</span>
                </span>
              )}
            </Link>
          )}
        </div>
      </aside>
    </>
  );
}
