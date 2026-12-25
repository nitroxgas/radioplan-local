import { useEffect, useMemo, useState } from "react";
import { Radio, RefreshCw, X, CheckCircle2, AlertTriangle, ChevronDown, ChevronRight, RotateCcw } from "lucide-react";
import { api } from "../lib/api";
import {
  fieldLabelPtBr,
  filterPreviewItems,
  formatDiffSummary,
  formatUnixSecondsLocal,
  ignoreReasonNeedsCoordinates,
  tokenPlaceholder,
} from "../lib/meshmonitorHelpers";
import type {
  MeshMonitorAction,
  MeshMonitorConfig,
  MeshMonitorForceIncludeRecord,
  MeshMonitorLinkRecord,
  MeshMonitorPreviewResult,
  MeshMonitorStatus,
} from "../types";

interface MeshMonitorModalProps {
  open: boolean;
  onClose: () => void;
  onSynced: () => Promise<void>;
}

const ACTION_BADGES: Record<MeshMonitorAction, { label: string; cls: string }> = {
  new: { label: "Novos", cls: "border-emerald-600/60 bg-emerald-950/50 text-emerald-300" },
  updated: { label: "Atualizados", cls: "border-sky-600/60 bg-sky-950/50 text-sky-300" },
  protected: { label: "Protegidos", cls: "border-amber-600/60 bg-amber-950/50 text-amber-300" },
  ignored: { label: "Ignorados", cls: "border-slate-700 bg-slate-900 text-slate-300" },
  unchanged: { label: "Sem mudança", cls: "border-slate-800 bg-slate-950 text-slate-400" },
  missing: { label: "Não vistos", cls: "border-purple-700/60 bg-purple-950/40 text-purple-300" },
};

export function MeshMonitorModal({ open, onClose, onSynced }: MeshMonitorModalProps) {
  const [cfg, setCfg] = useState<MeshMonitorConfig | null>(null);
  const [status, setStatus] = useState<MeshMonitorStatus | null>(null);
  const [ignored, setIgnored] = useState<MeshMonitorLinkRecord[]>([]);
  const [forceInclude, setForceInclude] = useState<MeshMonitorForceIncludeRecord[]>([]);
  const [showForceInclude, setShowForceInclude] = useState(true);
  const [tokenInput, setTokenInput] = useState("");
  const [showFilters, setShowFilters] = useState(false);
  const [showIgnored, setShowIgnored] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<{ kind: "ok" | "err" | "warn"; text: string } | null>(null);
  const [preview, setPreview] = useState<MeshMonitorPreviewResult | null>(null);
  const [actionFilter, setActionFilter] = useState<MeshMonitorAction | "all">("all");
  const [search, setSearch] = useState("");

  async function loadAll() {
    try {
      const [c, s, ig, fi] = await Promise.all([
        api.meshmonitorGetConfig(),
        api.meshmonitorStatus(),
        api.meshmonitorIgnored(),
        api.meshmonitorForceIncludeList(),
      ]);
      setCfg(c);
      setStatus(s);
      setIgnored(ig);
      setForceInclude(fi);
    } catch (err) {
      setFeedback({ kind: "err", text: err instanceof Error ? err.message : "Erro ao carregar configuração." });
    }
  }

  useEffect(() => {
    if (open) {
      setFeedback(null);
      setTokenInput("");
      void loadAll();
    }
  }, [open]);

  const filteredItems = useMemo(() => {
    if (!preview) return [];
    return filterPreviewItems(preview.items, actionFilter, search);
  }, [preview, actionFilter, search]);

  if (!open) return null;

  async function handleSaveConfig(): Promise<boolean> {
    if (!cfg) return false;
    setBusy("Salvando configuração...");
    setFeedback(null);
    try {
      const saved = await api.meshmonitorSaveConfig({
        base_url: cfg.base_url,
        source_id: cfg.source_id,
        active_only: cfg.active_only,
        since_days: cfg.since_days,
        min_precision_bits: cfg.min_precision_bits,
        skip_mobile: cfg.skip_mobile,
        skip_ignored: cfg.skip_ignored,
        skip_hidden: cfg.skip_hidden,
        skip_meshcore: cfg.skip_meshcore,
        group_mode: cfg.group_mode,
        sync_interval_min: cfg.sync_interval_min,
        timeout_s: cfg.timeout_s,
        publish_public_sites: Boolean(cfg.publish_public_sites),
      });
      setCfg(saved);
      setFeedback({ kind: "ok", text: "Configuração salva." });
      return true;
    } catch (err) {
      setFeedback({ kind: "err", text: err instanceof Error ? err.message : "Erro ao salvar configuração." });
      return false;
    } finally {
      setBusy(null);
    }
  }

  async function handleSaveToken() {
    if (!tokenInput.trim()) return;
    setBusy("Salvando token...");
    setFeedback(null);
    try {
      const st = await api.meshmonitorSaveToken(tokenInput);
      setTokenInput("");
      setCfg((prev) => (prev ? { ...prev, ...st } : prev));
      setStatus((prev) => (prev ? { ...prev, ...st } : prev));
      if (st.warning) {
        setFeedback({ kind: "warn", text: st.warning });
      } else {
        setFeedback({ kind: "ok", text: "Token salvo com permissão restrita (fora do SQLite)." });
      }
    } catch (err) {
      setFeedback({ kind: "err", text: err instanceof Error ? err.message : "Erro ao salvar token." });
    } finally {
      setBusy(null);
    }
  }

  async function handleDeleteToken() {
    setBusy("Removendo token...");
    setFeedback(null);
    try {
      const st = await api.meshmonitorDeleteToken();
      setCfg((prev) => (prev ? { ...prev, ...st } : prev));
      setStatus((prev) => (prev ? { ...prev, ...st } : prev));
      setFeedback({ kind: "ok", text: "Token removido do arquivo local." });
    } catch (err) {
      setFeedback({ kind: "err", text: err instanceof Error ? err.message : "Erro ao remover token." });
    } finally {
      setBusy(null);
    }
  }

  async function handleTest() {
    if (!(await handleSaveConfig())) return;
    setBusy("Testando conexão...");
    setFeedback(null);
    try {
      const r = await api.meshmonitorTest();
      setStatus(await api.meshmonitorStatus());
      const extra = r.sources.length ? " (sources: " + r.sources.join(", ") + ")" : "";
      setFeedback({
        kind: "ok",
        text: "Conectado · " + r.node_count + " nó(s) na source '" + r.source_id + "'" + extra + ".",
      });
    } catch (err) {
      setStatus(await api.meshmonitorStatus());
      setFeedback({ kind: "err", text: err instanceof Error ? err.message : "Falha ao testar conexão." });
    } finally {
      setBusy(null);
    }
  }

  async function handlePreview() {
    if (!(await handleSaveConfig())) return;
    setBusy("Gerando prévia (dry-run)...");
    setFeedback(null);
    try {
      const res = await api.meshmonitorPreview();
      setPreview(res);
      setActionFilter("all");
      setFeedback({
        kind: "ok",
        text: "Prévia pronta: " + res.counts.new + " novo(s), " + res.counts.updated + " atualizado(s), " + res.counts.protected + " protegido(s), " + res.counts.ignored + " ignorado(s).",
      });
    } catch (err) {
      setFeedback({ kind: "err", text: err instanceof Error ? err.message : "Erro ao gerar prévia." });
    } finally {
      setBusy(null);
    }
  }

  async function handleSync() {
    if (!(await handleSaveConfig())) return;
    setBusy("Sincronizando nós...");
    setFeedback(null);
    try {
      const res = await api.meshmonitorSync();
      setPreview(res);
      const [st, ig, fi] = await Promise.all([
        api.meshmonitorStatus(),
        api.meshmonitorIgnored(),
        api.meshmonitorForceIncludeList(),
      ]);
      setStatus(st);
      setIgnored(ig);
      setForceInclude(fi);
      await onSynced();
      setFeedback({
        kind: "ok",
        text: "Sincronização concluída: " + res.applied.created + " criado(s), " + res.applied.updated + " atualizado(s), " + res.counts.protected + " protegido(s), " + res.counts.ignored + " ignorado(s).",
      });
    } catch (err) {
      setStatus(await api.meshmonitorStatus());
      setFeedback({ kind: "err", text: err instanceof Error ? err.message : "Erro na sincronização." });
    } finally {
      setBusy(null);
    }
  }

  async function refreshPreviewIfOpen() {
    if (!preview) return;
    const res = await api.meshmonitorPreview();
    setPreview(res);
  }

  async function handleToggleForceInclude(nodeId: string, currentlyForced: boolean) {
    setBusy(currentlyForced ? "Removendo inclusão forçada..." : "Forçando inclusão do nó...");
    setFeedback(null);
    try {
      if (currentlyForced) {
        await api.meshmonitorForceIncludeRemove(nodeId, cfg?.source_id);
      } else {
        await api.meshmonitorForceIncludeAdd(nodeId, cfg?.source_id);
      }
      setForceInclude(await api.meshmonitorForceIncludeList());
      await refreshPreviewIfOpen();
      setFeedback({
        kind: "ok",
        text: currentlyForced
          ? "Nó " + nodeId + " removido da inclusão forçada. A lista vale nas próximas sincronizações."
          : "Nó " + nodeId + " marcado para inclusão forçada. A escolha permanece nas próximas sincronizações.",
      });
    } catch (err) {
      setFeedback({ kind: "err", text: err instanceof Error ? err.message : "Erro ao atualizar inclusão forçada." });
    } finally {
      setBusy(null);
    }
  }

  async function handleUnignore(link: MeshMonitorLinkRecord) {
    setBusy("Reabilitando nó...");
    try {
      await api.meshmonitorUnignore(link.node_id, link.source_id);
      setIgnored(await api.meshmonitorIgnored());
      setFeedback({ kind: "ok", text: "Nó " + link.node_id + " reabilitado; rode a prévia ou sincronize novamente." });
    } catch (err) {
      setFeedback({ kind: "err", text: err instanceof Error ? err.message : "Erro ao reabilitar nó." });
    } finally {
      setBusy(null);
    }
  }

  const lastRunLocal = status?.last_run_at ? new Date(status.last_run_at).toLocaleString("pt-BR") : null;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 text-xs text-slate-100">
      <div className="flex max-h-[90vh] w-full max-w-4xl flex-col overflow-hidden rounded-xl border border-slate-700 bg-slate-900 shadow-2xl">
        <div className="flex items-center justify-between border-b border-slate-800 px-4 py-3">
          <div className="flex items-center gap-2">
            <Radio className="h-4 w-4 text-sky-400" />
            <span className="text-sm font-semibold text-white">Integração MeshMonitor (REST API v1)</span>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded p-1 text-slate-400 hover:bg-slate-800 hover:text-white"
            aria-label="Fechar"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="flex flex-1 flex-col gap-3 overflow-y-auto p-4">
          {!cfg ? (
            <div className="py-8 text-center text-slate-400">Carregando configuração...</div>
          ) : (
            <>
              <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-3">
                <div className="mb-2 font-semibold text-slate-200">1. Conexão e Token Bearer</div>
                <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
                  <div className="sm:col-span-2">
                    <label className="mb-0.5 block text-[11px] text-slate-400">URL base do MeshMonitor</label>
                    <input
                      value={cfg.base_url}
                      onChange={(e) => setCfg({ ...cfg, base_url: e.target.value })}
                      placeholder="http://127.0.0.1:3001"
                      className="w-full rounded border border-slate-700 bg-slate-950 px-2 py-1.5 text-slate-100 outline-none focus:border-sky-500"
                    />
                  </div>
                  <div>
                    <label className="mb-0.5 block text-[11px] text-slate-400">Source ID</label>
                    <input
                      value={cfg.source_id}
                      onChange={(e) => setCfg({ ...cfg, source_id: e.target.value })}
                      placeholder="default"
                      className="w-full rounded border border-slate-700 bg-slate-950 px-2 py-1.5 text-slate-100 outline-none focus:border-sky-500"
                    />
                  </div>
                </div>

                <div className="mt-2 flex flex-wrap items-end gap-2">
                  <div className="min-w-[220px] flex-1">
                    <label className="mb-0.5 block text-[11px] text-slate-400">
                      Token API (somente leitura, fora do SQLite)
                    </label>
                    <input
                      type="password"
                      autoComplete="off"
                      value={tokenInput}
                      onChange={(e) => setTokenInput(e.target.value)}
                      placeholder={tokenPlaceholder(cfg.has_token, cfg.token_source, cfg.token_mask)}
                      className="w-full rounded border border-slate-700 bg-slate-950 px-2 py-1.5 text-slate-100 outline-none focus:border-sky-500"
                    />
                  </div>
                  <button
                    type="button"
                    disabled={!!busy || !tokenInput.trim()}
                    onClick={() => void handleSaveToken()}
                    className="rounded border border-sky-700 bg-sky-900/50 px-2.5 py-1.5 font-medium text-sky-200 hover:bg-sky-800/60 disabled:opacity-40"
                  >
                    Salvar token
                  </button>
                  {cfg.token_source === "file" && (
                    <button
                      type="button"
                      disabled={!!busy}
                      onClick={() => void handleDeleteToken()}
                      className="rounded border border-red-800/70 bg-red-950/40 px-2.5 py-1.5 text-red-300 hover:bg-red-900/40 disabled:opacity-40"
                    >
                      Remover token
                    </button>
                  )}
                  <button
                    type="button"
                    disabled={!!busy}
                    onClick={() => void handleTest()}
                    className="rounded border border-slate-700 bg-slate-800 px-2.5 py-1.5 font-medium text-slate-100 hover:bg-slate-700 disabled:opacity-40"
                  >
                    Testar conexão
                  </button>
                </div>

                {cfg.token_source === "env" && (
                  <div className="mt-2 rounded border border-amber-700/50 bg-amber-950/30 px-2 py-1 text-[11px] text-amber-300">
                    Token ativo via variável de ambiente <code>RADIOPLAN_MESHMONITOR_TOKEN</code> (tem precedência sobre arquivo local).
                  </div>
                )}
              </div>

              <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-3">
                <button
                  type="button"
                  onClick={() => setShowFilters((v) => !v)}
                  className="flex w-full items-center justify-between font-semibold text-slate-200"
                >
                  <span>2. Filtros e opções de sincronização</span>
                  {showFilters ? <ChevronDown className="h-4 w-4" /> : <ChevronRight className="h-4 w-4" />}
                </button>
                {showFilters && (
                  <div className="mt-2.5 grid grid-cols-1 gap-2 sm:grid-cols-2">
                    <label className="flex items-center gap-2 text-slate-300">
                      <input
                        type="checkbox"
                        checked={cfg.active_only}
                        onChange={(e) => setCfg({ ...cfg, active_only: e.target.checked })}
                      />
                      Somente nós ativos nos últimos
                      <input
                        type="number"
                        min={1}
                        max={3650}
                        value={cfg.since_days}
                        onChange={(e) => setCfg({ ...cfg, since_days: Math.max(1, Number(e.target.value) || 7) })}
                        className="w-16 rounded border border-slate-700 bg-slate-950 px-1.5 py-0.5 text-center"
                      />
                      dias
                    </label>
                    <label className="flex items-center gap-2 text-slate-300">
                      Precisão mínima (bits, 0 = sem filtro):
                      <input
                        type="number"
                        min={0}
                        max={32}
                        value={cfg.min_precision_bits}
                        onChange={(e) =>
                          setCfg({ ...cfg, min_precision_bits: Math.max(0, Math.min(32, Number(e.target.value) || 0)) })
                        }
                        className="w-16 rounded border border-slate-700 bg-slate-950 px-1.5 py-0.5 text-center"
                      />
                    </label>
                    <label className="flex items-center gap-2 text-slate-300">
                      <input
                        type="checkbox"
                        checked={cfg.skip_mobile}
                        onChange={(e) => setCfg({ ...cfg, skip_mobile: e.target.checked })}
                      />
                      Pular nós móveis (flag mobile do MeshMonitor; papéis de infraestrutura como ROUTER, ROUTER_LATE, REPEATER e CLIENT_BASE não são pulados)
                    </label>
                    <label className="flex items-center gap-2 text-slate-300">
                      <input
                        type="checkbox"
                        checked={cfg.skip_ignored}
                        onChange={(e) => setCfg({ ...cfg, skip_ignored: e.target.checked })}
                      />
                      Pular ignorados no MeshMonitor
                    </label>
                    <label className="flex items-center gap-2 text-slate-300">
                      <input
                        type="checkbox"
                        checked={cfg.skip_hidden}
                        onChange={(e) => setCfg({ ...cfg, skip_hidden: e.target.checked })}
                      />
                      Pular ocultos do mapa
                    </label>
                    <label className="flex items-center gap-2 text-slate-300">
                      <input
                        type="checkbox"
                        checked={cfg.skip_meshcore}
                        onChange={(e) => setCfg({ ...cfg, skip_meshcore: e.target.checked })}
                      />
                      Pular nós MeshCore
                    </label>
                    <label className="col-span-2 flex items-center gap-2 text-sky-300">
                      <input
                        type="checkbox"
                        checked={Boolean(cfg.publish_public_sites)}
                        onChange={(e) => setCfg({ ...cfg, publish_public_sites: e.target.checked })}
                      />
                      Publicar novos nós importados como públicos (não altera nós já existentes)
                    </label>
                    <label className="flex items-center gap-2 text-slate-300">
                      Grupo:
                      <select
                        value={cfg.group_mode}
                        onChange={(e) => setCfg({ ...cfg, group_mode: e.target.value as "single" | "by_role" })}
                        className="rounded border border-slate-700 bg-slate-950 px-2 py-1"
                      >
                        <option value="single">MeshMonitor (único)</option>
                        <option value="by_role">MeshMonitor/&lt;PAPEL&gt;</option>
                      </select>
                    </label>
                    <label className="flex items-center gap-2 text-slate-300">
                      Sync automático (min, 0 = desligado):
                      <input
                        type="number"
                        min={0}
                        max={10080}
                        value={cfg.sync_interval_min}
                        onChange={(e) =>
                          setCfg({ ...cfg, sync_interval_min: Math.max(0, Number(e.target.value) || 0) })
                        }
                        className="w-20 rounded border border-slate-700 bg-slate-950 px-1.5 py-0.5 text-center"
                      />
                    </label>
                  </div>
                )}
              </div>

              <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-800 bg-slate-950/60 p-3">
                <div className="text-[11px] text-slate-400">
                  {lastRunLocal ? (
                    <span>
                      Última execução: <b className="text-slate-200">{lastRunLocal}</b> ({status?.last_run_kind}) ·{" "}
                      <span
                        className={
                          status?.last_result === "ok"
                            ? "text-emerald-400"
                            : status?.last_result === "error"
                            ? "text-red-400"
                            : "text-amber-300"
                        }
                      >
                        {status?.last_result?.toUpperCase()}
                      </span>
                      {status?.last_error ? " — " + status.last_error : ""}
                    </span>
                  ) : (
                    <span>Nenhuma sincronização executada ainda.</span>
                  )}
                </div>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    disabled={!!busy}
                    onClick={() => void handleSaveConfig()}
                    className="rounded border border-slate-700 bg-slate-800 px-2.5 py-1.5 text-slate-200 hover:bg-slate-700 disabled:opacity-40"
                  >
                    Salvar config
                  </button>
                  <button
                    type="button"
                    disabled={!!busy}
                    onClick={() => void handlePreview()}
                    className="rounded border border-sky-600 bg-sky-900/50 px-3 py-1.5 font-medium text-sky-200 hover:bg-sky-800/60 disabled:opacity-40"
                  >
                    Ver prévia
                  </button>
                  <button
                    type="button"
                    disabled={!!busy}
                    onClick={() => void handleSync()}
                    className="inline-flex items-center gap-1.5 rounded bg-emerald-600 px-3 py-1.5 font-semibold text-white hover:bg-emerald-500 disabled:opacity-40"
                  >
                    <RefreshCw className={"h-3.5 w-3.5" + (busy ? " animate-spin" : "")} />
                    Sincronizar agora
                  </button>
                </div>
              </div>

              {busy && <div className="text-[11px] text-sky-300">{busy}</div>}

              {feedback && (
                <div
                  className={
                    "flex items-start gap-2 rounded border px-3 py-2 text-[11px] " +
                    (feedback.kind === "ok"
                      ? "border-emerald-700/60 bg-emerald-950/40 text-emerald-200"
                      : feedback.kind === "warn"
                      ? "border-amber-700/60 bg-amber-950/40 text-amber-200"
                      : "border-red-700/60 bg-red-950/40 text-red-200")
                  }
                >
                  {feedback.kind === "ok" ? (
                    <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                  ) : (
                    <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                  )}
                  <span>{feedback.text}</span>
                </div>
              )}

              {preview && (
                <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-3">
                  <div className="mb-2 flex flex-wrap items-center gap-1.5">
                    <button
                      type="button"
                      onClick={() => setActionFilter("all")}
                      className={
                        "rounded border px-2 py-1 text-[11px] " +
                        (actionFilter === "all"
                          ? "border-white bg-slate-800 font-semibold text-white"
                          : "border-slate-700 bg-slate-900 text-slate-300")
                      }
                    >
                      Todos ({preview.items.length})
                    </button>
                    {(Object.keys(ACTION_BADGES) as MeshMonitorAction[]).map((act) => (
                      <button
                        key={act}
                        type="button"
                        onClick={() => setActionFilter(actionFilter === act ? "all" : act)}
                        className={
                          "rounded border px-2 py-1 text-[11px] " +
                          ACTION_BADGES[act].cls + " " +
                          (actionFilter === act ? "ring-1 ring-white" : "opacity-85 hover:opacity-100")
                        }
                      >
                        {ACTION_BADGES[act].label} ({preview.counts[act]})
                      </button>
                    ))}
                  </div>

                  <input
                    value={search}
                    onChange={(e) => setSearch(e.target.value)}
                    placeholder="Buscar na prévia por nome, nodeId ou motivo..."
                    className="mb-2 w-full rounded border border-slate-700 bg-slate-950 px-2 py-1 text-slate-100 outline-none focus:border-sky-500"
                  />

                  <div className="max-h-60 overflow-y-auto rounded border border-slate-800">
                    <table className="w-full text-left text-[11px]">
                      <thead className="sticky top-0 bg-slate-900 text-slate-400">
                        <tr>
                          <th className="px-2 py-1.5">Nome</th>
                          <th className="px-2 py-1.5">Node ID</th>
                          <th className="px-2 py-1.5">Papel</th>
                          <th className="px-2 py-1.5">Ação / Detalhes</th>
                          <th className="px-2 py-1.5">Inclusão</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-800/70">
                        {filteredItems.map((it) => {
                          const diffs = formatDiffSummary(it.diff);
                          const forced = Boolean(it.force_included);
                          const canToggle = it.node_id !== "?" && it.action !== "missing";
                          const needsCoords = it.action === "ignored" && ignoreReasonNeedsCoordinates(it.reason);
                          return (
                            <tr key={it.action + "-" + it.node_id} className="hover:bg-slate-900/50">
                              <td className="px-2 py-1.5 font-medium text-slate-100">
                                {it.name}
                                {it.possible_match && (
                                  <div className="text-[10px] text-amber-300">
                                    possível correspondência: {it.possible_match}
                                  </div>
                                )}
                              </td>
                              <td className="px-2 py-1.5 font-mono text-slate-300">{it.node_id}</td>
                              <td className="px-2 py-1.5 text-slate-300">{it.role}</td>
                              <td className="px-2 py-1.5">
                                <span className={"inline-block rounded border px-1.5 py-0.5 text-[10px] " + ACTION_BADGES[it.action].cls}>
                                  {ACTION_BADGES[it.action].label}
                                </span>{" "}
                                <span className="text-slate-300">{it.reason}</span>
                                {forced && (
                                  <div className="mt-0.5 text-[10px] text-sky-300">inclusão forçada</div>
                                )}
                                {needsCoords && (
                                  <div className="mt-0.5 text-[10px] text-amber-300">
                                    Sem coordenadas válidas o site não pode ser plotado no mapa. Informe GPS ou override de posição no MeshMonitor.
                                  </div>
                                )}
                                {diffs.length > 0 && (
                                  <div className="mt-0.5 text-[10px] text-sky-300">{diffs.join(" · ")}</div>
                                )}
                                {it.protected_fields.length > 0 && (
                                  <div className="mt-0.5 text-[10px] text-amber-300">
                                    Campos protegidos: {it.protected_fields.map(fieldLabelPtBr).join(", ")}
                                  </div>
                                )}
                                {it.warnings.length > 0 && (
                                  <div className="mt-0.5 text-[10px] text-amber-400">{it.warnings.join(" · ")}</div>
                                )}
                              </td>
                              <td className="px-2 py-1.5">
                                {canToggle ? (
                                  <label className="inline-flex items-center gap-1.5 text-[10px] text-slate-300">
                                    <input
                                      type="checkbox"
                                      checked={forced}
                                      disabled={!!busy}
                                      onChange={() => void handleToggleForceInclude(it.node_id, forced)}
                                    />
                                    Forçar
                                  </label>
                                ) : (
                                  <span className="text-slate-600">—</span>
                                )}
                              </td>
                            </tr>
                          );
                        })}
                        {filteredItems.length === 0 && (
                          <tr>
                            <td colSpan={5} className="px-2 py-4 text-center text-slate-500">
                              Nenhum item corresponde ao filtro.
                            </td>
                          </tr>
                        )}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}

              {forceInclude.length > 0 && (
                <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-3">
                  <button
                    type="button"
                    onClick={() => setShowForceInclude((v) => !v)}
                    className="flex w-full items-center justify-between font-semibold text-slate-200"
                  >
                    <span>Nós com inclusão forçada ({forceInclude.length})</span>
                    {showForceInclude ? <ChevronDown className="h-4 w-4" /> : <ChevronRight className="h-4 w-4" />}
                  </button>
                  {showForceInclude && (
                    <div className="mt-2 flex flex-col gap-1.5">
                      <p className="text-[11px] text-slate-400">
                        Estes nós entram na sincronização mesmo se os filtros padrão os ignorariam.
                        Sem coordenadas GPS válidas, o nó continua sem ser plotado até haver posição.
                      </p>
                      {forceInclude.map((row) => (
                        <div
                          key={row.source_id + ":" + row.node_id}
                          className="flex items-center justify-between rounded border border-slate-800 bg-slate-900/60 px-2.5 py-1.5 text-[11px]"
                        >
                          <div>
                            <span className="font-mono text-slate-200">{row.node_id}</span>{" "}
                            <span className="text-slate-400">(source: {row.source_id})</span>
                          </div>
                          <button
                            type="button"
                            disabled={!!busy}
                            onClick={() => void handleToggleForceInclude(row.node_id, true)}
                            className="rounded border border-slate-700 bg-slate-800 px-2 py-0.5 text-slate-200 hover:bg-slate-700"
                          >
                            Remover
                          </button>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}

              {ignored.length > 0 && (
                <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-3">
                  <button
                    type="button"
                    onClick={() => setShowIgnored((v) => !v)}
                    className="flex w-full items-center justify-between font-semibold text-slate-200"
                  >
                    <span>Nós ignorados (sites apagados: {ignored.length})</span>
                    {showIgnored ? <ChevronDown className="h-4 w-4" /> : <ChevronRight className="h-4 w-4" />}
                  </button>
                  {showIgnored && (
                    <div className="mt-2 flex flex-col gap-1.5">
                      {ignored.map((lk) => (
                        <div
                          key={lk.source_id + ":" + lk.node_id}
                          className="flex items-center justify-between rounded border border-slate-800 bg-slate-900/60 px-2.5 py-1.5 text-[11px]"
                        >
                          <div>
                            <span className="font-mono text-slate-200">{lk.node_id}</span>{" "}
                            <span className="text-slate-400">
                              ({lk.last_synced_name || "sem nome"} · source: {lk.source_id} · visto:{" "}
                              {formatUnixSecondsLocal(lk.last_heard)})
                            </span>
                          </div>
                          <button
                            type="button"
                            disabled={!!busy}
                            onClick={() => void handleUnignore(lk)}
                            className="inline-flex items-center gap-1 rounded border border-sky-700 bg-sky-900/40 px-2 py-0.5 text-sky-200 hover:bg-sky-800/50"
                          >
                            <RotateCcw className="h-3 w-3" /> Reabilitar
                          </button>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  );
}
