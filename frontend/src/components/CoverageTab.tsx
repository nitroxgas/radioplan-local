import { useEffect, useState } from "react";
import { Play, XCircle, Trash2, Download, Printer, Crosshair, ArrowRight, Pencil, FileText, X, Copy, Check, Users, HardDrive } from "lucide-react";
import type maplibregl from "maplibre-gl";
import { composeMapPng, downloadBlob, downloadDataUrl } from "../lib/mapExport";
import { api } from "../lib/api";
import { sortSitesAlpha } from "../lib/siteSort";
import { dbmToUv, dbmToWatts, formatJobStatus, formatNum, formatWatts, uvToDbm, wattsToDbm } from "../lib/rfUnits";
import { CombineCoveragePanel } from "./CombineCoveragePanel";
import { AntennaPolar2D } from "./AntennaPolar2D";
import { VisibilityControl } from "./VisibilityControl";
import { CANONICAL_RESOLUTIONS, RESOLUTION_LABELS, clampResolution, isResolutionAllowed } from "../lib/authHelpers";
import type {
  AntennaRecord,
  AuthCapabilities,
  ResolutionKey,
  BuiltinAntennaRecord,
  CombinedCoverageMode,
  CombinedCoverageRecord,
  CoverageJobStatus,
  CoverageRecord,
  CoverageSample,
  PopulationResult,
  PresetRecord,
  RegionalCacheStatus,
  SiteRecord,
} from "../types";

interface CoverageTabProps {
  auth: AuthCapabilities;
  sites: SiteRecord[];
  presets: PresetRecord[];
  coverages: CoverageRecord[];
  antennas: AntennaRecord[];
  builtinAntennas: BuiltinAntennaRecord[];
  activeCoverage: CoverageRecord | null;
  combinedList: CombinedCoverageRecord[];
  activeCombined: CombinedCoverageRecord | null;
  combinedMode: CombinedCoverageMode;
  subTab: "individual" | "combine";
  opacity: number;
  showWeak: boolean;
  showStrong: boolean;
  pickMode: "none" | "create-site" | "sample-coverage";
  lastSample: { lat: number; lon: number; sample: CoverageSample } | null;
  onSubTabChange: (t: "individual" | "combine") => void;
  onSelectCoverage: (cov: CoverageRecord | null) => void;
  onSelectCombined: (c: CombinedCoverageRecord | null) => void;
  onCombinedModeChange: (m: CombinedCoverageMode) => void;
  onOpacityChange: (v: number) => void;
  onToggleWeak: (v: boolean) => void;
  onToggleStrong: (v: boolean) => void;
  onToggleSampleMode: () => void;
  onRefreshCoverages: () => Promise<void>;
  onRefreshCombined: () => Promise<void>;
  onOpenLinkToPoint: (cov: CoverageRecord, lat: number, lon: number) => void;
  onPrintReport: (cov: CoverageRecord) => void;
  onPrintCombined: (comb: CombinedCoverageRecord, mode: CombinedCoverageMode) => void;
  getMap?: () => maplibregl.Map | null;
}

export function CoverageTab({
  auth,
  sites,
  presets,
  coverages,
  antennas,
  builtinAntennas,
  activeCoverage,
  combinedList,
  activeCombined,
  combinedMode,
  subTab,
  opacity,
  showWeak,
  showStrong,
  pickMode,
  lastSample,
  onSubTabChange,
  onSelectCoverage,
  onSelectCombined,
  onCombinedModeChange,
  onOpacityChange,
  onToggleWeak,
  onToggleStrong,
  onToggleSampleMode,
  onRefreshCoverages,
  onRefreshCombined,
  onOpenLinkToPoint,
  onPrintReport,
  onPrintCombined,
  getMap,
}: CoverageTabProps) {
  const [name, setName] = useState("Cobertura Local");
  const [siteId, setSiteId] = useState<string>("");
  const [freqMhz, setFreqMhz] = useState("919.875");

  // Fonte única em dBm (F5)
  const [txPowerDbm, setTxPowerDbm] = useState<number>(wattsToDbm(1.0));
  const [txPowerDbmText, setTxPowerDbmText] = useState<string>(formatNum(wattsToDbm(1.0), 2));
  const [txPowerWText, setTxPowerWText] = useState<string>("1");

  const [weakDbm, setWeakDbm] = useState<number>(-117.46);
  const [weakDbmText, setWeakDbmText] = useState<string>("-117.46");
  const [weakUvText, setWeakUvText] = useState<string>(formatNum(dbmToUv(-117.46), 3));
  const [strongMarginDb, setStrongMarginDb] = useState("10");

  const [txHeight, setTxHeight] = useState("12");
  const [mobileHeight, setMobileHeight] = useState("3");
  const [txGain, setTxGain] = useState("12");
  const [rxGain, setRxGain] = useState("3");
  const [antennaType, setAntennaType] = useState<"Omni" | "Ellipse" | "Cardio" | "Yagi">("Omni");
  const [customAntennaId, setCustomAntennaId] = useState<number | null>(null);
  const [azimuth, setAzimuth] = useState("0");
  const [tiltDeg, setTiltDeg] = useState("0");
  const [beamwidth, setBeamwidth] = useState("");
  const [frontToBack, setFrontToBack] = useState("");
  const [weakColor, setWeakColor] = useState("#ffff00");
  const [strongColor, setStrongColor] = useState("#00ff00");
  const [maxRangeKm, setMaxRangeKm] = useState("15");
  const [resolution, setResolution] = useState<ResolutionKey>("rapida");

  useEffect(() => {
    setResolution((cur) => clampResolution(cur, auth.maxUserResolution));
  }, [auth.maxUserResolution]);
  const [editingCoverageId, setEditingCoverageId] = useState<number | null>(null);
  const [editingCoverageName, setEditingCoverageName] = useState<string>("");
  const [exporting, setExporting] = useState<string | null>(null);
  const [clutterEnabled, setClutterEnabled] = useState(false);
  const [population, setPopulation] = useState<PopulationResult | null>(null);
  const [popBusy, setPopBusy] = useState(false);
  const [popErr, setPopErr] = useState<string | null>(null);
  const [cacheStatus, setCacheStatus] = useState<RegionalCacheStatus | null>(null);
  const [cacheBusy, setCacheBusy] = useState(false);

  const [job, setJob] = useState<CoverageJobStatus | null>(null);
  const [formErr, setFormErr] = useState<string | null>(null);

  function onEditPowerW(raw: string) {
    setTxPowerWText(raw);
    const v = Number(raw.replace(",", "."));
    if (Number.isFinite(v) && v > 0) {
      const dbm = wattsToDbm(v);
      setTxPowerDbm(dbm);
      setTxPowerDbmText(formatNum(dbm, 2));
    }
  }

  function onEditPowerDbm(raw: string) {
    setTxPowerDbmText(raw);
    const v = Number(raw.replace(",", "."));
    if (Number.isFinite(v)) {
      setTxPowerDbm(v);
      setTxPowerWText(formatWatts(dbmToWatts(v)));
    }
  }

  function onEditWeakDbm(raw: string) {
    setWeakDbmText(raw);
    const v = Number(raw.replace(",", "."));
    if (Number.isFinite(v)) {
      setWeakDbm(v);
      setWeakUvText(formatNum(dbmToUv(v), 3));
    }
  }

  function onEditWeakUv(raw: string) {
    setWeakUvText(raw);
    const v = Number(raw.replace(",", "."));
    if (Number.isFinite(v) && v > 0) {
      const dbm = uvToDbm(v);
      setWeakDbm(dbm);
      setWeakDbmText(formatNum(dbm, 2));
    }
  }

  function applyPreset(p: PresetRecord) {
    setFreqMhz(String(p.freq_mhz));
    const dbm = wattsToDbm(p.tx_power_w);
    setTxPowerDbm(dbm);
    setTxPowerDbmText(formatNum(dbm, 2));
    setTxPowerWText(formatWatts(p.tx_power_w));
    setTxGain(String(p.tx_antenna_gain_dbi));
    setRxGain(String(p.rx_antenna_gain_dbi));
    setWeakDbm(p.rx_sensitivity_dbm);
    setWeakDbmText(formatNum(p.rx_sensitivity_dbm, 2));
    setWeakUvText(formatNum(dbmToUv(p.rx_sensitivity_dbm), 3));
    setAntennaType(p.antenna_type);
  }

  function handleStartEditCoverage(c: CoverageRecord) {
    const p = (c.params || {}) as Record<string, unknown>;
    setEditingCoverageId(c.id);
    setEditingCoverageName(c.name);
    setName(c.name);
    if (c.site_id) setSiteId(String(c.site_id));
    setFreqMhz(String(c.freq_mhz));
    const pw = Number(p.tx_power_w ?? 1.0);
    if (Number.isFinite(pw) && pw > 0) {
      const dbm = wattsToDbm(pw);
      setTxPowerDbm(dbm);
      setTxPowerDbmText(formatNum(dbm, 2));
      setTxPowerWText(formatWatts(pw));
    }
    setWeakDbm(c.weak_threshold_dbm);
    setWeakDbmText(formatNum(c.weak_threshold_dbm, 2));
    setWeakUvText(formatNum(dbmToUv(c.weak_threshold_dbm), 3));
    setStrongMarginDb(formatNum(Math.max(1, c.strong_threshold_dbm - c.weak_threshold_dbm), 1));
    setTxHeight(String(c.antenna_height_m ?? 12));
    setMobileHeight(String(c.mobile_height_m ?? 3));
    if (p.tx_antenna_gain_dbi !== undefined) setTxGain(String(p.tx_antenna_gain_dbi));
    if (p.rx_antenna_gain_dbi !== undefined) setRxGain(String(p.rx_antenna_gain_dbi));
    if (p.antenna_type && ["Omni", "Ellipse", "Cardio", "Yagi"].includes(String(p.antenna_type))) {
      setAntennaType(String(p.antenna_type) as "Omni" | "Ellipse" | "Cardio" | "Yagi");
    }
    setCustomAntennaId(c.antenna_id ?? (p.antenna_id as number | null | undefined) ?? null);
    setAzimuth(String(p.antenna_azimuth_deg ?? 0));
    setTiltDeg(String(c.tilt_deg ?? p.tilt_deg ?? 0));
    setBeamwidth(p.h_beamwidth_deg ? String(p.h_beamwidth_deg) : "");
    setFrontToBack(p.front_to_back_db ? String(p.front_to_back_db) : "");
    if (p.weak_color) setWeakColor(String(p.weak_color));
    if (p.strong_color) setStrongColor(String(p.strong_color));
    setMaxRangeKm(String(c.max_range_km ?? 15));
    setResolution(c.resolution || "rapida");
    setClutterEnabled(Boolean(p.clutter_enabled));
    onSelectCoverage(c);
  }

  function handleCancelEditCoverage() {
    setEditingCoverageId(null);
    setEditingCoverageName("");
  }

  async function handleRenameCoverage() {
    if (editingCoverageId === null || !name.trim()) return;
    setFormErr(null);
    try {
      const updated = await api.patchCoverage(editingCoverageId, { name: name.trim() });
      setEditingCoverageName(updated.name);
      await onRefreshCoverages();
      onSelectCoverage(updated);
    } catch (err) {
      setFormErr(err instanceof Error ? err.message : "Erro ao renomear cobertura");
    }
  }

  async function handleStartJob(asCopy = false) {
    setFormErr(null);
    const s = sites.find((x) => String(x.id) === siteId);
    if (!s) {
      setFormErr("Selecione um site central.");
      return;
    }
    const margin = Number(strongMarginDb.replace(",", "."));
    if (!Number.isFinite(margin) || margin <= 0) {
      setFormErr("Margem Forte deve ser > 0 dB.");
      return;
    }
    const isReplace = editingCoverageId !== null && !asCopy;
    const finalName = asCopy
      ? `${name.trim() || `Cobertura ${s.name}`} (cópia)`
      : name.trim() || `Cobertura ${s.name}`;
    try {
      const started = await api.startCoverageJob({
        name: finalName,
        site_id: s.id,
        site_name: s.name,
        antenna_height_m: Number(txHeight.replace(",", ".")) || 12,
        mobile_height_m: Number(mobileHeight.replace(",", ".")) || 3,
        freq_mhz: Number(freqMhz.replace(",", ".")) || 919.875,
        tx_power_w: dbmToWatts(txPowerDbm),
        tx_antenna_gain_dbi: Number(txGain.replace(",", ".")) || 12,
        rx_antenna_gain_dbi: Number(rxGain.replace(",", ".")) || 3,
        weak_threshold_dbm: weakDbm,
        strong_threshold_dbm: weakDbm + margin,
        antenna_type: antennaType,
        antenna_id: customAntennaId,
        tilt_deg: Number(tiltDeg.replace(",", ".")) || 0,
        antenna_azimuth_deg: Number(azimuth.replace(",", ".")) || 0,
        h_beamwidth_deg: beamwidth ? Number(beamwidth.replace(",", ".")) : null,
        front_to_back_db: frontToBack ? Number(frontToBack.replace(",", ".")) : null,
        max_range_km: Number(maxRangeKm.replace(",", ".")) || 15,
        resolution,
        weak_color: weakColor,
        strong_color: strongColor,
        opacity,
        replace_coverage_id: isReplace ? editingCoverageId : null,
        clutter_enabled: clutterEnabled,
      });
      setJob(started);
      if (asCopy) {
        setEditingCoverageId(null);
        setEditingCoverageName("");
      }
    } catch (err) {
      setFormErr(err instanceof Error ? err.message : "Erro ao iniciar cobertura");
    }
  }

  async function buildCoverageMapPng(cov: CoverageRecord): Promise<string> {
    const p = (cov.params || {}) as Record<string, unknown>;
    return composeMapPng({
      map: getMap?.() ?? null,
      title: cov.name,
      subtitle: `${cov.site_name || "TX"} · ${cov.freq_mhz} MHz · Raio ${cov.max_range_km} km · Área total ${cov.total_area_km2.toFixed(1)} km²`,
      legend: [
        { color: String(p.weak_color || "#ffff00"), label: `Fraco (${cov.weak_threshold_dbm.toFixed(1)} dBm · ${cov.weak_area_km2.toFixed(1)} km²)` },
        { color: String(p.strong_color || "#00ff00"), label: `Forte (${cov.strong_threshold_dbm.toFixed(1)} dBm · ${cov.strong_area_km2.toFixed(1)} km²)` },
      ],
      markers: [{ lat: cov.lat, lon: cov.lon, label: cov.site_name || "TX", color: "#dc2626" }],
      fallbackOverlayUrl: `/api/coverages/${cov.id}/overlay.png?show_weak=${showWeak}&show_strong=${showStrong}`,
      bounds: cov.bounds,
    });
  }

  async function handleExportPngWithMap(cov: CoverageRecord) {
    setExporting("png");
    try {
      const dataUrl = await buildCoverageMapPng(cov);
      downloadDataUrl(dataUrl, `cobertura_${cov.id}_mapa.png`);
    } catch (err) {
      setFormErr(err instanceof Error ? err.message : "Erro ao exportar PNG com mapa");
    } finally {
      setExporting(null);
    }
  }

  async function handleExportPdf(cov: CoverageRecord) {
    setExporting("pdf");
    try {
      let mapB64: string | null = null;
      try {
        mapB64 = await buildCoverageMapPng(cov);
      } catch {
        mapB64 = null;
      }
      const blob = await api.exportCoveragePdf(cov.id, mapB64, !auth.authenticated);
      downloadBlob(blob, `cobertura_${cov.id}.pdf`);
    } catch (err) {
      setFormErr(err instanceof Error ? err.message : "Erro ao exportar PDF");
    } finally {
      setExporting(null);
    }
  }

  async function refreshCacheStatus() {
    if (!auth.authenticated) return;
    try {
      setCacheStatus(await api.getRegionalCacheStatus());
    } catch {
      // ignora
    }
  }

  useEffect(() => {
    if (!auth.authenticated) {
      setCacheStatus(null);
      return;
    }
    void refreshCacheStatus();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [auth.authenticated]);

  useEffect(() => {
    let alive = true;
    setPopulation(null);
    setPopErr(null);
    if (!activeCoverage) return;
    api.getCoveragePopulation(activeCoverage.id)
      .then((res) => { if (alive && res.calculated) setPopulation(res.population); })
      .catch(() => {});
    return () => { alive = false; };
  }, [activeCoverage?.id]);

  async function handleComputeCoveragePopulation() {
    if (!activeCoverage) return;
    setPopBusy(true);
    setPopErr(null);
    try {
      const res = await api.computeCoveragePopulation(activeCoverage.id);
      setPopulation(res.population);
      void refreshCacheStatus();
    } catch (err) {
      setPopErr(err instanceof Error ? err.message : "Erro ao calcular população coberta");
    } finally {
      setPopBusy(false);
    }
  }

  async function handleClearCache(kind: "clutter" | "population") {
    const label = kind === "clutter" ? "clutter" : "população";
    if (!window.confirm(`Limpar cache regional de ${label}? (DEM, coberturas e banco não serão afetados)`)) {
      return;
    }
    setCacheBusy(true);
    try {
      const res = await api.clearRegionalCache(kind);
      setCacheStatus(res.status);
    } finally {
      setCacheBusy(false);
    }
  }

  function formatBytes(b: number): string {
    if (b >= 1024 * 1024) return `${(b / (1024 * 1024)).toFixed(1)} MB`;
    if (b >= 1024) return `${(b / 1024).toFixed(1)} KB`;
    return `${b} B`;
  }

  // Polling do job assíncrono
  useEffect(() => {
    if (!job || (job.status !== "queued" && job.status !== "running")) return;
    const id = window.setInterval(async () => {
      try {
        const st = await api.getCoverageJob(job.job_id);
        setJob(st);
        if (st.status === "completed") {
          await onRefreshCoverages();
          if (st.coverage_id) {
            const list = await api.listCoverages();
            const created = list.find((c) => c.id === st.coverage_id) ?? null;
            if (created) onSelectCoverage(created);
          }
        }
      } catch {
        // ignora erro temporário
      }
    }, 350);
    return () => window.clearInterval(id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [job?.job_id, job?.status]);

  return (
    <div className="flex flex-col gap-3 p-3 text-xs">
      <div className="grid grid-cols-2 gap-1 rounded-lg border border-slate-800 bg-slate-900 p-0.5 text-xs font-medium">
        <button
          type="button"
          onClick={() => onSubTabChange("individual")}
          className={"rounded-md py-1.5 " + (subTab === "individual" ? "bg-sky-600 text-white" : "text-slate-400 hover:text-slate-200")}
        >
          Individual
        </button>
        <button
          type="button"
          onClick={() => onSubTabChange("combine")}
          className={"rounded-md py-1.5 " + (subTab === "combine" ? "bg-sky-600 text-white" : "text-slate-400 hover:text-slate-200")}
        >
          Combinar ({coverages.length})
        </button>
      </div>

      {subTab === "combine" ? (
        <CombineCoveragePanel
          auth={auth}
          coverages={coverages}
          combinedList={combinedList}
          activeCombined={activeCombined}
          combinedMode={combinedMode}
          opacity={opacity}
          showWeak={showWeak}
          showStrong={showStrong}
          onSelectCombined={onSelectCombined}
          onModeChange={onCombinedModeChange}
          onOpacityChange={onOpacityChange}
          onToggleWeak={onToggleWeak}
          onToggleStrong={onToggleStrong}
          onRefreshCombined={onRefreshCombined}
          onPrintCombined={onPrintCombined}
          getMap={getMap}
        />
      ) : (
        <>
      {/* Formulário */}
      <div className="grid grid-cols-2 gap-2 rounded-lg border border-slate-800 bg-slate-900/70 p-2.5">
        <div className="col-span-2 flex flex-wrap gap-1">
          {presets.map((p) => (
            <button
              key={p.id}
              type="button"
              onClick={() => applyPreset(p)}
              className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] text-slate-200 hover:text-sky-300"
            >
              {p.name}
            </button>
          ))}
        </div>
        <div className="col-span-2">
          <label className="text-[10px] text-slate-400">Nome da cobertura</label>
          <input value={name} onChange={(e) => setName(e.target.value)} className="w-full rounded border border-slate-700 bg-slate-950 px-2 py-1 text-slate-100" />
        </div>
        <div className="col-span-2">
          <label className="text-[10px] text-slate-400">Site Central</label>
          <select value={siteId} onChange={(e) => setSiteId(e.target.value)} className="w-full rounded border border-slate-700 bg-slate-950 px-1.5 py-1 text-slate-100">
            <option value="">Selecione o site...</option>
            {sortSitesAlpha(sites).map((s) => (
              <option key={s.id} value={s.id}>{s.name}</option>
            ))}
          </select>
        </div>
        <div>
          <label className="text-[10px] text-slate-400">Frequência (MHz)</label>
          <input value={freqMhz} onChange={(e) => setFreqMhz(e.target.value)} className="w-full rounded border border-slate-700 bg-slate-950 px-2 py-1 text-slate-100" />
        </div>
        <div>
          <label className="text-[10px] text-slate-400">Alcance (km)</label>
          <input value={maxRangeKm} onChange={(e) => setMaxRangeKm(e.target.value)} className="w-full rounded border border-slate-700 bg-slate-950 px-2 py-1 text-slate-100" />
        </div>
        <div>
          <label className="text-[10px] text-slate-400">Potência (W)</label>
          <input value={txPowerWText} onChange={(e) => onEditPowerW(e.target.value)} className="w-full rounded border border-slate-700 bg-slate-950 px-2 py-1 text-slate-100" />
        </div>
        <div>
          <label className="text-[10px] text-slate-400">Potência (dBm)</label>
          <input value={txPowerDbmText} onChange={(e) => onEditPowerDbm(e.target.value)} className="w-full rounded border border-slate-700 bg-slate-950 px-2 py-1 text-slate-100" />
        </div>
        <div>
          <label className="text-[10px] text-slate-400">Altura TX / Móvel (m)</label>
          <div className="flex gap-1">
            <input value={txHeight} onChange={(e) => setTxHeight(e.target.value)} className="w-1/2 rounded border border-slate-700 bg-slate-950 px-1.5 py-1 text-slate-100" />
            <input value={mobileHeight} onChange={(e) => setMobileHeight(e.target.value)} className="w-1/2 rounded border border-slate-700 bg-slate-950 px-1.5 py-1 text-slate-100" />
          </div>
        </div>
        <div>
          <label className="text-[10px] text-slate-400">Ganho TX / Móvel (dBi)</label>
          <div className="flex gap-1">
            <input value={txGain} onChange={(e) => setTxGain(e.target.value)} className="w-1/2 rounded border border-slate-700 bg-slate-950 px-1.5 py-1 text-slate-100" />
            <input value={rxGain} onChange={(e) => setRxGain(e.target.value)} className="w-1/2 rounded border border-slate-700 bg-slate-950 px-1.5 py-1 text-slate-100" />
          </div>
        </div>
        <div>
          <label className="text-[10px] text-slate-400">Antena</label>
          <select
            data-testid="coverage-antenna-select"
            value={customAntennaId !== null ? "custom:" + customAntennaId : "builtin:" + antennaType}
            onChange={(e) => {
              const v = e.target.value;
              if (v.startsWith("custom:")) {
                setCustomAntennaId(Number(v.slice(7)));
              } else {
                setCustomAntennaId(null);
                setAntennaType(v.slice(8) as "Omni" | "Ellipse" | "Cardio" | "Yagi");
              }
            }}
            className="w-full rounded border border-slate-700 bg-slate-950 px-1.5 py-1 text-slate-100"
          >
            <optgroup label="Padrões embutidos">
              <option value="builtin:Omni">Omni</option>
              <option value="builtin:Ellipse">Ellipse</option>
              <option value="builtin:Cardio">Cardio</option>
              <option value="builtin:Yagi">Yagi</option>
            </optgroup>
            {antennas.length > 0 && (
              <optgroup label="Minhas antenas (.ant)">
                {antennas.map((a) => (
                  <option key={a.id} value={"custom:" + a.id}>
                    {a.name} ({a.nominal_gain_dbi} dBi)
                  </option>
                ))}
              </optgroup>
            )}
          </select>
        </div>
        <div>
          <label className="text-[10px] text-slate-400">Azimute / Tilt° (neg.=downtilt)</label>
          <div className="flex gap-1">
            <input value={azimuth} onChange={(e) => setAzimuth(e.target.value)} placeholder="Az°" title="Azimute (°)" className="w-1/2 rounded border border-slate-700 bg-slate-950 px-1.5 py-1 text-slate-100" />
            <input value={tiltDeg} onChange={(e) => setTiltDeg(e.target.value)} placeholder="Tilt°" title="Inclinação vertical (negativo = downtilt)" className="w-1/2 rounded border border-slate-700 bg-slate-950 px-1.5 py-1 text-slate-100" />
          </div>
        </div>
        {customAntennaId === null && (
          <div className="col-span-2 grid grid-cols-2 gap-1">
            <input value={beamwidth} onChange={(e) => setBeamwidth(e.target.value)} placeholder="BW° (opcional)" className="rounded border border-slate-700 bg-slate-950 px-1.5 py-1 text-slate-100" />
            <input value={frontToBack} onChange={(e) => setFrontToBack(e.target.value)} placeholder="F/B dB (opcional)" className="rounded border border-slate-700 bg-slate-950 px-1.5 py-1 text-slate-100" />
          </div>
        )}
        {(() => {
          const selCustom = customAntennaId !== null ? antennas.find((a) => a.id === customAntennaId) : null;
          const selBuiltin = !selCustom ? builtinAntennas.find((b) => b.key === antennaType.toLowerCase()) : null;
          const pat = selCustom || selBuiltin;
          if (!pat) return null;
          return (
            <div className="col-span-2 flex items-center justify-between gap-2 rounded border border-slate-800 bg-slate-950/70 p-1.5">
              <AntennaPolar2D
                hAtten={pat.h_atten_db}
                vAtten={pat.v_atten_db}
                azimuthDeg={parseFloat(azimuth) || 0}
                tiltDeg={parseFloat(tiltDeg) || 0}
                compact
              />
              <div className="flex flex-1 flex-col gap-1 text-[10px] text-slate-300">
                <div className="font-medium text-sky-300">{pat.name}</div>
                <div>HPBW H: {pat.hpbw_h_deg.toFixed(0)}° • F/B: {pat.front_to_back_db.toFixed(1)} dB</div>
                {selCustom && (
                  <button
                    type="button"
                    onClick={() => setTxGain(String(selCustom.nominal_gain_dbi))}
                    className="self-start rounded border border-sky-700 bg-sky-950/50 px-1.5 py-0.5 text-[10px] text-sky-300 hover:bg-sky-900/50"
                  >
                    Aplicar ganho ({selCustom.nominal_gain_dbi} dBi)
                  </button>
                )}
              </div>
            </div>
          );
        })()}
        <div>
          <label className="text-[10px] text-slate-400">Sensibilidade (dBm)</label>
          <input value={weakDbmText} onChange={(e) => onEditWeakDbm(e.target.value)} className="w-full rounded border border-slate-700 bg-slate-950 px-2 py-1 text-slate-100" />
        </div>
        <div>
          <label className="text-[10px] text-slate-400">Sensibilidade (µV)</label>
          <input value={weakUvText} onChange={(e) => onEditWeakUv(e.target.value)} className="w-full rounded border border-slate-700 bg-slate-950 px-2 py-1 text-slate-100" />
        </div>
        <div>
          <label className="text-[10px] text-slate-400">Margem Forte (+dB)</label>
          <input value={strongMarginDb} onChange={(e) => setStrongMarginDb(e.target.value)} className="w-full rounded border border-slate-700 bg-slate-950 px-2 py-1 text-slate-100" />
        </div>
        <div>
          <label className="text-[10px] text-slate-400">Resolução</label>
          <select
            data-testid="coverage-resolution-select"
            value={resolution}
            onChange={(e) => setResolution(e.target.value as ResolutionKey)}
            className="w-full rounded border border-slate-700 bg-slate-950 px-1.5 py-1 text-slate-100"
          >
            {CANONICAL_RESOLUTIONS.map((rKey) => {
              const allowed = isResolutionAllowed(rKey, auth.maxUserResolution);
              return (
                <option key={rKey} value={rKey} disabled={!allowed}>
                  {RESOLUTION_LABELS[rKey]}{!allowed ? " (somente admin)" : ""}
                </option>
              );
            })}
          </select>
        </div>
        <div className="col-span-2 flex items-center gap-3">
          <label className="flex items-center gap-1 text-[11px] text-slate-300">
            Fraco <input type="color" value={weakColor} onChange={(e) => setWeakColor(e.target.value)} className="h-5 w-7 bg-transparent" />
          </label>
          <label className="flex items-center gap-1 text-[11px] text-slate-300">
            Forte <input type="color" value={strongColor} onChange={(e) => setStrongColor(e.target.value)} className="h-5 w-7 bg-transparent" />
          </label>
        </div>
        <div className="col-span-2 rounded border border-slate-800 bg-slate-950/50 p-1.5">
          <label className="flex items-center gap-2 text-[11px] text-slate-200">
            <input type="checkbox" checked={clutterEnabled} onChange={(e) => setClutterEnabled(e.target.checked)} />
            Considerar clutter (floresta/urbano)
          </label>
          <div className="mt-0.5 pl-5 text-[10px] text-slate-400">
            Perda adicional estimada por árvores/construções (ESA WorldCover 2021, 10 m). Aproximação; não substitui medição.
          </div>
        </div>
{editingCoverageId !== null && (
          <div className="col-span-2 flex items-center justify-between rounded border border-amber-500/50 bg-amber-950/40 px-2 py-1 text-[11px] text-amber-200">
            <span className="truncate font-medium">Editando cobertura: {editingCoverageName}</span>
            <button
              type="button"
              onClick={handleCancelEditCoverage}
              className="flex items-center gap-0.5 rounded px-1.5 py-0.5 text-[10px] text-amber-200 hover:bg-amber-900/60"
            >
              <X className="h-3 w-3" /> Cancelar
            </button>
          </div>
        )}
        <div className="col-span-2 flex flex-wrap gap-1.5">
          <button
            type="button"
            onClick={() => void handleStartJob(false)}
            disabled={job?.status === "running" || job?.status === "queued"}
            className="flex flex-1 items-center justify-center gap-1.5 rounded bg-sky-600 px-2 py-1.5 font-medium text-white hover:bg-sky-500 disabled:opacity-40"
          >
            <Play className="h-3.5 w-3.5" /> {editingCoverageId !== null ? "Recalcular e atualizar" : "Calcular Cobertura"}
          </button>
          {editingCoverageId !== null && (
            <>
              <button
                type="button"
                onClick={() => void handleStartJob(true)}
                disabled={job?.status === "running" || job?.status === "queued"}
                className="flex items-center justify-center gap-1 rounded border border-slate-700 bg-slate-800 px-2 py-1.5 text-slate-200 hover:bg-slate-700 disabled:opacity-40"
              >
                <Copy className="h-3.5 w-3.5" /> Calcular como cópia
              </button>
              <button
                type="button"
                onClick={() => void handleRenameCoverage()}
                className="flex items-center justify-center gap-1 rounded border border-emerald-700 bg-emerald-950/60 px-2 py-1.5 text-emerald-200 hover:bg-emerald-900/60"
              >
                <Check className="h-3.5 w-3.5" /> Renomear
              </button>
            </>
          )}
        </div>
        {formErr && <div className="col-span-2 text-[11px] text-red-400">{formErr}</div>}
      </div>

      {/* Progresso do Job */}
      {job && (
        <div className="rounded-lg border border-slate-800 bg-slate-900/80 p-2.5">
          <div className="mb-1 flex items-center justify-between text-[11px]">
            <span>Status: <b>{formatJobStatus(job.status)}</b> ({job.progress}%)</span>
            {(job.status === "queued" || job.status === "running") && (
              <button
                type="button"
                onClick={async () => {
                  const st = await api.cancelCoverageJob(job.job_id);
                  setJob(st);
                }}
                className="inline-flex items-center gap-1 text-red-400 hover:text-red-300"
              >
                <XCircle className="h-3.5 w-3.5" /> Cancelar
              </button>
            )}
          </div>
          <div className="h-2 w-full overflow-hidden rounded bg-slate-800">
            <div className="h-full bg-sky-500 transition-all" style={{ width: `${job.progress}%` }} />
          </div>
          <div className="mt-1 text-[10px] text-slate-400">{job.message}</div>
        </div>
      )}

      {/* Controles da Cobertura Ativa */}
      {activeCoverage && (
        <div className="rounded-lg border border-sky-800/70 bg-slate-900/90 p-2.5">
          <div className="mb-1 font-semibold text-sky-300">{activeCoverage.name}</div>
          <div className="mb-2 grid grid-cols-3 gap-1 text-[10px] text-slate-300">
            <div>Fraco: <b>{activeCoverage.weak_area_km2.toFixed(1)} km²</b></div>
            <div>Forte: <b>{activeCoverage.strong_area_km2.toFixed(1)} km²</b></div>
            <div>Total: <b>{activeCoverage.total_area_km2.toFixed(1)} km²</b></div>
          </div>
          <div className="mb-2 flex items-center gap-2 text-[11px]">
            <span>Opacidade</span>
            <input
              type="range"
              min={0}
              max={1}
              step={0.05}
              value={opacity}
              onChange={(e) => onOpacityChange(Number(e.target.value))}
              className="flex-1"
            />
            <span>{Math.round(opacity * 100)}%</span>
          </div>
          <div className="mb-2 flex items-center gap-3 text-[11px]">
            <label className="flex items-center gap-1">
              <input type="checkbox" checked={showWeak} onChange={(e) => onToggleWeak(e.target.checked)} />
              Fraco ({activeCoverage.weak_threshold_dbm.toFixed(1)} dBm)
            </label>
            <label className="flex items-center gap-1">
              <input type="checkbox" checked={showStrong} onChange={(e) => onToggleStrong(e.target.checked)} />
              Forte ({activeCoverage.strong_threshold_dbm.toFixed(1)} dBm)
            </label>
          </div>
          <div className="mb-2 flex flex-wrap gap-1.5">
            <button
              type="button"
              onClick={onToggleSampleMode}
              className={`inline-flex items-center gap-1 rounded px-2 py-1 text-[11px] font-medium ${
                pickMode === "sample-coverage"
                  ? "bg-amber-500 text-slate-950"
                  : "bg-slate-800 text-slate-100 hover:bg-slate-700"
              }`}
            >
              <Crosshair className="h-3 w-3" /> Inspecionar ponto
            </button>
            <button
              type="button"
              disabled={exporting !== null}
              onClick={() => void handleExportPngWithMap(activeCoverage)}
              className="inline-flex items-center gap-1 rounded bg-sky-700 px-2 py-1 text-[11px] font-medium text-white hover:bg-sky-600 disabled:opacity-40"
            >
              <Download className="h-3 w-3" /> {exporting === "png" ? "PNG..." : "Baixar PNG (com mapa)"}
            </button>
            <button
              type="button"
              disabled={exporting !== null}
              onClick={() => void handleExportPdf(activeCoverage)}
              className="inline-flex items-center gap-1 rounded bg-emerald-800 px-2 py-1 text-[11px] font-medium text-white hover:bg-emerald-700 disabled:opacity-40"
            >
              <FileText className="h-3 w-3" /> {exporting === "pdf" ? "PDF..." : "Baixar PDF"}
            </button>
            <a
              href={`/api/coverages/${activeCoverage.id}/export.kmz`}
              className="inline-flex items-center gap-1 rounded bg-slate-800 px-2 py-1 text-[11px] text-slate-100 hover:bg-slate-700"
            >
              <Download className="h-3 w-3" /> Baixar KMZ
            </a>
            <button
              type="button"
              onClick={() => onPrintReport(activeCoverage)}
              className="inline-flex items-center gap-1 rounded bg-slate-800 px-2 py-1 text-[11px] text-slate-100 hover:bg-slate-700"
            >
              <Printer className="h-3 w-3" /> Imprimir
            </button>
          </div>
          <div className="text-[10px] text-slate-500">
            Nota: o preview MapLibre interpola em Web Mercator (pequeno desvio &gt; 50 km); PNG e KMZ usam EPSG:4326 exato.
          </div>

          <div className="mt-2 rounded border border-slate-800 bg-slate-950/70 p-2 text-[11px]">
            <div className="flex items-center justify-between gap-2">
              <span className="font-medium text-slate-200">População coberta</span>
              {auth.authenticated && activeCoverage.can_write !== false && (
                <button
                  type="button"
                  disabled={popBusy}
                  onClick={() => void handleComputeCoveragePopulation()}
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
                <div className="text-[10px] text-slate-400">
                  Fonte: {population.source} · {population.from_cache ? "Lendo do cache local" : "Baixado para o cache regional"}
                  {population.estimated_countries.length > 0 ? ` · País estimado: ${population.estimated_countries.join(", ")}` : ""}
                </div>
              </div>
            )}
          </div>

          {lastSample && (
            <div className="mt-2 rounded bg-slate-950 p-2 text-[11px]">
              {lastSample.sample.out_of_bounds ? (
                <div className="text-slate-400">Ponto fora da área da cobertura.</div>
              ) : (
                <>
                  <div className="font-medium text-sky-300">
                    Sinal em {lastSample.lat.toFixed(5)}, {lastSample.lon.toFixed(5)}
                  </div>
                  <div className="mt-0.5 text-slate-200">
                    <b>{lastSample.sample.received_dbm?.toFixed(2)} dBm</b> •{" "}
                    {lastSample.sample.received_uv?.toFixed(3)} µV •{" "}
                    {lastSample.sample.field_strength_dbuvm?.toFixed(1)} dBµV/m ({lastSample.sample.band})
                  </div>
                  <button
                    type="button"
                    onClick={() => onOpenLinkToPoint(activeCoverage, lastSample.lat, lastSample.lon)}
                    className="mt-1.5 inline-flex items-center gap-1 rounded bg-sky-600 px-2 py-1 text-[11px] font-medium text-white hover:bg-sky-500"
                  >
                    Abrir enlace ponto-a-ponto até aqui <ArrowRight className="h-3 w-3" />
                  </button>
                </>
              )}
            </div>
          )}
        </div>
      )}

      {/* Painel Dados Regionais (Cache) */}
      {auth.authenticated && (
      <div className="rounded-lg border border-slate-800 bg-slate-900/60 p-2.5 text-[11px]">
        <div className="mb-1.5 flex items-center justify-between">
          <span className="inline-flex items-center gap-1.5 font-semibold text-slate-200">
            <HardDrive className="h-3.5 w-3.5 text-sky-400" /> Dados regionais (Cache)
          </span>
          <button
            type="button"
            onClick={() => void refreshCacheStatus()}
            className="text-[10px] text-sky-400 hover:underline"
          >
            Atualizar
          </button>
        </div>
        {cacheStatus ? (
          <div className="space-y-1.5">
            <div className="flex items-center justify-between rounded border border-slate-800 bg-slate-950/60 px-2 py-1">
              <div>
                <div className="font-medium text-slate-200">Clutter (WorldCover 2021)</div>
                <div className="text-[10px] text-slate-400">
                  {formatBytes(cacheStatus.clutter.bytes)} · {cacheStatus.clutter.files} arq.
                  {cacheStatus.clutter.regions.length > 0 ? ` · ${cacheStatus.clutter.regions.join(", ")}` : " · vazio"}
                </div>
              </div>
              {auth.isAdmin && (
                <button
                  type="button"
                  disabled={cacheBusy || cacheStatus.clutter.files === 0}
                  onClick={() => void handleClearCache("clutter")}
                  className="rounded border border-slate-700 bg-slate-800 px-2 py-0.5 text-[10px] text-slate-200 hover:border-red-500 hover:text-red-300 disabled:opacity-40"
                >
                  Limpar cache de clutter
                </button>
              )}
            </div>
            <div className="flex items-center justify-between rounded border border-slate-800 bg-slate-950/60 px-2 py-1">
              <div>
                <div className="font-medium text-slate-200">População (WorldPop 2020)</div>
                <div className="text-[10px] text-slate-400">
                  {formatBytes(cacheStatus.population.bytes)} · {cacheStatus.population.files} arq.
                  {cacheStatus.population.regions.length > 0 ? ` · ${cacheStatus.population.regions.join(", ")}` : " · vazio"}
                </div>
              </div>
              {auth.isAdmin && (
                <button
                  type="button"
                  disabled={cacheBusy || cacheStatus.population.files === 0}
                  onClick={() => void handleClearCache("population")}
                  className="rounded border border-slate-700 bg-slate-800 px-2 py-0.5 text-[10px] text-slate-200 hover:border-red-500 hover:text-red-300 disabled:opacity-40"
                >
                  Limpar cache de população
                </button>
              )}
            </div>
          </div>
        ) : (
          <div className="text-[10px] text-slate-400">Carregando status do cache regional...</div>
        )}
      </div>
      )}

      {/* Lista de Coberturas Salvas */}
      <div className="rounded-lg border border-slate-800 bg-slate-900/60 p-2.5">
        <div className="mb-1.5 font-semibold text-slate-300">Coberturas Salvas ({coverages.length})</div>
        <div className="flex flex-col gap-1">
          {coverages.map((c) => (
            <div
              key={c.id}
              onClick={() => onSelectCoverage(c)}
              className={`flex cursor-pointer items-center justify-between rounded border px-2 py-1.5 ${
                activeCoverage?.id === c.id
                  ? "border-sky-500 bg-sky-950/40"
                  : "border-slate-800 bg-slate-950/70 hover:border-slate-700"
              }`}
            >
              <div className="truncate">
                <div className="truncate font-medium text-slate-100">{c.name}</div>
                <div className="text-[10px] text-slate-400">
                  {c.freq_mhz} MHz • {c.max_range_km} km • {c.total_area_km2.toFixed(1)} km²
                </div>
              </div>
              <div className="flex items-center gap-0.5">
                <VisibilityControl
                  auth={auth}
                  isPublic={c.is_public}
                  onToggle={async (nextPub) => {
                    await api.patchCoverage(c.id, { is_public: nextPub });
                    await onRefreshCoverages();
                  }}
                  onError={(m) => setFormErr(m)}
                />
                {auth.authenticated && c.can_write !== false && (
                  <>
                    <button
                      type="button"
                      title="Editar cobertura"
                      onClick={(e) => {
                        e.stopPropagation();
                        handleStartEditCoverage(c);
                      }}
                      className="rounded p-1 text-slate-400 hover:text-sky-400"
                    >
                      <Pencil className="h-3.5 w-3.5" />
                    </button>
                    <button
                      type="button"
                      title="Excluir cobertura"
                      onClick={async (e) => {
                        e.stopPropagation();
                        try {
                          await api.deleteCoverage(c.id);
                          if (editingCoverageId === c.id) handleCancelEditCoverage();
                          if (activeCoverage?.id === c.id) onSelectCoverage(null);
                          await onRefreshCoverages();
                        } catch (err) {
                          setFormErr(err instanceof Error ? err.message : "Erro ao excluir cobertura");
                        }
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
      </div>
        </>
      )}
    </div>
  );
}
