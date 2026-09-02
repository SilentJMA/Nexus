"use client";

import { useState, useRef, useEffect } from "react";
import { useRouter } from "next/navigation";
import ProjectSelector from "./ProjectSelector";

interface HeaderProps {
  sidebarCollapsed: boolean;
  onMobileMenuToggle: () => void;
}

export default function Header({
  sidebarCollapsed,
  onMobileMenuToggle,
}: HeaderProps) {
  const router = useRouter();
  const [userMenuOpen, setUserMenuOpen] = useState(false);
  const [notifOpen, setNotifOpen] = useState(false);
  const searchRef = useRef<HTMLInputElement>(null);
  const menuRef = useRef<HTMLDivElement>(null);
  const notifRef = useRef<HTMLDivElement>(null);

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
      className={`header-transition fixed top-0 end-0 z-30 flex h-[70px] items-center border-b border-border bg-background/80 backdrop-blur-sm ${
        sidebarCollapsed
          ? "start-0 lg:start-[80px]"
          : "start-0 lg:start-[280px]"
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

        {/* Search bar */}
        <form onSubmit={handleSearch} className="relative max-w-md flex-1">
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
            placeholder="Search anything..."
            className="h-10 w-full rounded-lg border border-border bg-card ps-10 pe-4 text-sm text-foreground placeholder-muted-foreground focus:border-primary focus:outline-none focus:ring-1 focus:ring-primary"
          />
        </form>

        <div className="flex items-center gap-3">
          {/* Project selector */}
          <div className="hidden sm:block">
            <ProjectSelector />
          </div>

          {/* Notifications */}
          <div className="relative" ref={notifRef}>
            <button
              onClick={() => setNotifOpen(!notifOpen)}
              className="relative rounded-lg p-2 text-muted-foreground hover:bg-secondary hover:text-foreground"
            >
              <svg className="h-5 w-5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.5}>
                <path strokeLinecap="round" strokeLinejoin="round" d="M14.857 17.082a23.848 23.848 0 0 0 5.454-1.31A8.967 8.967 0 0 1 18 9.75V9A6 6 0 0 0 6 9v.75a8.967 8.967 0 0 1-2.312 6.022c1.733.64 3.56 1.085 5.455 1.31m5.714 0a24.255 24.255 0 0 1-5.714 0m5.714 0a3 3 0 1 1-5.714 0" />
              </svg>
              <span className="absolute end-1.5 top-1.5 flex h-2 w-2">
                <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-primary opacity-75" />
                <span className="relative inline-flex h-2 w-2 rounded-full bg-primary" />
              </span>
            </button>
            {notifOpen && (
              <div className="absolute end-0 top-full mt-2 w-80 rounded-lg border border-border bg-popover shadow-lg">
                <div className="flex items-center justify-between border-b border-border px-4 py-3">
                  <h3 className="text-sm font-semibold text-popover-foreground">Notifications</h3>
                  <span className="rounded-full bg-primary/10 px-2 py-0.5 text-2xs font-medium text-primary">3 new</span>
                </div>
                <div className="divide-y divide-border">
                  {[
                    { title: "Sync completed", desc: "nexus-platform finished syncing 3,240 documents", time: "5 min ago" },
                    { title: "New team member", desc: "sarah@nexuskb.io joined Backend API project", time: "1 hour ago" },
                    { title: "Source warning", desc: "infrastructure-repo sync encountered rate limiting", time: "3 hours ago" },
                  ].map((n, i) => (
                    <div key={i} className="px-4 py-3 transition-colors hover:bg-accent">
                      <p className="text-2sm font-medium text-popover-foreground">{n.title}</p>
                      <p className="mt-0.5 text-2xs text-muted-foreground">{n.desc}</p>
                      <p className="mt-1 text-2xs text-muted-foreground/60">{n.time}</p>
                    </div>
                  ))}
                </div>
                <div className="border-t border-border p-2">
                  <button
                    onClick={() => setNotifOpen(false)}
                    className="w-full rounded-md py-2 text-center text-2sm font-medium text-primary hover:bg-accent"
                  >
                    View all notifications
                  </button>
                </div>
              </div>
            )}
          </div>

          {/* User avatar & dropdown */}
          <div className="relative" ref={menuRef}>
            <button
              onClick={() => setUserMenuOpen(!userMenuOpen)}
              className="flex h-9 w-9 items-center justify-center rounded-full bg-primary text-sm font-semibold text-primary-foreground hover:opacity-90"
            >
              U
            </button>
            {userMenuOpen && (
              <div className="absolute end-0 top-full mt-2 w-56 rounded-lg border border-border bg-popover p-1.5 shadow-lg">
                <div className="border-b border-border px-3 py-2.5">
                  <p className="text-sm font-medium text-popover-foreground">Admin User</p>
                  <p className="text-2sm text-muted-foreground">admin@nexuskb.io</p>
                </div>
                <div className="py-1">
                  <button onClick={() => { setUserMenuOpen(false); router.push("/profile"); }} className="flex w-full items-center gap-2.5 rounded-md px-3 py-2 text-2sm text-popover-foreground hover:bg-accent">
                    <svg className="h-4 w-4 text-muted-foreground" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.5}>
                      <path strokeLinecap="round" strokeLinejoin="round" d="M15.75 6a3.75 3.75 0 1 1-7.5 0 3.75 3.75 0 0 1 7.5 0ZM4.501 20.118a7.5 7.5 0 0 1 14.998 0A17.933 17.933 0 0 1 12 21.75c-2.676 0-5.216-.584-7.499-1.632Z" />
                    </svg>
                    Profile
                  </button>
                  <button onClick={() => { setUserMenuOpen(false); router.push("/profile?tab=api-keys"); }} className="flex w-full items-center gap-2.5 rounded-md px-3 py-2 text-2sm text-popover-foreground hover:bg-accent">
                    <svg className="h-4 w-4 text-muted-foreground" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.5}>
                      <path strokeLinecap="round" strokeLinejoin="round" d="M15.75 5.25a3 3 0 0 1 3 3m3 0a6 6 0 0 1-7.029 5.912c-.563-.097-1.159.026-1.563.43L10.5 17.25H8.25v2.25H6v2.25H2.25v-2.818c0-.597.237-1.17.659-1.591l6.499-6.499c.404-.404.527-1 .43-1.563A6 6 0 1 1 21.75 8.25Z" />
                    </svg>
                    API Keys
                  </button>
                </div>
                <div className="border-t border-border pt-1">
                  <button className="flex w-full items-center gap-2.5 rounded-md px-3 py-2 text-2sm text-destructive hover:bg-accent">
                    <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.5}>
                      <path strokeLinecap="round" strokeLinejoin="round" d="M15.75 9V5.25A2.25 2.25 0 0 0 13.5 3h-6a2.25 2.25 0 0 0-2.25 2.25v13.5A2.25 2.25 0 0 0 7.5 21h6a2.25 2.25 0 0 0 2.25-2.25V15m3 0 3-3m0 0-3-3m3 3H9" />
                    </svg>
                    Log out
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
