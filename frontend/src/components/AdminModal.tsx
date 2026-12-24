import { useEffect, useState } from "react";
import { Users, ClipboardList, Check, X, Ban, RotateCcw, Shield, KeyRound, Copy } from "lucide-react";
import { api } from "../lib/api";
import { copyTextWithFallback } from "../lib/authHelpers";
import type { AdminAuditEntry, AuthUser } from "../types";

interface AdminModalProps {
  open: boolean;
  onClose: () => void;
  onUsersChanged: () => Promise<void>;
}

export function AdminModal({ open, onClose, onUsersChanged }: AdminModalProps) {
  const [tab, setTab] = useState<"users" | "audit">("users");
  const [filter, setFilter] = useState<"pending" | "active" | "all">("all");
  const [users, setUsers] = useState<AuthUser[]>([]);
  const [audit, setAudit] = useState<AdminAuditEntry[]>([]);
  const [err, setErr] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<number | null>(null);
  const [resetBox, setResetBox] = useState<{ username: string; code: string; expiresAt: string } | null>(null);
  const [copied, setCopied] = useState(false);

  async function loadUsers(st?: "pending" | "active" | "all") {
    const f = st ?? filter;
    const list = await api.adminListUsers(f === "all" ? undefined : f);
    setUsers(list);
  }

  async function loadAudit() {
    setAudit(await api.adminListAudit(100));
  }

  useEffect(() => {
    if (!open) {
      // B6: limpar código de reset 1x da memória ao fechar
      setResetBox(null);
      setCopied(false);
      setErr(null);
      return;
    }
    setErr(null);
    if (tab === "users") {
      void loadUsers(filter).catch((e) => setErr(e instanceof Error ? e.message : "Erro ao carregar usuários."));
    } else {
      void loadAudit().catch((e) => setErr(e instanceof Error ? e.message : "Erro ao carregar auditoria."));
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, tab, filter]);

  if (!open) return null;

  async function runAction(uid: number, fn: () => Promise<unknown>) {
    setErr(null);
    setBusyId(uid);
    try {
      await fn();
      await loadUsers(filter);
      await onUsersChanged();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Erro ao executar ação.");
    } finally {
      setBusyId(null);
    }
  }

  function handleClose() {
    setResetBox(null);
    setCopied(false);
    setErr(null);
    onClose();
  }

  const statusBadge: Record<string, string> = {
    pending: "bg-amber-900/60 text-amber-200 border-amber-700/70",
    active: "bg-emerald-900/60 text-emerald-200 border-emerald-700/70",
    disabled: "bg-slate-800 text-slate-300 border-slate-600",
    rejected: "bg-red-950/60 text-red-300 border-red-800/70",
  };

  return (
    <div
      data-testid="admin-modal"
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/80 p-4"
    >
      <div className="flex max-h-[85vh] w-full max-w-3xl flex-col rounded-xl border border-slate-700 bg-slate-900 shadow-2xl">
        <div className="flex items-center justify-between border-b border-slate-800 px-5 py-3">
          <div className="flex items-center gap-2">
            <Shield className="h-4 w-4 text-sky-400" />
            <h2 className="text-sm font-semibold text-slate-100">Administração — Usuários & Auditoria</h2>
          </div>
          <button
            type="button"
            onClick={handleClose}
            className="rounded p-1 text-slate-400 hover:bg-slate-800 hover:text-white"
            aria-label="Fechar"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="flex items-center justify-between border-b border-slate-800 px-5 py-2 text-xs">
          <div className="flex gap-1">
            <button
              type="button"
              onClick={() => setTab("users")}
              className={`flex items-center gap-1 rounded px-2.5 py-1 font-medium ${
                tab === "users" ? "bg-sky-600 text-white" : "bg-slate-800 text-slate-300 hover:bg-slate-700"
              }`}
            >
              <Users className="h-3.5 w-3.5" /> Usuários
            </button>
            <button
              type="button"
              onClick={() => setTab("audit")}
              className={`flex items-center gap-1 rounded px-2.5 py-1 font-medium ${
                tab === "audit" ? "bg-sky-600 text-white" : "bg-slate-800 text-slate-300 hover:bg-slate-700"
              }`}
            >
              <ClipboardList className="h-3.5 w-3.5" /> Auditoria
            </button>
          </div>
          {tab === "users" && (
            <div className="flex gap-1">
              {(["pending", "active", "all"] as const).map((f) => (
                <button
                  key={f}
                  type="button"
                  onClick={() => setFilter(f)}
                  className={`rounded px-2 py-1 ${
                    filter === f ? "bg-slate-700 text-white" : "text-slate-400 hover:bg-slate-800"
                  }`}
                >
                  {f === "pending" ? "Pendentes" : f === "active" ? "Ativos" : "Todos"}
                </button>
              ))}
            </div>
          )}
        </div>

        <div className="flex-1 overflow-y-auto p-5 space-y-3">
          {err && (
            <div className="rounded border border-red-700/70 bg-red-950/60 px-3 py-2 text-xs text-red-200">
              {err}
            </div>
          )}

          {resetBox && (
            <div
              data-testid="reset-code-box"
              className="rounded-lg border border-amber-600/70 bg-amber-950/40 p-3 text-xs space-y-1.5"
            >
              <div className="flex items-center justify-between">
                <span className="font-semibold text-amber-200">
                  Código de redefinição 1x para @{resetBox.username} (exibição única)
                </span>
                <button
                  type="button"
                  onClick={() => { setResetBox(null); setCopied(false); }}
                  className="text-amber-300 hover:text-white"
                >
                  <X className="h-3.5 w-3.5" />
                </button>
              </div>
              <div className="flex items-center gap-2">
                <code className="flex-1 select-all rounded bg-slate-950 px-2.5 py-1.5 font-mono text-sm text-amber-100">
                  {resetBox.code}
                </code>
                <button
                  type="button"
                  onClick={async () => {
                    const ok = await copyTextWithFallback(resetBox.code);
                    setCopied(ok);
                  }}
                  className="flex items-center gap-1 rounded bg-amber-600 px-2.5 py-1.5 font-medium text-white hover:bg-amber-500"
                >
                  <Copy className="h-3.5 w-3.5" /> {copied ? "Copiado!" : "Copiar"}
                </button>
              </div>
              <div className="text-[11px] text-amber-300/80">
                Válido por 30 minutos (uso único). Este código será apagado da tela ao fechar.
              </div>
            </div>
          )}

          {tab === "users" ? (
            <div className="space-y-2">
              {users.length === 0 ? (
                <div className="py-6 text-center text-xs text-slate-500">Nenhum usuário neste filtro.</div>
              ) : (
                users.map((u) => (
                  <div
                    key={u.id}
                    data-testid={`admin-user-row-${u.username}`}
                    className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-800 bg-slate-950/60 px-3 py-2 text-xs"
                  >
                    <div className="min-w-0">
                      <div className="flex items-center gap-2">
                        <span className="font-semibold text-slate-100">{u.display_name || u.username}</span>
                        <span className="font-mono text-[11px] text-slate-400">@{u.username}</span>
                        <span className={`rounded border px-1.5 py-0.5 text-[10px] ${statusBadge[u.status] ?? ""}`}>
                          {u.status}
                        </span>
                        <span className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] text-sky-300">
                          {u.role}
                        </span>
                      </div>
                      {u.email && <div className="text-[11px] text-slate-500">{u.email}</div>}
                    </div>
                    <div className="flex flex-wrap items-center gap-1">
                      {u.status === "pending" && (
                        <>
                          <button
                            type="button"
                            disabled={busyId === u.id}
                            onClick={() => runAction(u.id, () => api.adminApproveUser(u.id))}
                            className="flex items-center gap-1 rounded bg-emerald-700 px-2 py-1 text-[11px] text-white hover:bg-emerald-600"
                          >
                            <Check className="h-3 w-3" /> Aprovar
                          </button>
                          <button
                            type="button"
                            disabled={busyId === u.id}
                            onClick={() => runAction(u.id, () => api.adminRejectUser(u.id))}
                            className="flex items-center gap-1 rounded bg-red-800 px-2 py-1 text-[11px] text-white hover:bg-red-700"
                          >
                            <X className="h-3 w-3" /> Rejeitar
                          </button>
                        </>
                      )}
                      {u.status === "active" && (
                        <>
                          <button
                            type="button"
                            disabled={busyId === u.id}
                            onClick={() => runAction(u.id, () => api.adminSetUserRole(u.id, u.role === "admin" ? "user" : "admin"))}
                            className="rounded bg-slate-800 px-2 py-1 text-[11px] text-slate-200 hover:bg-slate-700"
                          >
                            {u.role === "admin" ? "Rebaixar" : "Promover admin"}
                          </button>
                          <button
                            type="button"
                            disabled={busyId === u.id}
                            onClick={() => runAction(u.id, () => api.adminDisableUser(u.id))}
                            className="flex items-center gap-1 rounded bg-slate-800 px-2 py-1 text-[11px] text-amber-300 hover:bg-slate-700"
                          >
                            <Ban className="h-3 w-3" /> Desativar
                          </button>
                          <button
                            type="button"
                            disabled={busyId === u.id}
                            onClick={async () => {
                              setErr(null);
                              setBusyId(u.id);
                              try {
                                const res = await api.adminCreateResetCode(u.id);
                                setCopied(false);
                                setResetBox({ username: res.username, code: res.code, expiresAt: res.expires_at });
                              } catch (e) {
                                setErr(e instanceof Error ? e.message : "Erro ao gerar código.");
                              } finally {
                                setBusyId(null);
                              }
                            }}
                            className="flex items-center gap-1 rounded bg-slate-800 px-2 py-1 text-[11px] text-sky-300 hover:bg-slate-700"
                          >
                            <KeyRound className="h-3 w-3" /> Reset 1x
                          </button>
                        </>
                      )}
                      {(u.status === "disabled" || u.status === "rejected") && (
                        <button
                          type="button"
                          disabled={busyId === u.id}
                          onClick={() => runAction(u.id, () => api.adminEnableUser(u.id))}
                          className="flex items-center gap-1 rounded bg-emerald-800 px-2 py-1 text-[11px] text-white hover:bg-emerald-700"
                        >
                          <RotateCcw className="h-3 w-3" /> Reativar
                        </button>
                      )}
                    </div>
                  </div>
                ))
              )}
            </div>
          ) : (
            <div className="space-y-1.5">
              {audit.length === 0 ? (
                <div className="py-6 text-center text-xs text-slate-500">Nenhum evento registrado.</div>
              ) : (
                audit.map((ev) => (
                  <div
                    key={ev.id}
                    className="flex items-center justify-between gap-2 rounded border border-slate-800 bg-slate-950/60 px-3 py-1.5 text-[11px]"
                  >
                    <div className="min-w-0 truncate">
                      <span className="font-mono font-semibold text-sky-300">{ev.action}</span>
                      {ev.actor_username && <span className="ml-2 text-slate-300">por @{ev.actor_username}</span>}
                      {ev.target_type && (
                        <span className="ml-2 text-slate-400">
                          ({ev.target_type}#{ev.target_id})
                        </span>
                      )}
                    </div>
                    <span className="shrink-0 font-mono text-[10px] text-slate-500">{ev.created_at}</span>
                  </div>
                ))
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
