"use client";

import { useState, useEffect } from "react";
import { usePathname, useRouter } from "next/navigation";
import { inter } from "@/lib/font";
import "./globals.css";
import Sidebar from "@/components/Sidebar";
import Header from "@/components/Header";
import SectionTabs from "@/components/SectionTabs";
import UpdateBanner from "@/components/UpdateBanner";
import PolicyGate from "@/components/PolicyGate";
import ProviderSetupBanner from "@/components/ProviderSetupBanner";
import { I18nProvider } from "@/lib/i18n";

const PUBLIC_PATHS = ["/setup", "/invite"];

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  const pathname = usePathname();
  const router = useRouter();
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);
  const [darkMode, setDarkMode] = useState(false);
  const [authChecked, setAuthChecked] = useState(false);

  const isPublicPath = PUBLIC_PATHS.some((p) => pathname.startsWith(p));

  useEffect(() => {
    const savedCollapsed = localStorage.getItem("nexus-sidebar-collapsed");
    if (savedCollapsed === "true") setSidebarCollapsed(true);
    const savedDark = localStorage.getItem("nexus-dark-mode");
    if (savedDark === "true") {
      setDarkMode(true);
      document.documentElement.classList.add("dark");
    }

    if (!isPublicPath) {
      // Signed in by API key (stored here) or by session cookie (single
      // sign-on: nothing is stored in the browser). The server decides.
      const key = localStorage.getItem("nexus-api-key");
      const apiBase = process.env.NEXT_PUBLIC_API_URL || "";
      fetch(`${apiBase}/api/me`, {
        credentials: "include",
        headers: key ? { "DK-API-Key": key } : {},
      })
        .then((res) => {
          if (res.status === 401 || res.status === 403) {
            localStorage.removeItem("nexus-api-key");
            router.replace("/setup");
          } else {
            setAuthChecked(true);
          }
        })
        .catch(() => {
          setAuthChecked(true);
        });
      return;
    }
    setAuthChecked(true);
  }, [isPublicPath, router]);

  const toggleSidebar = () => {
    setSidebarCollapsed((prev) => {
      localStorage.setItem("nexus-sidebar-collapsed", String(!prev));
      return !prev;
    });
  };

  const toggleMobileMenu = () => setMobileOpen((prev) => !prev);

  const toggleDarkMode = () => {
    setDarkMode((prev) => {
      const next = !prev;
      localStorage.setItem("nexus-dark-mode", String(next));
      if (next) {
        document.documentElement.classList.add("dark");
      } else {
        document.documentElement.classList.remove("dark");
      }
      return next;
    });
  };

  if (isPublicPath) {
    return (
      <html lang="en" className={inter.variable} suppressHydrationWarning>
        <body
          className="min-h-screen bg-background font-sans text-foreground antialiased"
          suppressHydrationWarning
        >
          <I18nProvider>{children}</I18nProvider>
        </body>
      </html>
    );
  }

  if (!authChecked) {
    return (
      <html lang="en" className={inter.variable} suppressHydrationWarning>
        <body
          className="min-h-screen bg-background font-sans text-foreground antialiased"
          suppressHydrationWarning
        />
      </html>
    );
  }

  return (
    <html lang="en" className={inter.variable} suppressHydrationWarning>
      <body
        className="min-h-screen bg-background font-sans text-foreground antialiased"
        suppressHydrationWarning
      >
        <I18nProvider>
          <Sidebar
            collapsed={sidebarCollapsed}
            onToggle={toggleSidebar}
            mobileOpen={mobileOpen}
            onMobileClose={() => setMobileOpen(false)}
            darkMode={darkMode}
            onToggleDarkMode={toggleDarkMode}
          />
          <div
            className={`wrapper-transition min-h-screen ${
              sidebarCollapsed ? "lg:ps-[var(--shell-sidebar-collapsed)]" : "lg:ps-[var(--shell-sidebar)]"
            }`}
          >
            <Header
              sidebarCollapsed={sidebarCollapsed}
              onMobileMenuToggle={toggleMobileMenu}
            />
            <div className="pt-[var(--shell-header)]">
              <UpdateBanner />
              <ProviderSetupBanner />
            </div>
            <main className="px-4 pb-10 pt-5 lg:px-8">
              <SectionTabs />
              {children}
            </main>
          </div>
          <PolicyGate />
        </I18nProvider>
      </body>
    </html>
  );
}
