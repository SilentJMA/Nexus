"use client";

import { Fragment, useCallback, useEffect, useState } from "react";
import {
  fetchEvaluations,
  fetchGuardrailEvents,
  fetchMe,
  fetchQualitySummary,
  type EvaluationRow,
  type GuardrailEventRow,
  type QualitySummary,
} from "@/lib/api";
import UserLabel from "@/components/UserLabel";
import { useI18n, type TFunc } from "@/lib/i18n";

type Tab = "answers" | "gaps" | "guardrails";
type AnswerFilter = "all" | "review" | "down";

// ---------------------------------------------------------------------------
// Formatting helpers
// ---------------------------------------------------------------------------

function pct(value: number | null | undefined): string {
  return value === null || value === undefined ? "—" : `${Math.round(value * 100)}%`;
}

/** Semantic colour for a 0-1 score: good / needs a look / bad. */
function scoreTone(value: number | null | undefined): string {
  if (value === null || value === undefined) return "text-muted-foreground";
  if (value >= 0.8) return "text-emerald-600 dark:text-emerald-400";
  if (value >= 0.5) return "text-amber-600 dark:text-amber-400";
  return "text-destructive";
}

function scoreBar(value: number | null | undefined): string {
  if (value === null || value === undefined) return "bg-muted";
  if (value >= 0.8) return "bg-emerald-500";
  if (value >= 0.5) return "bg-amber-500";
  return "bg-red-500";
}

function when(iso: string): string {
  return new Date(iso).toLocaleString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
}

function flagLabel(flag: string, t: TFunc): string {
  const key = `ql.flag.${flag}`;
  const label = t(key);
  return label === key ? flag.replace(/_/g, " ") : label;
}

const ACTION_BADGE: Record<string, string> = {
  block: "border-red-500/30 bg-red-500/10 text-red-700 dark:text-red-300",
  redact: "border-amber-500/30 bg-amber-500/10 text-amber-700 dark:text-amber-300",
  flag: "border-border bg-secondary text-muted-foreground",
};

// ---------------------------------------------------------------------------
// Page
// ---------------------------------------------------------------------------

export default function QualityPage() {
  const { t } = useI18n();
  const [isAdmin, setIsAdmin] = useState<boolean | null>(null);
  const [days, setDays] = useState(7);
  const [tab, setTab] = useState<Tab>("answers");
  const [filter, setFilter] = useState<AnswerFilter>("all");
  const [data, setData] = useState<QualitySummary | null>(null);
  const [rows, setRows] = useState<EvaluationRow[]>([]);
  const [events, setEvents] = useState<GuardrailEventRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [openId, setOpenId] = useState<string | null>(null);

  useEffect(() => {
    fetchMe().then((me) => setIsAdmin(me?.role === "admin"));
  }, []);

  const load = useCallback(async () => {
    setLoading(true);
    const [summary, evaluations, guardrailEvents] = await Promise.all([
      fetchQualitySummary(days),
      fetchEvaluations({
        days,
        review: filter === "review",
        feedback: filter === "down" ? -1 : undefined,
      }),
      fetchGuardrailEvents(days),
    ]);
    setData(summary);
    setRows(evaluations);
    setEvents(guardrailEvents);
    setLoading(false);
  }, [days, filter]);

  useEffect(() => {
    if (isAdmin) load();
  }, [isAdmin, load]);

  if (isAdmin === false) {
    return (
      <div className="mx-auto max-w-2xl rounded-xl border border-border bg-card px-6 py-10 text-center">
        <p className="text-sm font-medium text-card-foreground">{t("ql.adminOnly")}</p>
      </div>
    );
  }

  const s = data?.summary;
  const rated = (s?.thumbs_up ?? 0) + (s?.thumbs_down ?? 0);
  const helpful = rated > 0 ? (s?.thumbs_up ?? 0) / rated : null;
  const blocked = (data?.guardrails ?? []).filter((g) => g.action === "block").reduce((n, g) => n + g.count, 0);
  const maxDaily = Math.max(...(data?.daily ?? []).map((d) => d.total), 1);

  return (
    <div className="mx-auto max-w-7xl space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-foreground">{t("nav.quality")}</h1>
          <p className="mt-1 text-2sm text-muted-foreground">{t("ql.subtitle")}</p>
        </div>
        <select value={days} onChange={(e) => setDays(Number(e.target.value))} className="form-input !w-44">
          <option value={1}>{t("ql.last24h")}</option>
          <option value={7}>{t("an.last7")}</option>
          <option value={30}>{t("an.last30")}</option>
          <option value={90}>{t("an.last90")}</option>
        </select>
      </div>

      {/* Headline numbers */}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
        <Stat label={t("ql.overall")} value={loading ? "…" : pct(s?.avg.overall)} tone={scoreTone(s?.avg.overall)}
              note={t("ql.answersScored", { n: s?.total ?? 0 })} />
        <Stat label={t("ql.groundedness")} value={loading ? "…" : pct(s?.avg.groundedness)} tone={scoreTone(s?.avg.groundedness)}
              note={t("ql.judged", { n: s?.judged ?? 0 })} />
        <Stat label={t("ql.answerRate")} value={loading ? "…" : pct(s?.answer_rate)} tone={scoreTone(s?.answer_rate)}
              note={t("ql.unansweredCount", { n: (s?.total ?? 0) - (s?.answered ?? 0) })} />
        <Stat label={t("ql.helpful")} value={loading ? "…" : pct(helpful)} tone={scoreTone(helpful)}
              note={t("ql.ratings", { up: s?.thumbs_up ?? 0, down: s?.thumbs_down ?? 0 })} />
        <Stat label={t("ql.needsReview")} value={loading ? "…" : String(s?.needs_review ?? 0)}
              tone={(s?.needs_review ?? 0) > 0 ? "text-amber-600 dark:text-amber-400" : "text-foreground"}
              note={t("ql.blockedCount", { n: blocked })} />
      </div>

      <div className="grid gap-6 lg:grid-cols-3">
        {/* Daily trend: bar height = volume, bar colour = that day's score */}
        <section className="rounded-xl border border-border bg-card lg:col-span-2">
          <div className="border-b border-border px-5 py-4">
            <h2 className="text-sm font-semibold text-card-foreground">{t("ql.trend")}</h2>
            <p className="mt-0.5 text-2xs text-muted-foreground">{t("ql.trendSub")}</p>
          </div>
          <div className="p-5">
            {!data || data.daily.length === 0 ? (
              <div className="flex h-40 items-center justify-center text-2sm text-muted-foreground">
                {loading ? t("common.loading") : t("ql.noData")}
              </div>
            ) : (
              <div className="flex h-40 items-end gap-1">
                {data.daily.map((d) => (
                  <div key={d.date} className="group relative flex h-full flex-1 flex-col items-center justify-end">
                    <div className="pointer-events-none absolute -top-7 z-10 hidden whitespace-nowrap rounded bg-foreground px-1.5 py-0.5 text-2xs text-background group-hover:block">
                      {d.date} · {d.total} · {pct(d.overall)}
                    </div>
                    <div
                      className={`w-full rounded-t ${scoreBar(d.overall)} opacity-80 transition-opacity group-hover:opacity-100`}
                      style={{ height: `${(d.total / maxDaily) * 100}%`, minHeight: "2px" }}
                    />
                  </div>
                ))}
              </div>
            )}
          </div>
        </section>

        {/* Score breakdown + what is switched on */}
        <section className="rounded-xl border border-border bg-card">
          <div className="border-b border-border px-5 py-4">
            <h2 className="text-sm font-semibold text-card-foreground">{t("ql.breakdown")}</h2>
          </div>
          <div className="space-y-3 p-5">
            {([
              ["ql.groundedness", s?.avg.groundedness],
              ["ql.relevance", s?.avg.relevance],
              ["ql.citationCoverage", s?.avg.citation_coverage],
              ["ql.citationValidity", s?.avg.citation_validity],
            ] as const).map(([key, value]) => (
              <div key={key}>
                <div className="flex items-baseline justify-between text-2sm">
                  <span className="text-muted-foreground">{t(key)}</span>
                  <span className={`font-medium tabular-nums ${scoreTone(value)}`}>{pct(value)}</span>
                </div>
                <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-muted">
                  <div className={`h-full rounded-full ${scoreBar(value)}`} style={{ width: `${(value ?? 0) * 100}%` }} />
                </div>
              </div>
            ))}
            {data && (
              <p className="border-t border-border pt-3 text-2xs leading-relaxed text-muted-foreground">
                {data.config.llm_judge && data.config.evals_enabled
                  ? t("ql.cfg.judgeOn", { pct: Math.round(data.config.judge_sample_rate * 100) })
                  : t("ql.cfg.judgeOff")}{" "}
                {data.config.guardrails_enabled
                  ? t("ql.cfg.guardrailsOn", { input: data.config.prompt_injection, evidence: data.config.evidence_injection })
                  : t("ql.cfg.guardrailsOff")}{" "}
                {t("ql.cfg.where")}
              </p>
            )}
          </div>
        </section>
      </div>

      {/* Detail tabs */}
      <section className="rounded-xl border border-border bg-card">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border px-5 py-3">
          <div className="flex gap-1" role="tablist">
            {([
              ["answers", t("ql.tab.answers"), rows.length],
              ["gaps", t("ql.tab.gaps"), data?.unanswered.length ?? 0],
              ["guardrails", t("ql.tab.guardrails"), events.length],
            ] as const).map(([key, label, count]) => (
              <button
                key={key}
                role="tab"
                aria-selected={tab === key}
                onClick={() => setTab(key)}
                className={`rounded-lg px-3 py-1.5 text-2sm font-medium transition-colors ${
                  tab === key ? "bg-primary/10 text-primary" : "text-muted-foreground hover:bg-secondary hover:text-foreground"
                }`}
              >
                {label}
                <span className="ml-1.5 text-2xs tabular-nums opacity-70">{count}</span>
              </button>
            ))}
          </div>
          {tab === "answers" && (
            <select value={filter} onChange={(e) => setFilter(e.target.value as AnswerFilter)} className="form-input !w-48 text-2sm">
              <option value="all">{t("ql.filter.all")}</option>
              <option value="review">{t("ql.filter.review")}</option>
              <option value="down">{t("ql.filter.down")}</option>
            </select>
          )}
        </div>

        {tab === "answers" && (
          <div className="overflow-x-auto">
            {rows.length === 0 ? (
              <Empty text={loading ? t("common.loading") : t("ql.noAnswers")} />
            ) : (
              <table className="w-full text-2sm">
                <thead>
                  <tr className="border-b border-border text-left text-2xs uppercase tracking-wider text-muted-foreground">
                    <th className="px-5 py-2.5 font-medium">{t("ql.col.question")}</th>
                    <th className="px-3 py-2.5 text-right font-medium">{t("ql.overall")}</th>
                    <th className="px-3 py-2.5 text-right font-medium">{t("ql.groundedness")}</th>
                    <th className="px-3 py-2.5 text-right font-medium">{t("ql.col.cited")}</th>
                    <th className="px-3 py-2.5 font-medium">{t("ql.col.flags")}</th>
                    <th className="px-5 py-2.5 text-right font-medium">{t("ql.col.when")}</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((r) => (
                    <Fragment key={r.id}>
                      <tr
                        onClick={() => setOpenId(openId === r.id ? null : r.id)}
                        className="cursor-pointer border-b border-border/60 hover:bg-secondary/50"
                      >
                        <td className="max-w-md px-5 py-2.5">
                          <p className="truncate text-card-foreground">{r.query ?? t("ql.textNotStored")}</p>
                          <div className="truncate text-2xs text-muted-foreground"><UserLabel user={r.user ?? r.user_email} pseudonymized={r.pseudonymized} /></div>
                        </td>
                        <td className={`px-3 py-2.5 text-right font-medium tabular-nums ${scoreTone(r.overall)}`}>{pct(r.overall)}</td>
                        <td className={`px-3 py-2.5 text-right tabular-nums ${scoreTone(r.groundedness)}`}>
                          {r.judge_status === "pending" ? "…" : pct(r.groundedness)}
                        </td>
                        <td className={`px-3 py-2.5 text-right tabular-nums ${scoreTone(r.citation_coverage)}`}>{pct(r.citation_coverage)}</td>
                        <td className="px-3 py-2.5">
                          <div className="flex flex-wrap gap-1">
                            {r.feedback === 1 && <Badge tone="good">{t("ql.thumbUp")}</Badge>}
                            {r.flags.map((f) => (
                              <Badge key={f} tone={f === "no_answer" || f === "no_evidence" ? "muted" : "warn"}>{flagLabel(f, t)}</Badge>
                            ))}
                          </div>
                        </td>
                        <td className="whitespace-nowrap px-5 py-2.5 text-right text-2xs text-muted-foreground">{when(r.created_at)}</td>
                      </tr>
                      {openId === r.id && (
                        <tr className="border-b border-border/60 bg-muted/20">
                          <td colSpan={6} className="px-5 py-4">
                            <EvaluationDetail row={r} t={t} />
                          </td>
                        </tr>
                      )}
                    </Fragment>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        )}

        {tab === "gaps" && (
          <div>
            <p className="px-5 pt-4 text-2xs text-muted-foreground">{t("ql.gapsSub")}</p>
            {!data || data.unanswered.length === 0 ? (
              <Empty text={loading ? t("common.loading") : t("ql.noGaps")} />
            ) : (
              <ul className="divide-y divide-border/60 px-5 py-2">
                {data.unanswered.map((u) => (
                  <li key={u.query} className="flex items-center justify-between gap-4 py-2.5 text-2sm">
                    <span className="min-w-0 truncate text-card-foreground">{u.query}</span>
                    <span className="shrink-0 text-2xs tabular-nums text-muted-foreground">
                      {t("ql.asked", { n: u.count })} · {when(u.last_asked)}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}

        {tab === "guardrails" && (
          <div className="overflow-x-auto">
            {events.length === 0 ? (
              <Empty text={loading ? t("common.loading") : t("ql.noEvents")} />
            ) : (
              <table className="w-full text-2sm">
                <thead>
                  <tr className="border-b border-border text-left text-2xs uppercase tracking-wider text-muted-foreground">
                    <th className="px-5 py-2.5 font-medium">{t("ql.col.rule")}</th>
                    <th className="px-3 py-2.5 font-medium">{t("ql.col.action")}</th>
                    <th className="px-3 py-2.5 font-medium">{t("ql.col.preview")}</th>
                    <th className="px-3 py-2.5 font-medium">{t("ql.col.user")}</th>
                    <th className="px-5 py-2.5 text-right font-medium">{t("ql.col.when")}</th>
                  </tr>
                </thead>
                <tbody>
                  {events.map((e) => (
                    <tr key={e.id} className="border-b border-border/60">
                      <td className="px-5 py-2.5">
                        <p className="text-card-foreground">{flagLabel(e.rule, t)}</p>
                        <p className="text-2xs text-muted-foreground">{t(`ql.stage.${e.stage}`)}{e.detail ? ` · ${e.detail}` : ""}</p>
                      </td>
                      <td className="px-3 py-2.5">
                        <span className={`inline-block rounded-md border px-1.5 py-0.5 text-2xs font-medium ${ACTION_BADGE[e.action] ?? ACTION_BADGE.flag}`}>
                          {t(`ql.action.${e.action}`)}
                        </span>
                      </td>
                      <td className="max-w-sm px-3 py-2.5"><p className="truncate font-mono text-2xs text-muted-foreground">{e.query_preview ?? t("ql.textNotStored")}</p></td>
                      <td className="px-3 py-2.5 text-2xs text-muted-foreground"><UserLabel user={e.user ?? e.user_email} pseudonymized={e.pseudonymized} /></td>
                      <td className="whitespace-nowrap px-5 py-2.5 text-right text-2xs text-muted-foreground">{when(e.created_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        )}
      </section>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Pieces
// ---------------------------------------------------------------------------

function Stat({ label, value, note, tone }: { label: string; value: string; note: string; tone: string }) {
  return (
    <div className="rounded-xl border border-border bg-card px-5 py-4">
      <p className="text-2xs font-medium uppercase tracking-wider text-muted-foreground">{label}</p>
      <p className={`mt-1 text-2xl font-semibold tabular-nums ${tone}`}>{value}</p>
      <p className="mt-0.5 text-2xs text-muted-foreground">{note}</p>
    </div>
  );
}

function Badge({ tone, children }: { tone: "good" | "warn" | "muted"; children: React.ReactNode }) {
  const cls = {
    good: "border-emerald-500/30 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300",
    warn: "border-amber-500/30 bg-amber-500/10 text-amber-700 dark:text-amber-300",
    muted: "border-border bg-secondary text-muted-foreground",
  }[tone];
  return <span className={`inline-block whitespace-nowrap rounded-md border px-1.5 py-0.5 text-2xs font-medium ${cls}`}>{children}</span>;
}

function Empty({ text }: { text: string }) {
  return <div className="flex h-32 items-center justify-center text-2sm text-muted-foreground">{text}</div>;
}

function EvaluationDetail({ row, t }: { row: EvaluationRow; t: TFunc }) {
  return (
    <div className="grid gap-4 lg:grid-cols-3">
      <div className="space-y-3 lg:col-span-2">
        <div>
          <p className="text-2xs font-medium uppercase tracking-wider text-muted-foreground">{t("ql.col.question")}</p>
          <p className="mt-1 whitespace-pre-wrap text-2sm text-card-foreground">{row.query ?? t("ql.textNotStored")}</p>
        </div>
        <div>
          <p className="text-2xs font-medium uppercase tracking-wider text-muted-foreground">{t("ql.answer")}</p>
          <p className="mt-1 max-h-64 overflow-y-auto whitespace-pre-wrap text-2sm leading-relaxed text-card-foreground">
            {row.answer ?? t("ql.textNotStored")}
          </p>
        </div>
        {row.feedback_comment && (
          <div>
            <p className="text-2xs font-medium uppercase tracking-wider text-muted-foreground">{t("ql.userComment")}</p>
            <p className="mt-1 text-2sm text-card-foreground">{row.feedback_comment}</p>
          </div>
        )}
      </div>
      <div className="space-y-3 text-2sm">
        <dl className="grid grid-cols-2 gap-x-4 gap-y-1.5">
          {([
            ["ql.groundedness", pct(row.groundedness), scoreTone(row.groundedness)],
            ["ql.relevance", pct(row.relevance), scoreTone(row.relevance)],
            ["ql.citationCoverage", pct(row.citation_coverage), scoreTone(row.citation_coverage)],
            ["ql.citationValidity", pct(row.citation_validity), scoreTone(row.citation_validity)],
            ["ql.evidenceUsed", `${row.evidence_used} / ${row.evidence_count}`, "text-card-foreground"],
            ["ql.latency", row.latency_ms === null ? "—" : `${(row.latency_ms / 1000).toFixed(1)}s`, "text-card-foreground"],
          ] as const).map(([key, value, tone]) => (
            <Fragment key={key}>
              <dt className="text-muted-foreground">{t(key)}</dt>
              <dd className={`text-right font-medium tabular-nums ${tone}`}>{value}</dd>
            </Fragment>
          ))}
        </dl>
        <div className="border-t border-border pt-3">
          <p className="text-2xs font-medium uppercase tracking-wider text-muted-foreground">
            {t("ql.judge")} · {t(`ql.judge.${row.judge_status}`)}
            {row.judge_model ? ` · ${row.judge_model}` : ""}
          </p>
          {row.judge_rationale && <p className="mt-1 text-2sm text-card-foreground">{row.judge_rationale}</p>}
          {row.unsupported_claims.length > 0 && (
            <ul className="mt-2 space-y-1">
              {row.unsupported_claims.map((claim, i) => (
                <li key={i} className="border-l-2 border-amber-500/60 pl-2 text-2xs text-muted-foreground">{claim}</li>
              ))}
            </ul>
          )}
        </div>
      </div>
    </div>
  );
}
