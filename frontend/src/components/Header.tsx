"use client";

import { useState, useRef, useEffect, useCallback } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import ProjectSelector from "./ProjectSelector";
import { useI18n, LOCALES, type TFunc } from "@/lib/i18n";
import { locate } from "@/lib/navigation";
import {
  fetchMe,
  fetchNotifications,
  markNotificationsRead,
  type CurrentUser,
  type Notification,
} from "@/lib/api";

const KIND_DOT: Record<Notification["kind"], string> = {
  info: "bg-primary",
  success: "bg-success",
  warning: "bg-warning",
  error: "bg-destructive",
};

function timeAgo(iso: string, t: TFunc): string {
  const diff = Math.max(0, Date.now() - new Date(iso).getTime());
  const m = Math.floor(diff / 60_000);
  if (m < 1) return t("time.justNow");
  if (m < 60) return t("time.minutesAgo", { n: m });
  const h = Math.floor(m / 60);
  if (h < 24) return t("time.hoursAgo", { n: h });
  const d = Math.floor(h / 24);
  return t("time.daysAgo", { n: d });
}

interface HeaderProps {
  sidebarCollapsed: boolean;
  onMobileMenuToggle: () => void;
}

export default function Header({
  sidebarCollapsed,
  onMobileMenuToggle,
}: HeaderProps) {
  const router = useRouter();
  const pathname = usePathname();
  const here = locate(pathname);
  const { t, locale, setLocale } = useI18n();
  const [userMenuOpen, setUserMenuOpen] = useState(false);
  const [notifOpen, setNotifOpen] = useState(false);
  const searchRef = useRef<HTMLInputElement>(null);
  const menuRef = useRef<HTMLDivElement>(null);
  const notifRef = useRef<HTMLDivElement>(null);
  const [me, setMe] = useState<CurrentUser | null>(null);
  const [notifications, setNotifications] = useState<Notification[]>([]);
  const [unread, setUnread] = useState(0);

  const loadNotifications = useCallback(async () => {
    const data = await fetchNotifications();
    if (!data) return;
    setNotifications(data.items);
    setUnread(data.unread);
  }, []);

  useEffect(() => {
    fetchMe().then(setMe);
    loadNotifications();
    const id = setInterval(loadNotifications, 60_000);
    return () => clearInterval(id);
  }, [loadNotifications]);

  const openNotifications = async () => {
    const next = !notifOpen;
    setNotifOpen(next);
    if (next && unread > 0) {
      await markNotificationsRead();
      setUnread(0);
      setNotifications((prev) => prev.map((n) => ({ ...n, read: true })));
    }
  };

  const initials = (me?.name || "U")
    .split(/\s+/)
    .map((w) => w[0])
    .join("")
    .slice(0, 2)
    .toUpperCase();

  useEffect(() => {
    function handleClickOutside(event: MouseEvent) {
      if (menuRef.current && !menuRef.current.contains(event.target as Node)) {
        setUserMenuOpen(false);
      }
      if (notifRef.current && !notifRef.current.contains(event.target as Node)) {
        setNotifOpen(false);
      }
    }
    document.addEventListener("mousedown", handleClickOutside);
    return () => document.removeEventListener("mousedown", handleClickOutside);
  }, []);

  const handleSearch = (e: React.FormEvent) => {
    e.preventDefault();
    const value = searchRef.current?.value.trim();
    if (value) {
      router.push(`/query?q=${encodeURIComponent(value)}`);
      if (searchRef.current) searchRef.current.value = "";
    }
  };

  return (
    <header
      className={`header-transition fixed top-0 end-0 z-30 flex h-[var(--shell-header)] items-center border-b border-border bg-card ${
        sidebarCollapsed
          ? "start-0 lg:start-[var(--shell-sidebar-collapsed)]"
          : "start-0 lg:start-[var(--shell-sidebar)]"
      }`}
    >
      <div className="flex w-full items-center gap-4 px-4 lg:px-6">
        {/* Mobile menu button */}
        <button
          onClick={onMobileMenuToggle}
          className="rounded-lg p-2 text-muted-foreground hover:bg-secondary hover:text-foreground lg:hidden"
        >
          <svg className="h-5 w-5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.5}>
            <path strokeLinecap="round" strokeLinejoin="round" d="M3.75 6.75h16.5M3.75 12h16.5m-16.5 5.25h16.5" />
          </svg>
        </button>

        {/* Where you are: section / page */}
        <nav aria-label="Breadcrumb" className="hidden min-w-0 items-center gap-1.5 text-2sm md:flex">
          {here ? (
            <>
              <Link href={here.section.pages[0].href} className="truncate text-muted-foreground hover:text-foreground">
                {t(here.section.labelKey)}
              </Link>
              {here.section.pages.length > 1 && (
                <>
                  <span aria-hidden className="text-input">/</span>
                  <span className="truncate font-medium text-foreground">{t(here.page.labelKey)}</span>
                </>
              )}
            </>
          ) : (
            <span className="truncate font-medium text-foreground">{pathname.startsWith("/profile") ? t("header.profile") : "Nexus"}</span>
          )}
        </nav>

        {/* Search bar */}
        <form onSubmit={handleSearch} className="relative ms-auto w-full max-w-sm">
          <svg
            className="absolute start-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground"
            fill="none"
            viewBox="0 0 24 24"
            stroke="currentColor"
            strokeWidth={2}
          >
            <path strokeLinecap="round" strokeLinejoin="round" d="m21 21-5.197-5.197m0 0A7.5 7.5 0 1 0 5.196 5.196a7.5 7.5 0 0 0 10.607 10.607Z" />
          </svg>
          <input
            ref={searchRef}
            type="text"
            placeholder={t("header.searchPlaceholder")}
            className="h-8 w-full rounded-md border border-border bg-background ps-9 pe-3 text-2sm text-foreground placeholder-muted-foreground focus:border-primary focus:bg-card focus:outline-none focus:ring-2 focus:ring-primary/20"
          />
        </form>

        <div className="flex shrink-0 items-center gap-2">
          {/* Project selector */}
          <div className="hidden sm:block">
            <ProjectSelector />
          </div>

          {/* Notifications */}
          <div className="relative" ref={notifRef}>
            <button
              onClick={openNotifications}
              aria-label={t("header.notifications")}
              className="relative rounded-lg p-2 text-muted-foreground hover:bg-secondary hover:text-foreground"
            >
              <svg className="h-5 w-5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.5}>
                <path strokeLinecap="round" strokeLinejoin="round" d="M14.857 17.082a23.848 23.848 0 0 0 5.454-1.31A8.967 8.967 0 0 1 18 9.75V9A6 6 0 0 0 6 9v.75a8.967 8.967 0 0 1-2.312 6.022c1.733.64 3.56 1.085 5.455 1.31m5.714 0a24.255 24.255 0 0 1-5.714 0m5.714 0a3 3 0 1 1-5.714 0" />
              </svg>
              {unread > 0 && (
                <span className="absolute -end-0.5 -top-0.5 flex h-4 min-w-4 items-center justify-center rounded-full bg-destructive px-1 text-[10px] font-semibold leading-none text-white">
                  {unread > 9 ? "9+" : unread}
                </span>
              )}
            </button>
            {notifOpen && (
              <div className="absolute end-0 top-full mt-2 w-80 rounded-lg border border-border bg-popover shadow-lg">
                <div className="flex items-center justify-between border-b border-border px-4 py-3">
                  <h3 className="text-sm font-semibold text-popover-foreground">{t("header.notifications")}</h3>
                  <span className="text-2xs text-muted-foreground">{t("header.recent", { n: notifications.length })}</span>
                </div>
                <div className="max-h-96 divide-y divide-border overflow-y-auto">
                  {notifications.length === 0 && (
                    <p className="px-4 py-6 text-center text-2sm text-muted-foreground">{t("header.allCaughtUp")}</p>
                  )}
                  {notifications.map((n) => (
                    <button
                      key={n.id}
                      onClick={() => {
                        setNotifOpen(false);
                        if (n.href) router.push(n.href);
                      }}
                      className={`flex w-full items-start gap-2.5 px-4 py-3 text-left transition-colors hover:bg-accent ${n.read ? "" : "bg-primary/5"}`}
                    >
                      <span className={`mt-1.5 h-2 w-2 shrink-0 rounded-full ${KIND_DOT[n.kind]}`} />
                      <span className="min-w-0 flex-1">
                        <span className="block truncate text-2sm font-medium text-popover-foreground">{n.title}</span>
                        <span className="mt-0.5 block text-2xs text-muted-foreground">{n.description}</span>
                        <span className="mt-1 block text-2xs text-muted-foreground/60">{timeAgo(n.created_at, t)}</span>
                      </span>
                    </button>
                  ))}
                </div>
                <div className="border-t border-border p-2">
                  <button
                    onClick={() => { setNotifOpen(false); router.push("/settings"); }}
                    className="w-full rounded-md py-2 text-center text-2sm font-medium text-primary hover:bg-accent"
                  >
                    {t("header.notificationSettings")}
                  </button>
                </div>
              </div>
            )}
          </div>

          {/* User avatar & dropdown */}
          <div className="relative" ref={menuRef}>
            <button
              onClick={() => setUserMenuOpen(!userMenuOpen)}
              className="flex h-8 w-8 items-center justify-center rounded-full bg-primary text-2xs font-semibold text-primary-foreground hover:opacity-90"
            >
              {initials}
            </button>
            {userMenuOpen && (
              <div className="absolute end-0 top-full mt-2 w-56 rounded-lg border border-border bg-popover p-1.5 shadow-lg">
                <div className="border-b border-border px-3 py-2.5">
                  <p className="truncate text-sm font-medium text-popover-foreground">{me?.name || t("header.signedIn")}</p>
                  <p className="truncate text-2sm text-muted-foreground">{me?.email || ""}</p>
                </div>
                <div className="py-1">
                  <button onClick={() => { setUserMenuOpen(false); router.push("/profile"); }} className="flex w-full items-center gap-2.5 rounded-md px-3 py-2 text-2sm text-popover-foreground hover:bg-accent">
                    <svg className="h-4 w-4 text-muted-foreground" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.5}>
                      <path strokeLinecap="round" strokeLinejoin="round" d="M15.75 6a3.75 3.75 0 1 1-7.5 0 3.75 3.75 0 0 1 7.5 0ZM4.501 20.118a7.5 7.5 0 0 1 14.998 0A17.933 17.933 0 0 1 12 21.75c-2.676 0-5.216-.584-7.499-1.632Z" />
                    </svg>
                    {t("header.profile")}
                  </button>
                  <button onClick={() => { setUserMenuOpen(false); router.push("/profile?tab=api-keys"); }} className="flex w-full items-center gap-2.5 rounded-md px-3 py-2 text-2sm text-popover-foreground hover:bg-accent">
                    <svg className="h-4 w-4 text-muted-foreground" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.5}>
                      <path strokeLinecap="round" strokeLinejoin="round" d="M15.75 5.25a3 3 0 0 1 3 3m3 0a6 6 0 0 1-7.029 5.912c-.563-.097-1.159.026-1.563.43L10.5 17.25H8.25v2.25H6v2.25H2.25v-2.818c0-.597.237-1.17.659-1.591l6.499-6.499c.404-.404.527-1 .43-1.563A6 6 0 1 1 21.75 8.25Z" />
                    </svg>
                    {t("header.apiKeys")}
                  </button>
                </div>
                {/* Quick language switcher */}
                <div className="border-t border-border py-1">
                  <p className="flex items-center gap-2.5 px-3 pb-1 pt-1.5 text-2xs font-semibold uppercase tracking-wider text-muted-foreground">
                    <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.5}>
                      <path strokeLinecap="round" strokeLinejoin="round" d="m10.5 21 5.25-11.25L21 21m-9-3h7.5M3 5.621a48.474 48.474 0 0 1 6-.371m0 0c1.12 0 2.233.038 3.334.114M9 5.25V3m3.334 2.364C11.176 10.658 7.69 15.08 3 17.502m9.334-12.138c.896.061 1.785.147 2.666.257m-4.589 8.495a18.023 18.023 0 0 1-3.827-5.802" />
                    </svg>
                    {t("header.language")}
                  </p>
                  <div className="flex flex-wrap gap-1 px-2 pb-1.5">
                    {LOCALES.map((l) => (
                      <button
                        key={l.code}
                        onClick={() => setLocale(l.code)}
                        aria-label={l.english}
                        aria-pressed={locale === l.code}
                        className={`flex items-center gap-1.5 rounded-md px-2 py-1 text-2xs font-medium transition-colors ${
                          locale === l.code
                            ? "bg-primary/10 text-primary"
                            : "text-popover-foreground hover:bg-accent"
                        }`}
                      >
                        <span aria-hidden>{l.flag}</span>
                        {l.label}
                      </button>
                    ))}
                  </div>
                </div>
                <div className="border-t border-border pt-1">
                  <button
                    onClick={() => {
                      localStorage.removeItem("nexus-api-key");
                      window.location.href = "/setup";
                    }}
                    className="flex w-full items-center gap-2.5 rounded-md px-3 py-2 text-2sm text-destructive hover:bg-accent"
                  >
                    <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.5}>
                      <path strokeLinecap="round" strokeLinejoin="round" d="M15.75 9V5.25A2.25 2.25 0 0 0 13.5 3h-6a2.25 2.25 0 0 0-2.25 2.25v13.5A2.25 2.25 0 0 0 7.5 21h6a2.25 2.25 0 0 0 2.25-2.25V15m3 0 3-3m0 0-3-3m3 3H9" />
                    </svg>
                    {t("header.logout")}
                  </button>
                </div>
              </div>
            )}
          </div>
        </div>
      </div>
    </header>
  );
}
