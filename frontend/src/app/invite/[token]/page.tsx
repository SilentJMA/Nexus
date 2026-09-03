"use client";

import { use, useEffect, useState } from "react";
import { lookupInvitation, acceptInvitation, type InvitationLookup } from "@/lib/api";

const ROLE_LABEL: Record<string, string> = { admin: "Admin", member: "Member", viewer: "Viewer" };

export default function InviteAcceptPage({ params }: { params: Promise<{ token: string }> }) {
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
            <h1 className="text-lg font-semibold text-card-foreground">You&apos;re in 🎉</h1>
            <p className="mt-2 text-2sm text-muted-foreground">
              Your account for <span className="font-medium text-foreground">{lookup?.email}</span> is ready. Sign in with SSO using
              that email, or ask an admin to issue you an API key.
            </p>
            <a href="/" className="mt-6 inline-flex rounded-lg bg-primary px-4 py-2 text-2sm font-medium text-primary-foreground hover:bg-primary/90">
              Go to Nexus
            </a>
          </div>
        ) : !lookup || !lookup.valid ? (
          <div>
            <h1 className="text-lg font-semibold text-card-foreground">Invitation unavailable</h1>
            <p className="mt-2 text-2sm text-muted-foreground">
              {error || (lookup?.expired ? "This invitation has expired. Ask an admin to send a new one." : "This invitation link is not valid or has already been used.")}
            </p>
          </div>
        ) : (
          <div>
            <h1 className="text-lg font-semibold text-card-foreground">You&apos;ve been invited</h1>
            <p className="mt-2 text-2sm text-muted-foreground">
              Join Nexus as a <span className="font-medium text-foreground">{ROLE_LABEL[lookup.role] || lookup.role}</span> with{" "}
              <span className="font-medium text-foreground">{lookup.email}</span>.
            </p>
            <div className="mt-5">
              <label className="mb-1 block text-2xs font-medium text-muted-foreground">Your name</label>
              <input className="form-input" value={name} onChange={(e) => setName(e.target.value)} placeholder="Ada Lovelace" />
            </div>
            {error && <p className="mt-3 text-2xs text-destructive">{error}</p>}
            <button
              type="button"
              onClick={accept}
              disabled={accepting}
              className="mt-6 w-full rounded-lg bg-primary px-4 py-2.5 text-2sm font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-50"
            >
              {accepting ? "Accepting…" : "Accept invitation"}
            </button>
          </div>
        )}
      </div>
    </div>
  );
}
