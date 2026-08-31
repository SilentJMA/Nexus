import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Cerebras Knowledge",
  description: "Enterprise knowledge base powered by AI",
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en" suppressHydrationWarning>
      <body className="min-h-screen bg-gray-50 text-gray-900 antialiased dark:bg-gray-950 dark:text-gray-100">
        <header className="sticky top-0 z-10 border-b border-gray-200 bg-white/80 backdrop-blur dark:border-gray-800 dark:bg-gray-950/80">
          <div className="mx-auto flex h-14 max-w-7xl items-center justify-between px-4">
            <a href="/" className="text-lg font-semibold tracking-tight">
              Cerebras Knowledge
            </a>
          </div>
        </header>
        <main>{children}</main>
      </body>
    </html>
  );
}
