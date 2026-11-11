"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useI18n } from "@/lib/i18n";
import { locate, visiblePages } from "@/lib/navigation";
import { useCurrentUser } from "@/lib/useCurrentUser";

/**
 * Tabs for the sibling pages of the current section (Sources | Projects,
 * Usage | Quality, Settings | Users). Renders nothing for single-page sections.
 */
export default function SectionTabs() {
  const pathname = usePathname();
  const { t } = useI18n();
  const { isAdmin } = useCurrentUser();
  const here = locate(pathname);
  if (!here) return null;
  const pages = visiblePages(here.section, isAdmin);
  if (pages.length < 2) return null;

  return (
    <nav aria-label={t(here.section.labelKey)} className="-mt-1 mb-5 border-b border-border">
      <ul className="-mb-px flex gap-6">
        {pages.map((page) => {
          const active = page.href === here.page.href;
          return (
            <li key={page.href}>
              <Link
                href={page.href}
                aria-current={active ? "page" : undefined}
                className={`inline-block border-b-2 px-0.5 pb-2.5 pt-1 text-2sm font-medium transition-colors ${
                  active
                    ? "border-primary text-primary"
                    : "border-transparent text-muted-foreground hover:border-input hover:text-foreground"
                }`}
              >
                {t(page.labelKey)}
              </Link>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}
