"use client";

import { useState, useEffect } from "react";
import "./globals.css";
import Sidebar from "@/components/Sidebar";
import Header from "@/components/Header";

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [darkMode, setDarkMode] = useState(false);

  useEffect(() => {
    const savedCollapsed = localStorage.getItem("diekg-sidebar-collapsed");
    if (savedCollapsed === "true") setSidebarCollapsed(true);
    const savedDark = localStorage.getItem("diekg-dark-mode");
    if (savedDark === "true") {
      setDarkMode(true);
      document.documentElement.classList.add("dark");
    }
  }, []);

  const toggleSidebar = () => {
    setSidebarCollapsed((prev) => {
      localStorage.setItem("diekg-sidebar-collapsed", String(!prev));
      return !prev;
    });
  };

  const toggleDarkMode = () => {
    setDarkMode((prev) => {
      const next = !prev;
      localStorage.setItem("diekg-dark-mode", String(next));
      if (next) {
        document.documentElement.classList.add("dark");
      } else {
        document.documentElement.classList.remove("dark");
      }
      return next;
    });
  };

  return (
    <html lang="en" suppressHydrationWarning>
      <body className="min-h-screen bg-background text-foreground antialiased">
        <Sidebar
          collapsed={sidebarCollapsed}
          onToggle={toggleSidebar}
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
            onMobileMenuToggle={toggleSidebar}
          />
          <main className="px-4 pt-[86px] pb-8 lg:px-6">{children}</main>
        </div>
      </body>
    </html>
  );
}
