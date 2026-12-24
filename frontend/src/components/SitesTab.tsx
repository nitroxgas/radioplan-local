import { useEffect, useMemo, useRef, useState } from "react";
import { Home, MapPin, Plus, Trash2, Upload, Download, Crosshair, Radio } from "lucide-react";
import { api } from "../lib/api";
import { groupColor } from "../lib/rfUnits";
import type { AuthCapabilities, MeshMonitorLinkRecord, ParsedCoords, SiteRecord } from "../types";
import { fieldLabelPtBr, formatUnixSecondsLocal, protectedFieldsFromLink } from "../lib/meshmonitorHelpers";
import { MeshMonitorModal } from "./MeshMonitorModal";
import { VisibilityControl } from "./VisibilityControl";

interface SitesTabProps {
  auth: AuthCapabilities;
  sites: SiteRecord[];
  selectedSiteId: number | null;
  pickMode: "none" | "create-site" | "sample-coverage";
  pickedCoords: { lat: number; lon: number } | null;
  onSelectSite: (site: SiteRecord | null) => void;
  onTogglePickCreate: () => void;
  onRefreshSites: () => Promise<void>;
  onFocusMap: (lat: number, lon: number, zoom?: number) => void;
}

export function SitesTab({
  auth,
  sites,
  selectedSiteId,
  pickMode,
  pickedCoords,
  onSelectSite,
  onTogglePickCreate,
  onRefreshSites,
  onFocusMap,
}: SitesTabProps) {
  const [search, setSearch] = useState("");
  const [activeGroup, setActiveGroup] = useState<string | null>(null);
  const [editingId, setEditingId] = useState<number | null>(null);
  const [name, setName] = useState("");
  const [coordInput, setCoordInput] = useState("");
  const [parsed, setParsed] = useState<ParsedCoords | null>(null);
  const [coordErr, setCoordErr] = useState<string | null>(null);
  const [elevation, setElevation] = useState("");
  const [elevNotice, setElevNotice] = useState<string | null>(null);
  const [groupName, setGroupName] = useState("");
  const [description, setDescription] = useState("");
  const [isPublic, setIsPublic] = useState(false);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [csvPolicy, setCsvPolicy] = useState<"skip" | "update">("skip");
  const [csvSummary, setCsvSummary] = useState<string | null>(null);
  const [mmOpen, setMmOpen] = useState(false);
  const [mmLinks, setMmLinks] = useState<MeshMonitorLinkRecord[]>([]);
  const fileRef = useRef<HTMLInputElement | null>(null);

  async function refreshMmLinks() {
    if (!auth.isAdmin) {
      setMmLinks([]);
      return;
    }
    try {
      setMmLinks(await api.meshmonitorLinks());
    } catch {
      // silencioso
    }
  }

  useEffect(() => {
    if (!auth.isAdmin) {
      setMmLinks([]);
      return;
    }
    void refreshMmLinks();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sites.length, auth.isAdmin]);

  const mmLinkBySiteId = useMemo(() => {
    const m = new Map<number, MeshMonitorLinkRecord>();
    for (const lk of mmLinks) {
      if (lk.site_id !== null && !lk.ignored) m.set(lk.site_id, lk);
    }
    return m;
  }, [mmLinks]);

  const editingMmLink = editingId !== null ? mmLinkBySiteId.get(editingId) ?? null : null;
  const editingProtected = useMemo(() => protectedFieldsFromLink(editingMmLink), [editingMmLink]);

  const groups = useMemo(() => {
    const set = new Set<string>();
    for (const s of sites) {
      if (s.group_name) set.add(s.group_name);
    }
    return Array.from(set).sort();
  }, [sites]);

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    return sites.filter((s) => {
      if (activeGroup && s.group_name !== activeGroup) return false;
      if (!q) return true;
      return (
        s.name.toLowerCase().includes(q) ||
        s.group_name.toLowerCase().includes(q) ||
        s.description.toLowerCase().includes(q)
      );
    });
  }, [sites, search, activeGroup]);

  async function lookupCoordsAndElevation(queryStr: string, autoFillElev: boolean) {
    setCoordErr(null);
    setElevNotice(null);
    if (!queryStr.trim()) {
      setParsed(null);
      return;
    }
    try {
      const p = await api.parseCoords(queryStr);
      setParsed(p);
      if (autoFillElev) {
        const ev = await api.demElevation(p.lat, p.lon);
        if (ev.available && ev.elevation_m !== null) {
          setElevation(String(ev.elevation_m));
        } else {
          setElevNotice("Elevação DEM indisponível (offline sem tile) — informe manualmente.");
        }
      }
    } catch (err) {
      setParsed(null);
      setCoordErr(err instanceof Error ? err.message : "Coordenada inválida");
    }
  }

  useEffect(() => {
    if (!pickedCoords) return;
    const str = `${pickedCoords.lat.toFixed(6)}, ${pickedCoords.lon.toFixed(6)}`;
    setEditingId(null);
    setCoordInput(str);
    void lookupCoordsAndElevation(str, true);
  }, [pickedCoords]);

  function loadSiteIntoForm(s: SiteRecord) {
    setEditingId(s.id);
    setName(s.name);
    const str = `${s.lat.toFixed(6)}, ${s.lon.toFixed(6)}`;
    setCoordInput(str);
    setElevation(s.elevation_m !== null ? String(s.elevation_m) : "");
    setGroupName(s.group_name);
    setDescription(s.description);
    setIsPublic(Boolean(s.is_public));
    setStatusMsg(null);
    void lookupCoordsAndElevation(str, false);
  }

  function resetForm() {
    setEditingId(null);
    setName("");
    setCoordInput("");
    setParsed(null);
    setCoordErr(null);
    setElevation("");
    setElevNotice(null);
    setGroupName("");
    setDescription("");
    setIsPublic(false);
  }

  async function handleSave() {
    setStatusMsg(null);
    if (!name.trim()) {
      setStatusMsg("Informe o nome do site.");
      return;
    }
    let p = parsed;
    if (!p && coordInput.trim()) {
      try {
        p = await api.parseCoords(coordInput);
        setParsed(p);
      } catch (err) {
        setCoordErr(err instanceof Error ? err.message : "Coordenada inválida");
        return;
      }
    }
    if (!p) {
      setStatusMsg("Informe coordenadas válidas.");
      return;
    }
    const elevNum = elevation.trim() === "" ? null : Number(elevation.replace(",", "."));
    const body: Record<string, unknown> = {
      name: name.trim(),
      lat: p.lat,
      lon: p.lon,
      elevation_m: Number.isFinite(elevNum as number) ? elevNum : null,
      group_name: groupName.trim(),
      description: description.trim(),
    };
    if (auth.isMultiuser && auth.isAdmin) {
      body.is_public = isPublic;
    }
    try {
      if (editingId !== null) {
        await api.updateSite(editingId, body);
        setStatusMsg("Site atualizado.");
      } else {
        await api.createSite(body);
        setStatusMsg("Site criado.");
      }
      await onRefreshSites();
      onFocusMap(p.lat, p.lon, 13);
      resetForm();
    } catch (err) {
      setStatusMsg(err instanceof Error ? err.message : "Erro ao salvar site");
    }
  }

  async function handleImportCsv(file: File) {
    setCsvSummary("Importando...");
    try {
      const r = await api.importCsv(file, csvPolicy, false);
      setCsvSummary(
        `Formato: ${r.format} | Importados: ${r.imported}, Atualizados: ${r.updated}, Ignorados: ${r.skipped}, Erros: ${r.errors.length}`
      );
      await onRefreshSites();
    } catch (err) {
      setCsvSummary(err instanceof Error ? err.message : "Erro ao importar CSV");
    }
  }

  return (
    <div className="flex flex-col gap-3 p-3 text-xs">
      {statusMsg && !auth.authenticated && (
        <div className="rounded border border-amber-700/60 bg-amber-950/40 px-2 py-1 text-[11px] text-amber-200">
          {statusMsg}
        </div>
      )}
      {auth.authenticated && (
      <>
      <div className="flex items-center gap-2">
        <button
          type="button"
          onClick={onTogglePickCreate}
          className={`flex flex-1 items-center justify-center gap-1.5 rounded px-2.5 py-1.5 font-medium ${
            pickMode === "create-site"
              ? "bg-amber-500 text-slate-950"
              : "bg-sky-600 text-white hover:bg-sky-500"
          }`}
        >
          <Crosshair className="h-3.5 w-3.5" />
          {pickMode === "create-site" ? "Clique no mapa..." : "Criar no mapa"}
        </button>
        <button
          type="button"
          onClick={resetForm}
          className="flex items-center gap-1 rounded border border-slate-700 bg-slate-800 px-2.5 py-1.5 text-slate-200 hover:bg-slate-700"
        >
          <Plus className="h-3.5 w-3.5" /> Novo
        </button>
      </div>

      <div className="rounded-lg border border-slate-800 bg-slate-900/70 p-2.5">
        <div className="mb-2 flex items-center justify-between">
          <span className="font-semibold text-slate-200">
            {editingId ? `Editando Site #${editingId}` : "Novo Site"}
          </span>
          {editingId && (
            <button type="button" onClick={resetForm} className="text-[11px] text-slate-400 hover:text-white">
              Cancelar
            </button>
          )}
        </div>
        {editingMmLink && (
          <div className="mb-2 rounded border border-sky-800/60 bg-sky-950/40 px-2 py-1 text-[10px] text-sky-200">
            <div>
              Vinculado ao MeshMonitor (<span className="font-mono">{editingMmLink.node_id}</span>) · visto:{" "}
              {formatUnixSecondsLocal(editingMmLink.last_heard)}
            </div>
            {editingProtected.length > 0 && (
              <div className="mt-0.5 flex items-center justify-between gap-2 text-amber-300">
                <span>Protegidos: {editingProtected.map(fieldLabelPtBr).join(", ")}</span>
                <button
                  type="button"
                  onClick={async () => {
                    await api.meshmonitorResetManual(editingMmLink.node_id, editingMmLink.source_id);
                    await refreshMmLinks();
                    setStatusMsg("Proteção manual limpa; próximo sync seguirá o MeshMonitor.");
                  }}
                  className="underline hover:text-white"
                >
                  Voltar a seguir o MeshMonitor
                </button>
              </div>
            )}
          </div>
        )}
        <div className="flex flex-col gap-2">
          <input
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="Nome do site (ex.: Morro das Almas)"
            className="rounded border border-slate-700 bg-slate-950 px-2 py-1.5 text-slate-100 outline-none focus:border-sky-500"
          />
          <div className="flex gap-1">
            <input
              value={coordInput}
              onChange={(e) => setCoordInput(e.target.value)}
              onBlur={() => void lookupCoordsAndElevation(coordInput, elevation.trim() === "")}
              placeholder="Decimal, DMS, QRA ou UTM (ex.: GG52SJ)"
              className="flex-1 rounded border border-slate-700 bg-slate-950 px-2 py-1.5 text-slate-100 outline-none focus:border-sky-500"
            />
            <button
              type="button"
              onClick={() => void lookupCoordsAndElevation(coordInput, true)}
              className="rounded border border-slate-700 bg-slate-800 px-2 text-slate-200 hover:bg-slate-700"
              title="Interpretar coordenada e consultar elevação DEM"
            >
              Validar
            </button>
          </div>
          {coordErr && <div className="text-[11px] text-red-400">{coordErr}</div>}
          {parsed && (
            <div className="grid grid-cols-2 gap-1 rounded bg-slate-950/80 p-1.5 text-[10px] text-slate-300">
              <div><span className="text-slate-500">Dec:</span> {parsed.lat.toFixed(6)}, {parsed.lon.toFixed(6)}</div>
              <div><span className="text-slate-500">QRA:</span> {parsed.qra.qra6} / {parsed.qra.qra8}</div>
              <div className="col-span-2"><span className="text-slate-500">DMS:</span> {parsed.dms.formatted}</div>
              {parsed.utm && (
                <div className="col-span-2"><span className="text-slate-500">UTM:</span> {parsed.utm.formatted}</div>
              )}
            </div>
          )}
          <div className="grid grid-cols-2 gap-2">
            <input
              value={elevation}
              onChange={(e) => setElevation(e.target.value)}
              placeholder="Elevação (m)"
              className="rounded border border-slate-700 bg-slate-950 px-2 py-1.5 text-slate-100 outline-none focus:border-sky-500"
            />
            <input
              value={groupName}
              onChange={(e) => setGroupName(e.target.value)}
              placeholder="Grupo (ex.: Floripa)"
              className="rounded border border-slate-700 bg-slate-950 px-2 py-1.5 text-slate-100 outline-none focus:border-sky-500"
            />
          </div>
          {elevNotice && <div className="text-[11px] text-amber-400">{elevNotice}</div>}
          <input
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            placeholder="Descrição opcional"
            className="rounded border border-slate-700 bg-slate-950 px-2 py-1.5 text-slate-100 outline-none focus:border-sky-500"
          />
          {auth.isMultiuser && auth.isAdmin && (
            <label className="mt-1 flex items-center gap-1.5 text-[11px] text-sky-300">
              <input
                type="checkbox"
                data-testid="site-is-public-checkbox"
                checked={isPublic}
                onChange={(e) => setIsPublic(e.target.checked)}
              />
              Público (visível a visitantes e usuários)
            </label>
          )}
          <button
            type="button"
            onClick={() => void handleSave()}
            className="rounded bg-emerald-600 py-1.5 font-medium text-white hover:bg-emerald-500"
          >
            {editingId ? "Salvar alterações" : "Adicionar Site"}
          </button>
          {statusMsg && <div className="text-[11px] text-sky-300">{statusMsg}</div>}
        </div>
      </div>

      </>
      )}

      <div className="rounded-lg border border-slate-800 bg-slate-900/60 p-2.5">
        <div className="mb-1.5 font-semibold text-slate-300">CSV (Radio Mobile / Estendido)</div>
        <div className="flex flex-wrap items-center gap-1.5">
          {auth.authenticated && (
            <>
              <select
                value={csvPolicy}
                onChange={(e) => setCsvPolicy(e.target.value as "skip" | "update")}
                className="rounded border border-slate-700 bg-slate-950 px-1.5 py-1 text-[11px] text-slate-200"
              >
                <option value="skip">Duplicata: ignorar</option>
                <option value="update">Duplicata: atualizar</option>
              </select>
              <input
                ref={fileRef}
                type="file"
                accept=".csv,text/csv"
                className="hidden"
                onChange={(e) => {
                  const f = e.target.files?.[0];
                  if (f) void handleImportCsv(f);
                  e.currentTarget.value = "";
                }}
              />
              <button
                type="button"
                onClick={() => fileRef.current?.click()}
                className="inline-flex items-center gap-1 rounded border border-slate-700 bg-slate-800 px-2 py-1 text-[11px] text-slate-100 hover:bg-slate-700"
              >
                <Upload className="h-3 w-3" /> Importar
              </button>
            </>
          )}
          <a
            href="/api/sites/export-csv?format=rmo_semicolon"
            className="inline-flex items-center gap-1 rounded border border-slate-700 bg-slate-800 px-2 py-1 text-[11px] text-slate-100 hover:bg-slate-700"
          >
            <Download className="h-3 w-3" /> RMO (;)
          </a>
          <a
            href="/api/sites/export-csv?format=extended"
            className="inline-flex items-center gap-1 rounded border border-slate-700 bg-slate-800 px-2 py-1 text-[11px] text-slate-100 hover:bg-slate-700"
          >
            <Download className="h-3 w-3" /> Estendido
          </a>
          {auth.isAdmin && (
            <button
              type="button"
              data-testid="meshmonitor-open-btn"
              onClick={() => setMmOpen(true)}
              className="inline-flex items-center gap-1 rounded border border-sky-700/70 bg-sky-950/60 px-2 py-1 text-[11px] text-sky-200 hover:bg-sky-900/60"
            >
              <Radio className="h-3 w-3" /> MeshMonitor
            </button>
          )}
        </div>
        {csvSummary && <div className="mt-1.5 text-[11px] text-sky-300">{csvSummary}</div>}
      </div>

      <input
        value={search}
        onChange={(e) => setSearch(e.target.value)}
        placeholder="Filtrar sites por nome ou grupo..."
        className="rounded border border-slate-700 bg-slate-950 px-2 py-1.5 text-slate-100 outline-none focus:border-sky-500"
      />
      {groups.length > 0 && (
        <div className="flex flex-wrap gap-1">
          <button
            type="button"
            onClick={() => setActiveGroup(null)}
            className={`rounded-full px-2 py-0.5 text-[11px] ${
              activeGroup === null ? "bg-sky-600 text-white" : "bg-slate-800 text-slate-300"
            }`}
          >
            Todos ({sites.length})
          </button>
          {groups.map((g) => (
            <button
              key={g}
              type="button"
              onClick={() => setActiveGroup(activeGroup === g ? null : g)}
              className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] ${
                activeGroup === g ? "bg-sky-600 text-white" : "bg-slate-800 text-slate-300"
              }`}
            >
              <span className="h-2 w-2 rounded-full" style={{ background: groupColor(g) }} />
              {g}
            </button>
          ))}
        </div>
      )}

      <div className="flex flex-col gap-1.5">
        {filtered.map((s) => (
          <div
            key={s.id}
            onClick={() => {
              onSelectSite(s);
              if (auth.authenticated && s.can_write !== false) {
                loadSiteIntoForm(s);
              }
              onFocusMap(s.lat, s.lon, 13);
            }}
            className={`cursor-pointer rounded border p-2 transition ${
              s.id === selectedSiteId
                ? "border-sky-500 bg-sky-950/40"
                : "border-slate-800 bg-slate-900/60 hover:border-slate-700"
            }`}
          >
            <div className="flex items-center justify-between gap-1">
              <div className="flex items-center gap-1.5 truncate font-medium text-slate-100">
                <MapPin className="h-3.5 w-3.5 shrink-0" style={{ color: s.is_home ? "#f59e0b" : groupColor(s.group_name) }} />
                <span className="truncate">{s.name}</span>
                {s.is_home && (
                  <span className="rounded bg-amber-500/20 px-1 py-0.5 text-[9px] font-bold text-amber-300">
                    HOME
                  </span>
                )}
              </div>
              <div className="flex items-center gap-1">
                <VisibilityControl
                  auth={auth}
                  isPublic={s.is_public}
                  onToggle={async (nextPub) => {
                    await api.updateSite(s.id, { is_public: nextPub });
                    await onRefreshSites();
                  }}
                  onError={(m) => setStatusMsg(m)}
                />
                {auth.authenticated && !s.is_home && (
                  <button
                    type="button"
                    title="Definir como Home"
                    onClick={async (e) => {
                      e.stopPropagation();
                      await api.setHome(s.id);
                      await onRefreshSites();
                    }}
                    className="rounded p-1 text-slate-400 hover:bg-slate-800 hover:text-amber-300"
                  >
                    <Home className="h-3.5 w-3.5" />
                  </button>
                )}
                {auth.authenticated && s.can_write !== false && (
                  <button
                    type="button"
                    title="Excluir site"
                    onClick={async (e) => {
                      e.stopPropagation();
                      if (mmLinkBySiteId.has(s.id)) {
                        const ok = window.confirm(
                          "Este site veio do MeshMonitor; ele não será recriado nas próximas sincronizações (pode reabilitar depois). Deseja excluir?"
                        );
                        if (!ok) return;
                      }
                      await api.deleteSite(s.id);
                      if (editingId === s.id) resetForm();
                      await onRefreshSites();
                      await refreshMmLinks();
                    }}
                    className="rounded p-1 text-slate-400 hover:bg-slate-800 hover:text-red-400"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                )}
              </div>
            </div>
            <div className="mt-0.5 text-[10px] text-slate-400">
              {s.lat.toFixed(5)}, {s.lon.toFixed(5)}
              {s.elevation_m !== null ? ` • ${s.elevation_m.toFixed(1)} m` : ""}
              {s.group_name ? ` • ${s.group_name}` : ""}
            </div>
          </div>
        ))}
        {filtered.length === 0 && (
          <div className="py-4 text-center text-slate-500">
            {!auth.authenticated ? "Nenhum site público disponível ainda." : "Nenhum site encontrado."}
          </div>
        )}
      </div>

      {auth.isAdmin && (
      <MeshMonitorModal
        open={mmOpen}
        onClose={() => setMmOpen(false)}
        onSynced={async () => {
          await onRefreshSites();
          await refreshMmLinks();
        }}
      />
      )}
    </div>
  );
}
