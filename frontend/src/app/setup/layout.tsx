"use client";

import { Inter } from "next/font/google";

const inter = Inter({
  subsets: ["latin"],
  variable: "--font-inter",
});

export default function SetupLayout({ children }: { children: React.ReactNode }) {
  return children;
}
