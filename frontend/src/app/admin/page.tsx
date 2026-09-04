"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import {
  fetchUsers,
  createUser,
  updateUser,
  deleteUser,
  fetchMe,
  fetchInvitations,
  createInvitations,
  resendInvitation,
  revokeInvitation,
  type ManagedUser,
  type Invitation,
  type InviteInput,
} from "@/lib/api";
import { useI18n, type TFunc } from "@/lib/i18n";

const ROLES: { id: string; labelKey: string; descKey: string }[] = [
  { id: "admin", labelKey: "role.admin", descKey: "adm.role.adminDesc" },
  { id: "member", labelKey: "role.member", descKey: "adm.role.memberDesc" },
  { id: "viewer", labelKey: "role.viewer", descKey: "adm.role.viewerDesc" },
];

const ROLE_BADGE: Record<string, string> = {
  admin: "bg-primary/10 text-primary border-primary/20",
  member: "bg-emerald-500/10 text-emerald-600 border-emerald-500/20 dark:text-emerald-400",
  viewer: "bg-secondary text-muted-foreground border-border",
};

function timeAgo(iso: string | null, t: TFunc): string {
  if (!iso) return t("adm.never");
  const diff = Date.now() - new Date(iso).getTime();
  const mins = Math.floor(diff / 60000);
  if (mins < 1) return t("adm.justNow");
  if (mins < 60) return t("time.minutesAgo", { n: mins });
  const hours = Math.floor(mins / 60);
  if (hours < 24) return t("time.hoursAgo", { n: hours });
  const days = Math.floor(hours / 24);
  return t("time.daysAgo", { n: days });
}

function inviteUrl(token: string): string {
  if (typeof window === "undefined") return "";
  return `${window.location.origin}/invite/${token}`;
}

export default function AdminUsersPage() {
  const { t } = useI18n();
  const [users, setUsers] = useState<ManagedUser[]>([]);
  const [invites, setInvites] = useState<Invitation[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [isAdmin, setIsAdmin] = useState<boolean | null>(null);
  const [meId, setMeId] = useState<string | null>(null);
  const [search, setSearch] = useState("");
  const [showCreate, setShowCreate] = useState(false);
  const [showInvite, setShowInvite] = useState(false);
  const [editing, setEditing] = useState<ManagedUser | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [rowError, setRowError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [u, inv] = await Promise.all([fetchUsers(), fetchInvitations("pending")]);
      setUsers(u);
      setInvites(inv);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchMe().then((u) => {
      setIsAdmin(u ? u.role === "admin" : false);
      setMeId(u?.id ?? null);
      if (u && u.role === "admin") load();
      else setLoading(false);
    });
  }, [load]);

  const adminCount = useMemo(() => users.filter((u) => u.role === "admin").length, [users]);
  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return users;
    return users.filter((u) => u.name.toLowerCase().includes(q) || u.email.toLowerCase().includes(q));
  }, [users, search]);

  const changeRole = async (u: ManagedUser, role: string) => {
    if (role === u.role) return;
    setBusyId(u.id);
    setRowError(null);
    try {
      const updated = await updateUser(u.id, { role });
      setUsers((prev) => prev.map((x) => (x.id === u.id ? updated : x)));
    } catch (err) {
      setRowError((err as Error).message);
    } finally {
      setBusyId(null);
    }
  };

  const removeUser = async (u: ManagedUser) => {
    if (!confirm(t("adm.confirmDelete", { name: u.name, email: u.email }))) return;
    setBusyId(u.id);
    setRowError(null);
    try {
      await deleteUser(u.id);
      setUsers((prev) => prev.filter((x) => x.id !== u.id));
    } catch (err) {
      setRowError((err as Error).message);
    } finally {
      setBusyId(null);
    }
  };

  const doResend = async (inv: Invitation) => {
    setBusyId(inv.id);
    setRowError(null);
    try {
      const updated = await resendInvitation(inv.id);
      setInvites((prev) => prev.map((x) => (x.id === inv.id ? updated : x)));
      await copyLink(updated.token);
    } catch (err) {
      setRowError((err as Error).message);
    } finally {
      setBusyId(null);
    }
  };

  const doRevoke = async (inv: Invitation) => {
    if (!confirm(t("adm.confirmRevoke", { email: inv.email }))) return;
    setBusyId(inv.id);
    setRowError(null);
    try {
      await revokeInvitation(inv.id);
      setInvites((prev) => prev.filter((x) => x.id !== inv.id));
    } catch (err) {
      setRowError((err as Error).message);
    } finally {
      setBusyId(null);
    }
  };

  const [copiedId, setCopiedId] = useState<string | null>(null);
  const copyLink = async (token: string) => {
    try {
      await navigator.clipboard.writeText(inviteUrl(token));
      setCopiedId(token);
      setTimeout(() => setCopiedId((c) => (c === token ? null : c)), 1800);
    } catch {
      /* clipboard unavailable */
    }
  };

  if (isAdmin === false) {
    return (
      <div className="mx-auto max-w-6xl">
        <div className="rounded-xl border border-border bg-card p-8 text-center">
          <h1 className="text-lg font-semibold text-card-foreground">{t("nav.users")}</h1>
          <p className="mt-2 text-sm text-muted-foreground">
            {t("adm.accessBody")}
          </p>
        </div>
      </div>
    );
  }

  return (
    <div className="mx-auto max-w-6xl">
      <div className="mb-6 flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-foreground">{t("adm.title")}</h1>
          <p className="text-2sm text-muted-foreground">{t("adm.subtitle")}</p>
        </div>
        <div className="flex items-center gap-2.5">
          <button
            type="button"
            onClick={() => setShowInvite(true)}
            className="rounded-lg border border-border px-4 py-2 text-2sm font-medium text-foreground hover:bg-secondary"
          >
            {t("adm.invitePeople")}
          </button>
          <button
            type="button"
            onClick={() => setShowCreate(true)}
            className="rounded-lg bg-primary px-4 py-2 text-2sm font-medium text-primary-foreground hover:bg-primary/90"
          >
            {t("adm.addUser")}
          </button>
        </div>
      </div>

      <div className="mb-4 flex items-center gap-3">
        <input
          className="form-input max-w-xs"
          placeholder={t("adm.searchPlaceholder")}
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
        {!loading && <span className="text-2xs text-muted-foreground">{t("adm.userCount", { shown: filtered.length, total: users.length })}</span>}
      </div>

      {rowError && <div className="mb-4 rounded-lg border border-destructive/30 bg-destructive/10 px-4 py-2 text-2sm text-destructive">{rowError}</div>}
      {error && <div className="mb-4 rounded-lg border border-destructive/30 bg-destructive/10 px-4 py-2 text-2sm text-destructive">{error}</div>}

      <div className="overflow-hidden rounded-xl border border-border bg-card">
        <div className="overflow-x-auto">
          <table className="w-full min-w-[720px] text-left text-2sm">
            <thead>
              <tr className="border-b border-border text-2xs uppercase tracking-wide text-muted-foreground">
                <th className="px-4 py-3 font-medium">{t("adm.col.member")}</th>
                <th className="px-4 py-3 font-medium">{t("common.role")}</th>
                <th className="px-4 py-3 font-medium">{t("adm.col.apiKeys")}</th>
                <th className="px-4 py-3 font-medium">{t("adm.col.recentActivity")}</th>
                <th className="px-4 py-3 font-medium text-right">{t("common.actions")}</th>
              </tr>
            </thead>
            <tbody>
              {loading ? (
                [0, 1, 2].map((i) => (
                  <tr key={i} className="border-b border-border last:border-0">
                    <td colSpan={5} className="px-4 py-4"><div className="h-6 animate-pulse rounded bg-secondary" /></td>
                  </tr>
                ))
              ) : filtered.length === 0 ? (
                <tr><td colSpan={5} className="px-4 py-10 text-center text-muted-foreground">{t("adm.noUsers")}</td></tr>
              ) : (
                filtered.map((u) => {
                  const isSelf = u.id === meId;
                  const isLastAdmin = u.role === "admin" && adminCount <= 1;
                  return (
                    <tr key={u.id} className="border-b border-border last:border-0 hover:bg-secondary/40">
                      <td className="px-4 py-3">
                        <div className="flex items-center gap-3">
                          <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-primary/10 text-2xs font-semibold uppercase text-primary">
                            {u.name.slice(0, 2)}
                          </div>
                          <div className="min-w-0">
                            <p className="truncate font-medium text-card-foreground">{u.name}{isSelf && <span className="ml-1.5 text-2xs font-normal text-muted-foreground">{t("adm.you")}</span>}</p>
                            <p className="truncate text-2xs text-muted-foreground">{u.email}</p>
                          </div>
                        </div>
                      </td>
                      <td className="px-4 py-3">
                        <select
                          className={`rounded-md border px-2 py-1 text-2xs font-medium ${ROLE_BADGE[u.role] || ROLE_BADGE.viewer} disabled:opacity-60`}
                          value={u.role}
                          disabled={busyId === u.id || isLastAdmin}
                          title={isLastAdmin ? t("adm.lastAdminRole") : undefined}
                          onChange={(e) => changeRole(u, e.target.value)}
                        >
                          {ROLES.map((r) => <option key={r.id} value={r.id}>{t(r.labelKey)}</option>)}
                        </select>
                      </td>
                      <td className="px-4 py-3 text-muted-foreground">{u.api_key_count}</td>
                      <td className="px-4 py-3 text-muted-foreground">{timeAgo(u.last_active_at, t)}</td>
                      <td className="px-4 py-3">
                        <div className="flex items-center justify-end gap-1.5">
                          <button
                            type="button"
                            onClick={() => setEditing(u)}
                            disabled={busyId === u.id}
                            className="rounded-md border border-border px-2.5 py-1 text-2xs font-medium text-foreground hover:bg-secondary disabled:opacity-40"
                          >
                            {t("common.edit")}
                          </button>
                          <button
                            type="button"
                            onClick={() => removeUser(u)}
                            disabled={busyId === u.id || isSelf || isLastAdmin}
                            title={isSelf ? t("adm.cantDeleteSelf") : isLastAdmin ? t("adm.cantDeleteLastAdmin") : t("adm.deleteUser")}
                            className="rounded-md border border-border px-2.5 py-1 text-2xs font-medium text-destructive hover:border-destructive/40 hover:bg-destructive/10 disabled:cursor-not-allowed disabled:opacity-40"
                          >
                            {t("common.delete")}
                          </button>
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

      {/* Pending invitations */}
      {!loading && invites.length > 0 && (
        <div className="mt-8">
          <div className="mb-3 flex items-center gap-2">
            <h2 className="text-base font-semibold text-foreground">{t("adm.pendingTitle")}</h2>
            <span className="rounded-full bg-secondary px-2 py-0.5 text-2xs font-medium text-muted-foreground">{invites.length}</span>
          </div>
          <div className="overflow-hidden rounded-xl border border-border bg-card">
            <div className="overflow-x-auto">
              <table className="w-full min-w-[720px] text-left text-2sm">
                <thead>
                  <tr className="border-b border-border text-2xs uppercase tracking-wide text-muted-foreground">
                    <th className="px-4 py-3 font-medium">{t("adm.col.invitee")}</th>
                    <th className="px-4 py-3 font-medium">Role</th>
                    <th className="px-4 py-3 font-medium">{t("adm.col.invitedBy")}</th>
                    <th className="px-4 py-3 font-medium">{t("adm.col.expires")}</th>
                    <th className="px-4 py-3 font-medium text-right">Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {invites.map((inv) => (
                    <tr key={inv.id} className="border-b border-border last:border-0 hover:bg-secondary/40">
                      <td className="px-4 py-3">
                        <p className="font-medium text-card-foreground">{inv.name || inv.email.split("@")[0]}</p>
                        <p className="text-2xs text-muted-foreground">{inv.email}</p>
                      </td>
                      <td className="px-4 py-3">
                        <span className={`rounded-md border px-2 py-1 text-2xs font-medium ${ROLE_BADGE[inv.role] || ROLE_BADGE.viewer}`}>
                          {ROLES.find((r) => r.id === inv.role) ? t(ROLES.find((r) => r.id === inv.role)!.labelKey) : inv.role}
                        </span>
                      </td>
                      <td className="px-4 py-3 text-muted-foreground">{inv.invited_by_name || t("adm.none")}</td>
                      <td className="px-4 py-3 text-muted-foreground">{inv.expires_at ? new Date(inv.expires_at).toLocaleDateString() : t("adm.noExpiry")}</td>
                      <td className="px-4 py-3">
                        <div className="flex items-center justify-end gap-1.5">
                          <button
                            type="button"
                            onClick={() => copyLink(inv.token)}
                            className="rounded-md border border-border px-2.5 py-1 text-2xs font-medium text-foreground hover:bg-secondary"
                          >
                            {copiedId === inv.token ? t("adm.copiedBang") : t("common.copyLink")}
                          </button>
                          <button
                            type="button"
                            onClick={() => doResend(inv)}
                            disabled={busyId === inv.id}
                            className="rounded-md border border-border px-2.5 py-1 text-2xs font-medium text-foreground hover:bg-secondary disabled:opacity-40"
                          >
                            {t("adm.resend")}
                          </button>
                          <button
                            type="button"
                            onClick={() => doRevoke(inv)}
                            disabled={busyId === inv.id}
                            className="rounded-md border border-border px-2.5 py-1 text-2xs font-medium text-destructive hover:border-destructive/40 hover:bg-destructive/10 disabled:opacity-40"
                          >
                            {t("adm.revoke")}
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}

      {showCreate && (
        <CreateUserModal
          onClose={() => setShowCreate(false)}
          onCreated={(u) => {
            setUsers((prev) => [...prev, u]);
            setShowCreate(false);
          }}
        />
      )}

      {editing && (
        <EditUserModal
          user={editing}
          isLastAdmin={editing.role === "admin" && adminCount <= 1}
          onClose={() => setEditing(null)}
          onSaved={(u) => {
            setUsers((prev) => prev.map((x) => (x.id === u.id ? u : x)));
            setEditing(null);
          }}
        />
      )}

      {showInvite && (
        <InviteModal
          onClose={() => setShowInvite(false)}
          onInvited={(created) => {
            if (created.length) setInvites((prev) => [...created, ...prev]);
          }}
        />
      )}
    </div>
  );
}

function Modal({ title, subtitle, onClose, children }: { title: string; subtitle?: string; onClose: () => void; children: React.ReactNode }) {
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4" onClick={onClose}>
      <div className="w-full max-w-md rounded-xl border border-border bg-card p-6 shadow-xl" onClick={(e) => e.stopPropagation()}>
        <h2 className="text-base font-semibold text-card-foreground">{title}</h2>
        {subtitle && <p className="mt-1 text-2xs text-muted-foreground">{subtitle}</p>}
        {children}
      </div>
    </div>
  );
}

function CreateUserModal({ onClose, onCreated }: { onClose: () => void; onCreated: (u: ManagedUser) => void }) {
  const { t } = useI18n();
  const [email, setEmail] = useState("");
  const [name, setName] = useState("");
  const [role, setRole] = useState("member");
  const [saving, setSaving] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const submit = async () => {
    if (!email.trim() || !name.trim()) {
      setErr(t("adm.nameEmailRequired"));
      return;
    }
    setSaving(true);
    setErr(null);
    try {
      onCreated(await createUser({ email: email.trim(), name: name.trim(), role }));
    } catch (e) {
      setErr((e as Error).message);
      setSaving(false);
    }
  };

  return (
    <Modal title={t("adm.createTitle")} subtitle={t("adm.createSub")} onClose={onClose}>
      <div className="mt-4 space-y-3">
        <div>
          <label className="mb-1 block text-2xs font-medium text-muted-foreground">{t("adm.fullName")}</label>
          <input className="form-input" value={name} onChange={(e) => setName(e.target.value)} placeholder={t("adm.createNamePlaceholder")} autoFocus />
        </div>
        <div>
          <label className="mb-1 block text-2xs font-medium text-muted-foreground">{t("common.email")}</label>
          <input className="form-input" type="email" value={email} onChange={(e) => setEmail(e.target.value)} placeholder={t("adm.emailPlaceholder")} />
        </div>
        <div>
          <label className="mb-1 block text-2xs font-medium text-muted-foreground">{t("common.role")}</label>
          <select className="form-input" value={role} onChange={(e) => setRole(e.target.value)}>
            {ROLES.map((r) => <option key={r.id} value={r.id}>{t(r.labelKey)}: {t(r.descKey)}</option>)}
          </select>
        </div>
      </div>
      {err && <p className="mt-3 text-2xs text-destructive">{err}</p>}
      <div className="mt-5 flex justify-end gap-2">
        <button type="button" onClick={onClose} className="rounded-lg border border-border px-4 py-2 text-2sm font-medium text-foreground hover:bg-secondary">{t("common.cancel")}</button>
        <button type="button" onClick={submit} disabled={saving} className="rounded-lg bg-primary px-4 py-2 text-2sm font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-50">
          {saving ? t("adm.creating") : t("adm.createUser")}
        </button>
      </div>
    </Modal>
  );
}

function EditUserModal({ user, isLastAdmin, onClose, onSaved }: { user: ManagedUser; isLastAdmin: boolean; onClose: () => void; onSaved: (u: ManagedUser) => void }) {
  const { t } = useI18n();
  const [name, setName] = useState(user.name);
  const [role, setRole] = useState(user.role);
  const [saving, setSaving] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const submit = async () => {
    if (!name.trim()) {
      setErr(t("adm.nameRequired"));
      return;
    }
    setSaving(true);
    setErr(null);
    try {
      const body: { name?: string; role?: string } = {};
      if (name.trim() !== user.name) body.name = name.trim();
      if (role !== user.role) body.role = role;
      if (Object.keys(body).length === 0) {
        onClose();
        return;
      }
      onSaved(await updateUser(user.id, body));
    } catch (e) {
      setErr((e as Error).message);
      setSaving(false);
    }
  };

  return (
    <Modal title={t("adm.editTitle")} subtitle={user.email} onClose={onClose}>
      <div className="mt-4 space-y-3">
        <div>
          <label className="mb-1 block text-2xs font-medium text-muted-foreground">{t("adm.fullName")}</label>
          <input className="form-input" value={name} onChange={(e) => setName(e.target.value)} autoFocus />
        </div>
        <div>
          <label className="mb-1 block text-2xs font-medium text-muted-foreground">{t("common.role")}</label>
          <select className="form-input" value={role} onChange={(e) => setRole(e.target.value as ManagedUser["role"])} disabled={isLastAdmin}>
            {ROLES.map((r) => <option key={r.id} value={r.id}>{t(r.labelKey)}: {t(r.descKey)}</option>)}
          </select>
          {isLastAdmin && <p className="mt-1 text-2xs text-muted-foreground">{t("adm.lastAdminNote")}</p>}
        </div>
      </div>
      {err && <p className="mt-3 text-2xs text-destructive">{err}</p>}
      <div className="mt-5 flex justify-end gap-2">
        <button type="button" onClick={onClose} className="rounded-lg border border-border px-4 py-2 text-2sm font-medium text-foreground hover:bg-secondary">{t("common.cancel")}</button>
        <button type="button" onClick={submit} disabled={saving} className="rounded-lg bg-primary px-4 py-2 text-2sm font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-50">
          {saving ? t("common.saving") : t("common.saveChanges")}
        </button>
      </div>
    </Modal>
  );
}

type InviteRow = { email: string; role: string };

function InviteModal({ onClose, onInvited }: { onClose: () => void; onInvited: (created: Invitation[]) => void }) {
  const { t } = useI18n();
  const [rows, setRows] = useState<InviteRow[]>([{ email: "", role: "member" }]);
  const [saving, setSaving] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [errors, setErrors] = useState<{ email: string; detail: string }[]>([]);
  const [done, setDone] = useState<Invitation[] | null>(null);
  const [copied, setCopied] = useState<string | null>(null);

  const setRow = (i: number, patch: Partial<InviteRow>) =>
    setRows((prev) => prev.map((r, idx) => (idx === i ? { ...r, ...patch } : r)));
  const addRow = () => setRows((prev) => (prev.length >= 25 ? prev : [...prev, { email: "", role: "member" }]));
  const removeRow = (i: number) => setRows((prev) => prev.filter((_, idx) => idx !== i));

  const submit = async () => {
    const invites: InviteInput[] = rows
      .map((r) => ({ email: r.email.trim(), role: r.role }))
      .filter((r) => r.email.length > 0);
    if (invites.length === 0) {
      setErr(t("adm.addAtLeastOne"));
      return;
    }
    setSaving(true);
    setErr(null);
    setErrors([]);
    try {
      const res = await createInvitations(invites);
      setErrors(res.errors);
      onInvited(res.created);
      if (res.created.length > 0) setDone(res.created);
      else if (res.errors.length > 0) setSaving(false);
      else onClose();
    } catch (e) {
      setErr((e as Error).message);
      setSaving(false);
    }
  };

  const copyLink = async (token: string) => {
    try {
      await navigator.clipboard.writeText(inviteUrl(token));
      setCopied(token);
      setTimeout(() => setCopied((c) => (c === token ? null : c)), 1800);
    } catch {
      /* clipboard unavailable */
    }
  };

  if (done) {
    return (
      <Modal title={t("adm.invitedTitle")} subtitle={t("adm.invitedSub")} onClose={onClose}>
        <div className="mt-4 space-y-2">
          {done.map((inv) => (
            <div key={inv.id} className="rounded-lg border border-border p-3">
              <div className="flex items-center justify-between gap-2">
                <div className="min-w-0">
                  <p className="truncate text-2sm font-medium text-card-foreground">{inv.email}</p>
                  <p className="text-2xs text-muted-foreground">{ROLES.find((r) => r.id === inv.role) ? t(ROLES.find((r) => r.id === inv.role)!.labelKey) : inv.role}</p>
                </div>
                <button type="button" onClick={() => copyLink(inv.token)} className="shrink-0 rounded-md border border-border px-2.5 py-1 text-2xs font-medium text-foreground hover:bg-secondary">
                  {copied === inv.token ? t("adm.copiedBang") : t("common.copyLink")}
                </button>
              </div>
            </div>
          ))}
          {errors.length > 0 && (
            <div className="rounded-lg border border-amber-500/30 bg-amber-500/10 p-3 text-2xs text-amber-700 dark:text-amber-400">
              {errors.map((e) => <p key={e.email}>{e.email}: {e.detail}</p>)}
            </div>
          )}
        </div>
        <div className="mt-5 flex justify-end">
          <button type="button" onClick={onClose} className="rounded-lg bg-primary px-4 py-2 text-2sm font-medium text-primary-foreground hover:bg-primary/90">{t("common.done")}</button>
        </div>
      </Modal>
    );
  }

  return (
    <Modal title={t("adm.inviteTitle")} subtitle={t("adm.inviteSub")} onClose={onClose}>
      <div className="mt-4 space-y-2.5">
        {rows.map((r, i) => (
          <div key={i} className="flex items-center gap-2">
            <input
              className="form-input flex-1"
              type="email"
              placeholder={t("adm.invitePlaceholder")}
              value={r.email}
              onChange={(e) => setRow(i, { email: e.target.value })}
              autoFocus={i === 0}
            />
            <select className="form-input w-28" value={r.role} onChange={(e) => setRow(i, { role: e.target.value })}>
              {ROLES.map((role) => <option key={role.id} value={role.id}>{t(role.labelKey)}</option>)}
            </select>
            <button
              type="button"
              onClick={() => removeRow(i)}
              disabled={rows.length === 1}
              className="rounded-md border border-border px-2 py-2 text-2xs text-muted-foreground hover:bg-secondary disabled:opacity-30"
              title={t("adm.remove")}
            >
              ✕
            </button>
          </div>
        ))}
      </div>
      <button type="button" onClick={addRow} disabled={rows.length >= 25} className="mt-3 text-2xs font-medium text-primary hover:underline disabled:opacity-40">
        {t("adm.addMore")}
      </button>
      {errors.length > 0 && (
        <div className="mt-3 rounded-lg border border-amber-500/30 bg-amber-500/10 p-3 text-2xs text-amber-700 dark:text-amber-400">
          {errors.map((e) => <p key={e.email}>{e.email}: {e.detail}</p>)}
        </div>
      )}
      {err && <p className="mt-3 text-2xs text-destructive">{err}</p>}
      <div className="mt-5 flex justify-end gap-2">
        <button type="button" onClick={onClose} className="rounded-lg border border-border px-4 py-2 text-2sm font-medium text-foreground hover:bg-secondary">{t("common.cancel")}</button>
        <button type="button" onClick={submit} disabled={saving} className="rounded-lg bg-primary px-4 py-2 text-2sm font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-50">
          {saving ? t("adm.sending") : t("adm.sendInvites")}
        </button>
      </div>
    </Modal>
  );
}
