"use client";

import { useState } from "react";
import { revealIdentity } from "@/lib/api";
import { useI18n } from "@/lib/i18n";

/**
 * Who a row belongs to in an administrator view: the address, or a pseudonym
 * with a "Reveal" control. Revealing asks for a reason first; the reason is
 * recorded in the audit log.
 */
export default function UserLabel({ user, pseudonymized }: { user: string | null; pseudonymized?: boolean }) {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [revealed, setRevealed] = useState<string | null>(null);

  if (!user) return <>{t("ql.deletedUser")}</>;
  if (!pseudonymized) return <>{user}</>;

  const submit = async () => {
    setBusy(true);
    setError("");
    try {
      const who = await revealIdentity(user, reason.trim());
      setRevealed(who.email);
      setOpen(false);
      setReason("");
    } catch (e) {
      setError(e instanceof Error ? e.message : t("priv.revealFailed"));
    } finally {
      setBusy(false);
    }
  };

  return (
    <span onClick={(e) => e.stopPropagation()} className="inline-flex items-center gap-1.5">
      <span className="font-mono">{user}</span>
      {revealed ? (
        <span className="text-foreground">({revealed})</span>
      ) : (
        <button type="button" onClick={() => setOpen(true)} className="rounded border border-border px-1 text-2xs text-muted-foreground hover:border-primary/40 hover:text-foreground">
          {t("priv.reveal")}
        </button>
      )}
      {open && (
        <span className="fixed inset-0 z-[90] flex items-center justify-center bg-black/50 p-4" role="dialog" aria-modal="true" aria-labelledby="reveal-title">
          <span className="block w-full max-w-md rounded-xl border border-border bg-card p-5 text-start shadow-xl">
            <span id="reveal-title" className="block text-sm font-semibold text-card-foreground">{t("priv.revealTitle", { who: user })}</span>
            <span className="mt-2 block text-2sm text-muted-foreground">{t("priv.revealBody")}</span>
            <label className="mt-3 block text-2xs font-medium text-muted-foreground" htmlFor="reveal-reason">{t("priv.reason")}</label>
            <textarea
              id="reveal-reason"
              autoFocus
              rows={3}
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              className="form-input mt-1 w-full"
              placeholder={t("priv.reasonPlaceholder")}
            />
            {error && <span role="alert" className="mt-2 block text-2sm text-destructive">{error}</span>}
            <span className="mt-4 flex justify-end gap-2">
              <button type="button" onClick={() => { setOpen(false); setError(""); }} disabled={busy} className="rounded-lg border border-border px-3 py-1.5 text-2sm text-foreground hover:bg-secondary">
                {t("common.cancel")}
              </button>
              <button type="button" onClick={submit} disabled={busy || reason.trim().length < 10} className="rounded-lg bg-primary px-3 py-1.5 text-2sm font-medium text-primary-foreground hover:opacity-90 disabled:opacity-50">
                {busy ? t("common.saving") : t("priv.revealConfirm")}
              </button>
            </span>
          </span>
        </span>
      )}
    </span>
  );
}
