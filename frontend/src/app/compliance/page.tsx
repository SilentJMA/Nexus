"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import {
  fetchComplianceReport,
  fetchComplianceReportMarkdown,
  fetchMe,
  type ComplianceCheck,
  type ComplianceReport,
} from "@/lib/api";
import { useI18n, type TFunc } from "@/lib/i18n";

function shown(value: unknown, t: TFunc): string {
  if (value === null || value === undefined || value === "") return "—";
  if (value === true) return t("cmp.on");
  if (value === false) return t("cmp.off");
  if (Array.isArray(value)) return value.length ? value.join(", ") : "—";
  return String(value);
}

/** Result with a mark and a word as well as a colour. */
function Status({ status }: { status: ComplianceCheck["status"] }) {
  const { t } = useI18n();
  const look =
    status === "PASS" ? { mark: "✓", tone: "border-success/40 bg-success/10 text-success", label: t("cmp.pass") }
    : status === "FAIL" ? { mark: "✕", tone: "border-destructive/40 bg-destructive/10 text-destructive", label: t("cmp.fail") }
    : { mark: "–", tone: "border-border bg-muted text-muted-foreground", label: t("cmp.na") };
  return (
    <span className={`inline-flex min-w-[5.5rem] items-center gap-1.5 rounded-md border px-2 py-0.5 text-2xs font-semibold ${look.tone}`}>
      <span aria-hidden>{look.mark}</span>
      {look.label}
    </span>
  );
}

export default function CompliancePage() {
  const { t, locale } = useI18n();
  const [isAdmin, setIsAdmin] = useState<boolean | null>(null);
  const [report, setReport] = useState<ComplianceReport | null>(null);
  const [error, setError] = useState("");
  const [downloading, setDownloading] = useState(false);

  useEffect(() => {
    fetchMe().then((me) => setIsAdmin(me?.role === "admin"));
  }, []);

  useEffect(() => {
    if (!isAdmin) return;
    fetchComplianceReport().then(setReport).catch((e) => setError(e instanceof Error ? e.message : String(e)));
  }, [isAdmin]);

  const download = async () => {
    setDownloading(true);
    setError("");
    try {
      const text = await fetchComplianceReportMarkdown();
      const url = URL.createObjectURL(new Blob([text], { type: "text/markdown" }));
      const a = document.createElement("a");
      a.href = url;
      a.download = "nexus-compliance-report.md";
      a.click();
      URL.revokeObjectURL(url);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setDownloading(false);
    }
  };

  if (isAdmin === false) {
    return (
      <div className="mx-auto max-w-2xl rounded-xl border border-border bg-card px-6 py-10 text-center">
        <p className="text-sm font-medium text-card-foreground">{t("cmp.adminOnly")}</p>
      </div>
    );
  }

  const checks = report?.checks ?? [];
  const failing = checks.filter((c) => c.status === "FAIL").length;
  const ordered = [...checks].sort((a, b) => Number(b.status === "FAIL") - Number(a.status === "FAIL"));

  return (
    <div className="mx-auto max-w-5xl space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-foreground">{t("nav.compliance")}</h1>
          <p className="mt-1 max-w-2xl text-2sm text-muted-foreground">{t("cmp.subtitle")}</p>
        </div>
        <button
          onClick={download}
          disabled={downloading || !report}
          className="rounded-lg bg-primary px-3 py-2 text-2sm font-medium text-primary-foreground hover:opacity-90 disabled:opacity-60"
        >
          {downloading ? t("cmp.downloading") : t("cmp.download")}
        </button>
      </div>

      {error && <p role="alert" className="rounded-lg border border-destructive/40 bg-destructive/10 px-3 py-2 text-2sm text-destructive">{error}</p>}

      {report && (
        <>
          <section
            aria-live="polite"
            className={`rounded-xl border px-5 py-4 ${report.strict_ready ? "border-success/40 bg-success/10" : "border-warning/50 bg-warning/10"}`}
          >
            <p className="text-sm font-semibold text-foreground">
              <span aria-hidden className="me-2">{report.strict_ready ? "✓" : "!"}</span>
              {report.strict_ready ? t("cmp.ready") : t("cmp.notReady", { count: failing })}
            </p>
            <p className="mt-1 text-2xs text-muted-foreground">
              {t("cmp.meta", {
                profile: report.profile,
                version: report.version,
                when: new Date(report.generated_at).toLocaleString(locale),
              })}
            </p>
          </section>

          <section className="overflow-hidden rounded-xl border border-border bg-card">
            <h2 className="border-b border-border px-5 py-3 text-sm font-semibold text-card-foreground">{t("cmp.checks")}</h2>
            <ul className="divide-y divide-border">
              {ordered.map((c) => (
                <li key={c.id} className="grid gap-2 px-5 py-3 sm:grid-cols-[6.5rem_1fr]">
                  <div><Status status={c.status} /></div>
                  <div className="min-w-0">
                    <p className="text-2sm text-foreground">{c.reason}</p>
                    <p className="mt-1 break-words text-2xs text-muted-foreground">
                      <code className="rounded bg-muted px-1 py-0.5">{c.key}</code>
                      <span className="mx-2">{t("cmp.current")}: <strong className="font-medium text-foreground">{shown(c.current, t)}</strong></span>
                      {c.status === "FAIL" && <span>{t("cmp.recommended")}: <strong className="font-medium text-foreground">{shown(c.recommended, t)}</strong></span>}
                      {c.from_profile && <span className="ms-2">({t("cmp.fromProfile")})</span>}
                    </p>
                    <p className="mt-1 text-2xs">
                      {c.link
                        ? <Link href={c.link} className="font-medium text-primary underline-offset-2 hover:underline">{t("cmp.openSetting")}</Link>
                        : <span className="text-muted-foreground">{t("cmp.inConfig")}</span>}
                    </p>
                  </div>
                </li>
              ))}
            </ul>
          </section>
        </>
      )}

      {!report && !error && isAdmin && <p className="text-2sm text-muted-foreground">{t("common.loading")}</p>}
    </div>
  );
}
