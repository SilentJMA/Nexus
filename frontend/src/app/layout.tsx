"use client";

import { useState, useEffect } from "react";
import { Inter } from "next/font/google";
import "./globals.css";
import Sidebar from "@/components/Sidebar";
import Header from "@/components/Header";
import { I18nProvider } from "@/lib/i18n";

const inter = Inter({
  subsets: ["latin"],
  variable: "--font-inter",
});

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);
  const [darkMode, setDarkMode] = useState(false);

  useEffect(() => {
    const savedCollapsed = localStorage.getItem("nexus-sidebar-collapsed");
    if (savedCollapsed === "true") setSidebarCollapsed(true);
    const savedDark = localStorage.getItem("nexus-dark-mode");
    if (savedDark === "true") {
      setDarkMode(true);
      document.documentElement.classList.add("dark");
    }
  }, []);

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

  return (
    <html lang="en" className={inter.variable} suppressHydrationWarning>
      <body className="min-h-screen bg-background font-sans text-foreground antialiased">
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
              sidebarCollapsed ? "lg:ps-[80px]" : "lg:ps-[280px]"
            }`}
          >
            <Header
              sidebarCollapsed={sidebarCollapsed}
              onMobileMenuToggle={toggleMobileMenu}
            />
            <main className="px-4 pt-[86px] pb-8 lg:px-6">{children}</main>
          </div>
        </I18nProvider>
      </body>
    </html>
  );
}
