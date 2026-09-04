"use client";

import { use, useEffect, useState } from "react";
import { lookupInvitation, acceptInvitation, type InvitationLookup } from "@/lib/api";
import { useI18n } from "@/lib/i18n";

export default function InviteAcceptPage({ params }: { params: Promise<{ token: string }> }) {
  const { t } = useI18n();
  const { token } = use(params);
  const [lookup, setLookup] = useState<InvitationLookup | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [name, setName] = useState("");
  const [accepting, setAccepting] = useState(false);
  const [accepted, setAccepted] = useState(false);

  useEffect(() => {
    lookupInvitation(token)
      .then((l) => {
        setLookup(l);
        setName(l.name || "");
      })
      .catch((e) => setError((e as Error).message))
      .finally(() => setLoading(false));
  }, [token]);

  const accept = async () => {
    setAccepting(true);
    setError(null);
    try {
      await acceptInvitation(token, name.trim());
      setAccepted(true);
    } catch (e) {
      setError((e as Error).message);
      setAccepting(false);
    }
  };

  return (
    <div className="fixed inset-0 z-[100] flex items-center justify-center bg-background p-4">
      <div className="w-full max-w-md rounded-2xl border border-border bg-card p-8 shadow-xl">
        <div className="mb-6 flex items-center gap-2.5">
          <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-primary text-sm font-bold text-primary-foreground">N</div>
          <span className="text-lg font-semibold text-foreground">Nexus</span>
        </div>

        {loading ? (
          <div className="space-y-3">
            <div className="h-6 w-2/3 animate-pulse rounded bg-secondary" />
            <div className="h-4 w-full animate-pulse rounded bg-secondary" />
          </div>
        ) : accepted ? (
          <div>
            <h1 className="text-lg font-semibold text-card-foreground">{t("inv.acceptedTitle")}</h1>
            <p className="mt-2 text-2sm text-muted-foreground">
              {t("inv.acceptedPre")}<span className="font-medium text-foreground">{lookup?.email}</span>{t("inv.acceptedPost")}
            </p>
            <a href="/" className="mt-6 inline-flex rounded-lg bg-primary px-4 py-2 text-2sm font-medium text-primary-foreground hover:bg-primary/90">
              {t("inv.goNexus")}
            </a>
          </div>
        ) : !lookup || !lookup.valid ? (
          <div>
            <h1 className="text-lg font-semibold text-card-foreground">{t("inv.unavailableTitle")}</h1>
            <p className="mt-2 text-2sm text-muted-foreground">
              {error || (lookup?.expired ? t("inv.expired") : t("inv.invalid"))}
            </p>
          </div>
        ) : (
          <div>
            <h1 className="text-lg font-semibold text-card-foreground">{t("inv.invitedTitle")}</h1>
            <p className="mt-2 text-2sm text-muted-foreground">
              {t("inv.joinPre")}<span className="font-medium text-foreground">{["admin","member","viewer"].includes(lookup.role) ? t("role." + lookup.role) : lookup.role}</span>{t("inv.joinMid")}<span className="font-medium text-foreground">{lookup.email}</span>{t("inv.joinPost")}
            </p>
            <div className="mt-5">
              <label className="mb-1 block text-2xs font-medium text-muted-foreground">{t("inv.yourName")}</label>
              <input className="form-input" value={name} onChange={(e) => setName(e.target.value)} placeholder={t("inv.namePlaceholder")} />
            </div>
            {error && <p className="mt-3 text-2xs text-destructive">{error}</p>}
            <button
              type="button"
              onClick={accept}
              disabled={accepting}
              className="mt-6 w-full rounded-lg bg-primary px-4 py-2.5 text-2sm font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-50"
            >
              {accepting ? t("inv.accepting") : t("inv.accept")}
            </button>
          </div>
        )}
      </div>
    </div>
  );
}
