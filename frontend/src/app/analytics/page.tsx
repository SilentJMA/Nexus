"use client";

import { useState, useEffect } from "react";
import { fetchAnalytics, type AnalyticsData } from "@/lib/api";
import { sourceTypeMeta } from "@/lib/sourceType";
import { useI18n } from "@/lib/i18n";

export default function AnalyticsPage() {
  const { t } = useI18n();
  const [data, setData] = useState<AnalyticsData | null>(null);
  const [days, setDays] = useState(30);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    setLoading(true);
    fetchAnalytics(days)
      .then(setData)
      .finally(() => setLoading(false));
  }, [days]);

  const maxVolume = data ? Math.max(...data.query_volume.map((d) => d.count), 1) : 1;

  return (
    <div className="mx-auto max-w-7xl space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-foreground">{t("nav.analytics")}</h1>
          <p className="mt-1 text-2sm text-muted-foreground">{t("an.subtitle")}</p>
        </div>
        <select
          value={days}
          onChange={(e) => setDays(Number(e.target.value))}
          className="form-input w-auto"
        >
          <option value={7}>{t("an.last7")}</option>
          <option value={30}>{t("an.last30")}</option>
          <option value={90}>{t("an.last90")}</option>
        </select>
      </div>

      {/* Stats row */}
      <div className={`grid gap-4 ${loading || data?.top_queries ? "sm:grid-cols-3" : "sm:grid-cols-2"}`}>
        <StatBox
          label={t("an.totalQueries")}
          value={loading ? "…" : (data?.total_queries ?? 0).toLocaleString()}
        />
        {(loading || data?.top_queries) && (
          <StatBox
            label={t("an.uniquePatterns")}
            value={loading ? "…" : (data?.top_queries?.length ?? 0).toLocaleString()}
          />
        )}
        <StatBox
          label={t("an.dataSources")}
          value={loading ? "…" : (data?.source_usage?.length ?? 0).toLocaleString()}
        />
      </div>

      <div className={`grid gap-6 ${loading || data?.top_queries ? "lg:grid-cols-2" : ""}`}>
        {/* Query volume chart */}
        <div className="rounded-xl border border-border bg-card">
          <div className="border-b border-border px-5 py-4">
            <h2 className="text-sm font-semibold text-card-foreground">{t("an.queryVolume")}</h2>
          </div>
          <div className="p-5">
            {loading ? (
              <div className="flex h-48 items-center justify-center text-2sm text-muted-foreground">{t("common.loading")}</div>
            ) : !data || data.query_volume.length === 0 ? (
              <div className="flex h-48 items-center justify-center text-2sm text-muted-foreground">{t("an.noQueryData")}</div>
            ) : (
              <div className="flex h-48 items-end gap-1">
                {data.query_volume.map((d) => (
                  <div key={d.date} className="group relative flex h-full flex-1 flex-col items-center justify-end">
                    <div className="absolute -top-6 hidden rounded bg-foreground px-1.5 py-0.5 text-2xs text-background group-hover:block">
                      {d.count}
                    </div>
                    <div
                      className="w-full rounded-t bg-primary/70 transition-colors hover:bg-primary"
                      style={{ height: `${(d.count / maxVolume) * 100}%`, minHeight: "2px" }}
                    />
                  </div>
                ))}
              </div>
            )}
            {data && data.query_volume.length > 0 && (
              <div className="mt-2 flex justify-between text-2xs text-muted-foreground">
                <span>{data.query_volume[0]?.date}</span>
                <span>{data.query_volume[data.query_volume.length - 1]?.date}</span>
              </div>
            )}
          </div>
        </div>

        {/* Top queries */}
        {(loading || data?.top_queries) && (
        <div className="rounded-xl border border-border bg-card">
          <div className="border-b border-border px-5 py-4">
            <h2 className="text-sm font-semibold text-card-foreground">{t("an.topQueries")}</h2>
          </div>
          <div className="divide-y divide-border">
            {loading ? (
              <div className="px-5 py-8 text-center text-2sm text-muted-foreground">{t("common.loading")}</div>
            ) : !data?.top_queries || data.top_queries.length === 0 ? (
              <div className="px-5 py-8 text-center text-2sm text-muted-foreground">{t("an.noQueries")}</div>
            ) : (
              data.top_queries.map((q, i) => (
                <div key={i} className="flex items-center justify-between px-5 py-3">
                  <p className="min-w-0 flex-1 truncate text-2sm text-card-foreground">{q.query}</p>
                  <span className="ms-3 shrink-0 rounded-md bg-muted px-2 py-0.5 text-2xs font-medium text-muted-foreground">
                    {q.count}
                  </span>
                </div>
              ))
            )}
          </div>
        </div>
        )}
      </div>

      {/* Source usage */}
      <div className="rounded-xl border border-border bg-card">
        <div className="border-b border-border px-5 py-4">
          <h2 className="text-sm font-semibold text-card-foreground">{t("an.sourceUsage")}</h2>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-start">
            <thead>
              <tr className="border-b border-border">
                <th className="px-5 py-3 text-start text-2sm font-semibold text-muted-foreground">{t("an.col.source")}</th>
                <th className="px-5 py-3 text-start text-2sm font-semibold text-muted-foreground">{t("an.col.type")}</th>
                <th className="px-5 py-3 text-end text-2sm font-semibold text-muted-foreground">{t("an.col.documents")}</th>
                <th className="px-5 py-3 text-start text-2sm font-semibold text-muted-foreground">{t("an.col.distribution")}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {loading ? (
                <tr>
                  <td colSpan={4} className="px-5 py-8 text-center text-2sm text-muted-foreground">{t("common.loading")}</td>
                </tr>
              ) : !data || data.source_usage.length === 0 ? (
                <tr>
                  <td colSpan={4} className="px-5 py-8 text-center text-2sm text-muted-foreground">{t("an.noSourcesIndexed")}</td>
                </tr>
              ) : (
                data.source_usage.map((s, i) => {
                  const totalDocs = data.source_usage.reduce((sum, x) => sum + x.document_count, 0);
                  const pct = totalDocs > 0 ? (s.document_count / totalDocs) * 100 : 0;
                  return (
                    <tr key={i} className="transition-colors hover:bg-muted/50">
                      <td className="px-5 py-3 text-2sm font-medium text-card-foreground">{s.source_name}</td>
                      <td className="px-5 py-3">
                        {(() => {
                          const m = sourceTypeMeta(s.source_type);
                          return (
                            <span className={`inline-flex items-center gap-1.5 rounded-md px-2 py-0.5 text-2xs font-medium ${m.tint}`}>
                              {m.icon("h-3.5 w-3.5")}
                              {m.label}
                            </span>
                          );
                        })()}
                      </td>
                      <td className="px-5 py-3 text-end text-2sm text-muted-foreground">
                        {s.document_count.toLocaleString()}
                      </td>
                      <td className="px-5 py-3">
                        <div className="flex items-center gap-2">
                          <div className="h-2 flex-1 overflow-hidden rounded-full bg-muted">
                            <div className="h-full rounded-full bg-primary" style={{ width: `${pct}%` }} />
                          </div>
                          <span className="w-10 text-end text-2xs text-muted-foreground">{pct.toFixed(0)}%</span>
                        </div>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}

function StatBox({ label, value }: { label: string; value: string | number }) {
  return (
    <div className="rounded-xl border border-border bg-card p-5">
      <p className="text-2sm text-muted-foreground">{label}</p>
      <p className="mt-1 text-2xl font-semibold text-card-foreground">{value}</p>
    </div>
  );
}
