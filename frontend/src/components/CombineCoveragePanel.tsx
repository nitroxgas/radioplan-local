import { useEffect, useMemo, useState } from "react";
import { Layers, Download, Printer, Trash2, CheckSquare, Square, AlertTriangle, Pencil, FileText, X, Copy, Users } from "lucide-react";
import type maplibregl from "maplibre-gl";
import { composeMapPng, downloadBlob, downloadDataUrl } from "../lib/mapExport";
import { api } from "../lib/api";
import type { AuthCapabilities, CombinedCoverageMode, CombinedCoverageRecord, CoverageRecord, PopulationResult } from "../types";
import { VisibilityControl } from "./VisibilityControl";

type BandFilter = "all" | "vhf" | "uhf" | "915" | "2400" | "custom";

interface CombineCoveragePanelProps {
  auth: AuthCapabilities;
  coverages: CoverageRecord[];
  combinedList: CombinedCoverageRecord[];
  activeCombined: CombinedCoverageRecord | null;
  combinedMode: CombinedCoverageMode;
  opacity: number;
  showWeak: boolean;
  showStrong: boolean;
  onSelectCombined: (c: CombinedCoverageRecord | null) => void;
  onModeChange: (m: CombinedCoverageMode) => void;
  onOpacityChange: (v: number) => void;
  onToggleWeak: (v: boolean) => void;
  onToggleStrong: (v: boolean) => void;
  onRefreshCombined: () => Promise<void>;
  onPrintCombined: (c: CombinedCoverageRecord, mode: CombinedCoverageMode) => void;
  getMap?: () => maplibregl.Map | null;
}

const BAND_CHIPS: Array<{ id: BandFilter; label: string; min?: number; max?: number }> = [
  { id: "all", label: "Todas" },
  { id: "vhf", label: "VHF", min: 30, max: 300 },
  { id: "uhf", label: "UHF", min: 300, max: 520 },
  { id: "915", label: "915 MHz", min: 900, max: 930 },
  { id: "2400", label: "2.4 GHz", min: 2400, max: 2500 },
];

export function CombineCoveragePanel(props: CombineCoveragePanelProps) {
  const {
    auth,
    coverages,
    combinedList,
    activeCombined,
    combinedMode,
    opacity,
    showWeak,
    showStrong,
    onSelectCombined,
    onModeChange,
    onOpacityChange,
    onToggleWeak,
    onToggleStrong,
    onRefreshCombined,
    onPrintCombined,
    getMap,
  } = props;

  const [query, setQuery] = useState("");
  const [band, setBand] = useState<BandFilter>("all");
  const [minFreq, setMinFreq] = useState("");
  const [maxFreq, setMaxFreq] = useState("");
  const [selectedIds, setSelectedIds] = useState<number[]>([]);
  const [combName, setCombName] = useState("");
  const [combining, setCombining] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [editingCombinedId, setEditingCombinedId] = useState<number | null>(null);
  const [editingCombinedName, setEditingCombinedName] = useState<string>("");
  const [exporting, setExporting] = useState<string | null>(null);
  const [population, setPopulation] = useState<PopulationResult | null>(null);
  const [popBusy, setPopBusy] = useState(false);
  const [popErr, setPopErr] = useState<string | null>(null);

  const filteredCoverages = useMemo(() => {
    const q = query.trim().toLowerCase();
    const chip = BAND_CHIPS.find((b) => b.id === band);
    const minF = band === "custom" ? parseFloat(minFreq) : chip?.min;
    const maxF = band === "custom" ? parseFloat(maxFreq) : chip?.max;
    return coverages.filter((c) => {
      if (q && !c.name.toLowerCase().includes(q) && !c.site_name.toLowerCase().includes(q)) {
        return false;
      }
      if (minF !== undefined && Number.isFinite(minF) && c.freq_mhz < minF) return false;
      if (maxF !== undefined && Number.isFinite(maxF) && c.freq_mhz > maxF) return false;
      return true;
    });
  }, [coverages, query, band, minFreq, maxFreq]);

  function toggleId(id: number) {
    setSelectedIds((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  }

  function selectFiltered() {
    const ids = filteredCoverages.map((c) => c.id);
    setSelectedIds((prev) => Array.from(new Set([...prev, ...ids])).slice(0, 20));
  }

  function clearSelection() {
    setSelectedIds([]);
  }

  useEffect(() => {
    let alive = true;
    setPopulation(null);
    setPopErr(null);
    if (!activeCombined) return;
    api.getCombinedPopulation(activeCombined.id)
      .then((res) => { if (alive && res.calculated) setPopulation(res.population); })
      .catch(() => {});
    return () => { alive = false; };
  }, [activeCombined?.id]);

  async function handleComputeCombinedPopulation() {
    if (!activeCombined) return;
    setPopBusy(true);
    setPopErr(null);
    try {
      const res = await api.computeCombinedPopulation(activeCombined.id, combinedMode);
      setPopulation(res.population);
    } catch (e) {
      setPopErr(e instanceof Error ? e.message : "Erro ao calcular população coberta");
    } finally {
      setPopBusy(false);
    }
  }

  function handleStartEditCombined(c: CombinedCoverageRecord) {
    setEditingCombinedId(c.id);
    setEditingCombinedName(c.name);
    setCombName(c.name);
    setSelectedIds(c.coverage_ids.slice());
    onModeChange(c.mode);
    onSelectCombined(c);
  }

  function handleCancelEditCombined() {
    setEditingCombinedId(null);
    setEditingCombinedName("");
  }

  async function handleCombine(asNew = false) {
    setErr(null);
    if (selectedIds.length < 2) {
      setErr("Selecione pelo menos 2 coberturas para combinar.");
      return;
    }
    setCombining(true);
    try {
      const isUpdate = editingCombinedId !== null && !asNew;
      const body = {
        coverage_ids: selectedIds,
        name: (asNew ? `${combName.trim() || "Combinação"} (cópia)` : combName.trim()) || undefined,
        mode: combinedMode,
        opacity,
      };
      const saved = isUpdate
        ? await api.updateCombinedCoverage(editingCombinedId, body)
        : await api.combineCoverages(body);
      await onRefreshCombined();
      onSelectCombined(saved);
      if (isUpdate) {
        setEditingCombinedName(saved.name);
      } else {
        setEditingCombinedId(null);
        setEditingCombinedName("");
        setCombName("");
      }
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Erro ao combinar coberturas");
    } finally {
      setCombining(false);
    }
  }

  async function buildCombinedMapPng(comb: CombinedCoverageRecord): Promise<string> {
    const legend =
      combinedMode === "overlap"
        ? [
            { color: "#3b82f6", label: "1 estação" },
            { color: "#facc15", label: "2 estações" },
            { color: "#ef4444", label: "3+ estações" },
          ]
        : [
            { color: comb.weak_color || "#ffff00", label: `Fraco (${comb.area_weak_km2.toFixed(1)} km²)` },
            { color: comb.strong_color || "#00ff00", label: `Forte (${comb.area_strong_km2.toFixed(1)} km²)` },
          ];
    return composeMapPng({
      map: getMap?.() ?? null,
      title: comb.name,
      subtitle: `${comb.sources.length} estações · Total ${comb.area_total_km2.toFixed(1)} km² · Sobreposição 2+ ${comb.area_overlap_2plus_km2.toFixed(1)} km²`,
      legend,
      markers: comb.sources.map((s) => ({
        lat: s.lat,
        lon: s.lon,
        label: s.site_name || s.name,
        color: "#dc2626",
      })),
      fallbackOverlayUrl: `/api/coverages/combined/${comb.id}/overlay.png?mode=${combinedMode}&show_weak=${showWeak}&show_strong=${showStrong}`,
      bounds: comb.bounds,
    });
  }

  async function handleExportPngWithMap(comb: CombinedCoverageRecord) {
    setExporting("png");
    try {
      const dataUrl = await buildCombinedMapPng(comb);
      downloadDataUrl(dataUrl, `combinacao_${comb.id}_${combinedMode}_mapa.png`);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Erro ao exportar PNG com mapa");
    } finally {
      setExporting(null);
    }
  }

  async function handleExportPdf(comb: CombinedCoverageRecord) {
    setExporting("pdf");
    try {
      let mapB64: string | null = null;
      try {
        mapB64 = await buildCombinedMapPng(comb);
      } catch {
        mapB64 = null;
      }
      const blob = await api.exportCombinedPdf(comb.id, combinedMode, mapB64, !auth.authenticated);
      downloadBlob(blob, `combinacao_${comb.id}_${combinedMode}.pdf`);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Erro ao exportar PDF");
    } finally {
      setExporting(null);
    }
  }

  const kmzUrl = activeCombined
    ? "/api/coverages/combined/" + activeCombined.id + "/export.kmz?mode=" + combinedMode + "&show_weak=" + showWeak + "&show_strong=" + showStrong
    : "";

  return (
    <div className="flex flex-col gap-3">
      <div className="rounded-lg border border-slate-800 bg-slate-900/70 p-2.5">
        <div className="mb-1.5 font-semibold text-slate-200">
          Selecionar Coberturas ({selectedIds.length} selecionadas)
        </div>
        <input
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Filtrar por nome ou site..."
          className="mb-2 w-full rounded border border-slate-700 bg-slate-950 px-2 py-1 text-xs text-slate-100"
        />
        <div className="mb-2 flex flex-wrap gap-1">
          {BAND_CHIPS.map((b) => (
            <button
              key={b.id}
              type="button"
              onClick={() => setBand(b.id)}
              className={"rounded-full px-2 py-0.5 text-[10px] font-medium " + (band === b.id ? "bg-sky-600 text-white" : "border border-slate-700 bg-slate-950 text-slate-300 hover:border-slate-500")}
            >
              {b.label}
            </button>
          ))}
          <button
            type="button"
            onClick={() => setBand("custom")}
            className={"rounded-full px-2 py-0.5 text-[10px] font-medium " + (band === "custom" ? "bg-sky-600 text-white" : "border border-slate-700 bg-slate-950 text-slate-300 hover:border-slate-500")}
          >
            Mín–Máx MHz
          </button>
        </div>

        {band === "custom" && (
          <div className="mb-2 grid grid-cols-2 gap-1.5">
            <input
              type="number"
              step="any"
              value={minFreq}
              onChange={(e) => setMinFreq(e.target.value)}
              placeholder="Mín MHz"
              className="rounded border border-slate-700 bg-slate-950 px-2 py-1 text-[11px] text-slate-100"
            />
            <input
              type="number"
              step="any"
              value={maxFreq}
              onChange={(e) => setMaxFreq(e.target.value)}
              placeholder="Máx MHz"
              className="rounded border border-slate-700 bg-slate-950 px-2 py-1 text-[11px] text-slate-100"
            />
          </div>
        )}

        <div className="mb-2 flex items-center justify-between text-[11px]">
          <button type="button" onClick={selectFiltered} className="text-sky-400 hover:underline">
            Selecionar filtradas ({filteredCoverages.length})
          </button>
          <button type="button" onClick={clearSelection} className="text-slate-400 hover:text-slate-200">
            Limpar seleção
          </button>
        </div>

        <div className="max-h-40 space-y-1 overflow-y-auto pr-0.5">
          {filteredCoverages.length === 0 ? (
            <div className="py-2 text-center text-[11px] text-slate-500">
              Nenhuma cobertura corresponde ao filtro.
            </div>
          ) : (
            filteredCoverages.map((c) => {
              const checked = selectedIds.includes(c.id);
              return (
                <button
                  key={c.id}
                  type="button"
                  onClick={() => toggleId(c.id)}
                  className={"flex w-full items-center gap-2 rounded border px-2 py-1 text-left " + (checked ? "border-sky-500 bg-sky-950/40" : "border-slate-800 bg-slate-950/70 hover:border-slate-700")}
                >
                  {checked ? (
                    <CheckSquare className="h-3.5 w-3.5 shrink-0 text-sky-400" />
                  ) : (
                    <Square className="h-3.5 w-3.5 shrink-0 text-slate-500" />
                  )}
                  <div className="min-w-0 flex-1">
                    <div className="truncate font-medium text-slate-100">{c.name}</div>
                    <div className="text-[10px] text-slate-400">
                      {c.site_name || "Site"} • {c.freq_mhz} MHz • {c.total_area_km2.toFixed(1)} km²
                    </div>
                  </div>
                </button>
              );
            })
          )}
        </div>

        <input
          value={combName}
          onChange={(e) => setCombName(e.target.value)}
          placeholder="Nome da combinação (opcional)"
          className="mt-2 w-full rounded border border-slate-700 bg-slate-950 px-2 py-1 text-xs text-slate-100"
        />

{editingCombinedId !== null && (
          <div className="mt-2 flex items-center justify-between rounded border border-amber-500/50 bg-amber-950/40 px-2 py-1 text-[11px] text-amber-200">
            <span className="truncate font-medium">Editando combinação: {editingCombinedName}</span>
            <button
              type="button"
              onClick={handleCancelEditCombined}
              className="flex items-center gap-0.5 rounded px-1.5 py-0.5 text-[10px] text-amber-200 hover:bg-amber-900/60"
            >
              <X className="h-3 w-3" /> Cancelar
            </button>
          </div>
        )}
        <div className="mt-2 flex flex-wrap gap-1.5">
          <button
            type="button"
            disabled={!auth.authenticated || selectedIds.length < 2 || combining}
            onClick={() => void handleCombine(false)}
            className="flex flex-1 items-center justify-center gap-1.5 rounded bg-sky-600 px-2 py-1.5 text-xs font-medium text-white hover:bg-sky-500 disabled:opacity-40"
          >
            <Layers className="h-3.5 w-3.5" />
            {combining
              ? "Combinando..."
              : editingCombinedId !== null
                ? "Atualizar combinação (" + selectedIds.length + ")"
                : "Combinar selecionadas (" + selectedIds.length + ")"}
          </button>
          {editingCombinedId !== null && (
            <button
              type="button"
              disabled={selectedIds.length < 2 || combining}
              onClick={() => void handleCombine(true)}
              className="flex items-center justify-center gap-1 rounded border border-slate-700 bg-slate-800 px-2 py-1.5 text-xs text-slate-200 hover:bg-slate-700 disabled:opacity-40"
            >
              <Copy className="h-3.5 w-3.5" /> Salvar como nova combinação
            </button>
          )}
        </div>

        {err && <div className="mt-1.5 text-[11px] text-red-400">{err}</div>}
      </div>

      {activeCombined && (
        <div className="rounded-lg border border-sky-800/70 bg-slate-900/90 p-2.5">
          <div className="mb-1.5 flex items-center justify-between gap-2">
            <span className="truncate font-semibold text-sky-300">{activeCombined.name}</span>
            <span className="shrink-0 text-[10px] text-slate-400">
              {activeCombined.sources.length} estações
            </span>
          </div>

          <div className="mb-2 grid grid-cols-2 gap-1 rounded-md border border-slate-800 bg-slate-950 p-0.5 text-[11px]">
            <button
              type="button"
              onClick={() => onModeChange("best_signal")}
              className={"rounded py-1 font-medium " + (combinedMode === "best_signal" ? "bg-sky-600 text-white" : "text-slate-400 hover:text-slate-200")}
            >
              Melhor Sinal
            </button>
            <button
              type="button"
              onClick={() => onModeChange("overlap")}
              className={"rounded py-1 font-medium " + (combinedMode === "overlap" ? "bg-purple-600 text-white" : "text-slate-400 hover:text-slate-200")}
            >
              Redundância (Sobreposição)
            </button>
          </div>

          <label className="mb-2 flex items-center justify-between gap-2 text-[11px] text-slate-300">
            <span>Opacidade ({Math.round(opacity * 100)}%)</span>
            <input
              type="range"
              min={0.1}
              max={1}
              step={0.05}
              value={opacity}
              onChange={(e) => onOpacityChange(parseFloat(e.target.value))}
              className="w-36"
            />
          </label>

          {combinedMode === "best_signal" ? (
            <div className="mb-2 flex items-center gap-4 text-[11px]">
              <label className="flex items-center gap-1.5">
                <input type="checkbox" checked={showWeak} onChange={(e) => onToggleWeak(e.target.checked)} />
                <span className="inline-block h-2.5 w-2.5 rounded-sm bg-yellow-400" /> Fraco
              </label>
              <label className="flex items-center gap-1.5">
                <input type="checkbox" checked={showStrong} onChange={(e) => onToggleStrong(e.target.checked)} />
                <span className="inline-block h-2.5 w-2.5 rounded-sm bg-green-500" /> Forte
              </label>
            </div>
          ) : (
            <div className="mb-2 flex flex-wrap items-center gap-3 rounded border border-slate-800 bg-slate-950/70 px-2 py-1.5 text-[11px]">
              <span className="flex items-center gap-1">
                <span className="inline-block h-2.5 w-2.5 rounded-sm" style={{ background: "#38bdf8" }} />
                1 estação
              </span>
              <span className="flex items-center gap-1">
                <span className="inline-block h-2.5 w-2.5 rounded-sm" style={{ background: "#a855f7" }} />
                2 estações
              </span>
              <span className="flex items-center gap-1">
                <span className="inline-block h-2.5 w-2.5 rounded-sm" style={{ background: "#f97316" }} />
                3+ estações
              </span>
            </div>
          )}

          <div className="mb-2 grid grid-cols-2 gap-1.5 text-[11px]">
            <div className="rounded border border-slate-800 bg-slate-950/70 p-1.5">
              <div className="text-[10px] text-slate-400">Área Total</div>
              <div className="font-semibold text-slate-100">{activeCombined.area_total_km2.toFixed(2)} km²</div>
            </div>
            <div className="rounded border border-slate-800 bg-slate-950/70 p-1.5">
              <div className="text-[10px] text-slate-400">Forte / Fraco</div>
              <div className="font-semibold text-slate-100">
                {activeCombined.area_strong_km2.toFixed(1)} / {activeCombined.area_weak_km2.toFixed(1)} km²
              </div>
            </div>
            <div className="rounded border border-slate-800 bg-slate-950/70 p-1.5">
              <div className="text-[10px] text-slate-400">Sobreposição ≥2 est.</div>
              <div className="font-semibold text-purple-300">
                {activeCombined.area_overlap_2plus_km2.toFixed(2)} km²
              </div>
            </div>
            <div className="rounded border border-slate-800 bg-slate-950/70 p-1.5">
              <div className="text-[10px] text-slate-400">Ganho vs maior indiv.</div>
              <div className="font-semibold text-emerald-400">
                +{activeCombined.gain_km2.toFixed(2)} km²
              </div>
            </div>
          </div>

          {activeCombined.warnings.length > 0 && (
            <div className="mb-2 space-y-1 rounded border border-amber-700/60 bg-amber-950/40 p-2 text-[10px] text-amber-200">
              {activeCombined.warnings.map((w, idx) => (
                <div key={idx} className="flex items-start gap-1">
                  <AlertTriangle className="mt-0.5 h-3 w-3 shrink-0 text-amber-400" />
                  <span>{w}</span>
                </div>
              ))}
            </div>
          )}

          <div className="flex flex-wrap gap-1.5">
            <button
              type="button"
              disabled={exporting !== null}
              onClick={() => void handleExportPngWithMap(activeCombined)}
              className="inline-flex items-center gap-1 rounded bg-sky-700 px-2 py-1 text-[11px] font-medium text-white hover:bg-sky-600 disabled:opacity-40"
            >
              <Download className="h-3 w-3" /> {exporting === "png" ? "PNG..." : "Baixar PNG (com mapa)"}
            </button>
            <button
              type="button"
              disabled={exporting !== null}
              onClick={() => void handleExportPdf(activeCombined)}
              className="inline-flex items-center gap-1 rounded bg-emerald-800 px-2 py-1 text-[11px] font-medium text-white hover:bg-emerald-700 disabled:opacity-40"
            >
              <FileText className="h-3 w-3" /> {exporting === "pdf" ? "PDF..." : "Baixar PDF"}
            </button>
            <a
              href={kmzUrl}
              download={"combinacao_" + activeCombined.id + "_" + combinedMode + ".kmz"}
              className="inline-flex items-center gap-1 rounded border border-slate-700 bg-slate-800 px-2 py-1 text-[11px] text-slate-200 hover:bg-slate-700"
            >
              <Download className="h-3 w-3" /> Baixar KMZ
            </a>
            <button
              type="button"
              onClick={() => onPrintCombined(activeCombined, combinedMode)}
              className="inline-flex items-center gap-1 rounded border border-slate-700 bg-slate-800 px-2 py-1 text-[11px] text-slate-200 hover:bg-slate-700"
            >
              <Printer className="h-3 w-3" /> Imprimir Relatório
            </button>
          </div>

          <div className="mt-2 rounded border border-slate-800 bg-slate-950/70 p-2 text-[11px]">
            <div className="flex items-center justify-between gap-2">
              <span className="font-medium text-slate-200">População coberta (sem dupla contagem)</span>
              {auth.authenticated && activeCombined.can_write !== false && (
                <button
                  type="button"
                  disabled={popBusy}
                  onClick={() => void handleComputeCombinedPopulation()}
                  className="inline-flex items-center gap-1 rounded bg-indigo-700 px-2 py-0.5 text-[11px] font-medium text-white hover:bg-indigo-600 disabled:opacity-40"
                >
                  <Users className="h-3 w-3" /> {popBusy ? "Calculando..." : "Calcular população coberta"}
                </button>
              )}
            </div>
            {popBusy && (
              <div className="mt-1 text-[10px] text-sky-300">
                Baixando/lendo dados regionais do país (WorldPop 2020 constrained, ~48 MB BRA na 1ª vez)...
              </div>
            )}
            {popErr && <div className="mt-1 text-[10px] text-amber-300">{popErr}</div>}
            {population && (
              <div className="mt-1.5 space-y-0.5">
                <div className="grid grid-cols-3 gap-1 text-[11px] text-slate-100">
                  <div>Forte: <b>{population.population_strong.toLocaleString("pt-BR")}</b></div>
                  <div>Fraco: <b>{population.population_weak.toLocaleString("pt-BR")}</b></div>
                  <div>Total: <b>{population.population_total.toLocaleString("pt-BR")}</b></div>
                </div>
                {population.population_redundant !== undefined && (
                  <div className="text-[10px] text-sky-300">
                    Redundância (≥ 2 est.): <b>{population.population_redundant.toLocaleString("pt-BR")}</b> hab.
                  </div>
                )}
                <div className="text-[10px] text-slate-400">
                  Fonte: {population.source} · {population.from_cache ? "Lendo do cache local" : "Baixado para o cache regional"}
                  {population.estimated_countries.length > 0 ? ` · País estimado: ${population.estimated_countries.join(", ")}` : ""}
                </div>
              </div>
            )}
          </div>
        </div>
      )}

      <div className="rounded-lg border border-slate-800 bg-slate-900/60 p-2.5">
        <div className="mb-1.5 font-semibold text-slate-300">
          Combinações Salvas ({combinedList.length})
        </div>
        {combinedList.length === 0 ? (
          <div className="py-1 text-[11px] text-slate-500">Nenhuma combinação salva ainda.</div>
        ) : (
          <div className="flex flex-col gap-1">
            {combinedList.map((c) => (
              <div
                key={c.id}
                onClick={() => onSelectCombined(c)}
                className={"flex cursor-pointer items-center justify-between rounded border px-2 py-1.5 " + (activeCombined?.id === c.id ? "border-sky-500 bg-sky-950/40" : "border-slate-800 bg-slate-950/70 hover:border-slate-700")}
              >
                <div className="min-w-0 flex-1">
                  <div className="truncate font-medium text-slate-100">{c.name}</div>
                  <div className="text-[10px] text-slate-400">
                    {c.sources.length} est. • {c.area_total_km2.toFixed(1)} km² • +{c.gain_km2.toFixed(1)} km²
                  </div>
                </div>
                <div className="flex items-center gap-0.5">
                  <VisibilityControl
                    auth={auth}
                    isPublic={c.is_public}
                    onToggle={async (nextPub) => {
                      await api.patchCombinedCoverage(c.id, { is_public: nextPub });
                      await onRefreshCombined();
                    }}
                    onError={(m) => setErr(m)}
                  />
                  {auth.authenticated && c.can_write !== false && (
                    <>
                      <button
                        type="button"
                        title="Editar combinação"
                        onClick={(e) => {
                          e.stopPropagation();
                          handleStartEditCombined(c);
                        }}
                        className="rounded p-1 text-slate-400 hover:text-sky-400"
                      >
                        <Pencil className="h-3.5 w-3.5" />
                      </button>
                      <button
                        type="button"
                        title="Excluir combinação"
                        onClick={async (e) => {
                          e.stopPropagation();
                          await api.deleteCombinedCoverage(c.id);
                          if (editingCombinedId === c.id) handleCancelEditCombined();
                          if (activeCombined?.id === c.id) onSelectCombined(null);
                          await onRefreshCombined();
                        }}
                        className="rounded p-1 text-slate-400 hover:text-red-400"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </>
                  )}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
