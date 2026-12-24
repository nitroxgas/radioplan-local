import { useEffect, useRef, useState } from "react";
import { Save, Copy, Trash2, AlertTriangle, Plus, Pencil, FileText, X } from "lucide-react";
import type maplibregl from "maplibre-gl";
import { downloadBlob } from "../lib/mapExport";
import { api } from "../lib/api";
import { sortSitesAlpha } from "../lib/siteSort";
import {
  dbmToUv,
  dbmToWatts,
  fadeMarginColor,
  formatNum,
  formatWatts,
  uvToDbm,
  wattsToDbm,
} from "../lib/rfUnits";
import type { AntennaRecord, AuthCapabilities, LinkRecord, LinkResultData, PresetRecord, ProfilePoint, SiteRecord } from "../types";
import { VisibilityControl } from "./VisibilityControl";
import { ProfileChart } from "./ProfileChart";

export interface ExternalLinkSeed {
  txSiteId: number | null;
  txLat: number;
  txLon: number;
  txName: string;
  rxLat: number;
  rxLon: number;
  rxName: string;
  freqMhz?: number;
}

interface LinksTabProps {
  auth: AuthCapabilities;
  sites: SiteRecord[];
  presets: PresetRecord[];
  savedLinks: LinkRecord[];
  antennas: AntennaRecord[];
  externalSeed: ExternalLinkSeed | null;
  onRefreshLinks: () => Promise<void>;
  onRefreshPresets: () => Promise<void>;
  onActiveLinkChange: (
    line: { txLat: number; txLon: number; rxLat: number; rxLon: number; fadeMarginDb?: number } | null
  ) => void;
  onHoverProfilePoint: (pt: ProfilePoint | null) => void;
  getMap?: () => maplibregl.Map | null;
}

export function LinksTab({
  auth,
  sites,
  presets,
  savedLinks,
  antennas,
  externalSeed,
  onRefreshLinks,
  onRefreshPresets,
  onActiveLinkChange,
  onHoverProfilePoint,
  getMap,
}: LinksTabProps) {
  const [linkName, setLinkName] = useState("Novo Enlace");
  const [editingLinkId, setEditingLinkId] = useState<number | null>(null);
  const [clutterEnabled, setClutterEnabled] = useState(false);
  const [editingLinkName, setEditingLinkName] = useState<string>("");
  const [exportingPdf, setExportingPdf] = useState(false);
  const [txSiteId, setTxSiteId] = useState<string>("");
  const [rxSiteId, setRxSiteId] = useState<string>("");
  const [customRx, setCustomRx] = useState<{ lat: number; lon: number; name: string } | null>(null);
  const [txHeight, setTxHeight] = useState("9");
  const [rxHeight, setRxHeight] = useState("9");
  const [freqMhz, setFreqMhz] = useState("919.875");

  // Fonte única de verdade em dBm (F5 — evita loop/drift)
  const [txPowerDbm, setTxPowerDbm] = useState<number>(wattsToDbm(0.6));
  const [txPowerDbmText, setTxPowerDbmText] = useState<string>(formatNum(wattsToDbm(0.6), 2));
  const [txPowerWText, setTxPowerWText] = useState<string>("0.6");

  const [sensDbm, setSensDbm] = useState<number>(-117.46);
  const [sensDbmText, setSensDbmText] = useState<string>("-117.46");
  const [sensUvText, setSensUvText] = useState<string>(formatNum(dbmToUv(-117.46), 3));

  const [txLoss, setTxLoss] = useState("0.5");
  const [txGain, setTxGain] = useState("10");
  const [rxGain, setRxGain] = useState("6");
  const [rxLoss, setRxLoss] = useState("0.5");
  const [reliability, setReliability] = useState("70");
  const [useTwoRays, setUseTwoRays] = useState(true);
  const [txAntennaId, setTxAntennaId] = useState<number | null>(null);
  const [rxAntennaId, setRxAntennaId] = useState<number | null>(null);
  const [txAutoAlign, setTxAutoAlign] = useState(true);
  const [rxAutoAlign, setRxAutoAlign] = useState(true);
  const [txAntAz, setTxAntAz] = useState("0");
  const [rxAntAz, setRxAntAz] = useState("0");
  const [txTilt, setTxTilt] = useState("0");
  const [rxTilt, setRxTilt] = useState("0");

  const [result, setResult] = useState<LinkResultData | null>(null);
  const [calcErr, setCalcErr] = useState<string | null>(null);
  const [calculating, setCalculating] = useState(false);

  // Filtros da lista de enlaces salvos
  const [filterText, setFilterText] = useState("");
  const [filterFMin, setFilterFMin] = useState("");
  const [filterFMax, setFilterFMax] = useState("");

  // Novo preset rápido
  const [newPresetName, setNewPresetName] = useState("");
  const [presetMsg, setPresetMsg] = useState<string | null>(null);

  const reqIdRef = useRef(0);
  const abortRef = useRef<AbortController | null>(null);

  // Seed vindo da aba Cobertura ("Abrir enlace ponto-a-ponto até aqui")
  useEffect(() => {
    if (!externalSeed) return;
    if (externalSeed.txSiteId !== null) {
      setTxSiteId(String(externalSeed.txSiteId));
    }
    setRxSiteId("");
    setCustomRx({ lat: externalSeed.rxLat, lon: externalSeed.rxLon, name: externalSeed.rxName });
    if (externalSeed.freqMhz) setFreqMhz(String(externalSeed.freqMhz));
    setLinkName(`${externalSeed.txName || "TX"} → ${externalSeed.rxName}`);
  }, [externalSeed]);

  // Handlers bidirecionais sem useEffect circular (F5)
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

  function onEditSensDbm(raw: string) {
    setSensDbmText(raw);
    const v = Number(raw.replace(",", "."));
    if (Number.isFinite(v)) {
      setSensDbm(v);
      setSensUvText(formatNum(dbmToUv(v), 3));
    }
  }

  function onEditSensUv(raw: string) {
    setSensUvText(raw);
    const v = Number(raw.replace(",", "."));
    if (Number.isFinite(v) && v > 0) {
      const dbm = uvToDbm(v);
      setSensDbm(dbm);
      setSensDbmText(formatNum(dbm, 2));
    }
  }

  function applyPreset(p: PresetRecord) {
    setFreqMhz(String(p.freq_mhz));
    const dbm = wattsToDbm(p.tx_power_w);
    setTxPowerDbm(dbm);
    setTxPowerDbmText(formatNum(dbm, 2));
    setTxPowerWText(formatWatts(p.tx_power_w));
    setTxLoss(String(p.tx_line_loss_db));
    setTxGain(String(p.tx_antenna_gain_dbi));
    setRxGain(String(p.rx_antenna_gain_dbi));
    setRxLoss(String(p.rx_line_loss_db));
    setSensDbm(p.rx_sensitivity_dbm);
    setSensDbmText(formatNum(p.rx_sensitivity_dbm, 2));
    setSensUvText(formatNum(dbmToUv(p.rx_sensitivity_dbm), 3));
    setReliability(String(p.reliability_pct));
    setUseTwoRays(p.use_two_rays);
  }

  function buildPayload(): Record<string, unknown> | null {
    const txS = sites.find((s) => String(s.id) === txSiteId);
    const rxS = sites.find((s) => String(s.id) === rxSiteId);
    if (!txS) return null;
    if (!rxS && !customRx) return null;
    if (rxS && txS.id === rxS.id) return null;
    const freq = Number(freqMhz.replace(",", "."));
    const pW = dbmToWatts(txPowerDbm);
    if (!Number.isFinite(freq) || freq <= 0 || !Number.isFinite(pW) || pW <= 0) return null;

    return {
      tx_site_id: txS.id,
      rx_site_id: rxS ? rxS.id : null,
      rx_name: rxS ? rxS.name : customRx?.name ?? "Ponto RX",
      rx_lat: rxS ? rxS.lat : customRx?.lat,
      rx_lon: rxS ? rxS.lon : customRx?.lon,
      tx_antenna_height_m: Math.max(0.5, Number(txHeight.replace(",", ".")) || 9),
      rx_antenna_height_m: Math.max(0.5, Number(rxHeight.replace(",", ".")) || 9),
      freq_mhz: freq,
      tx_power_w: pW,
      tx_line_loss_db: Math.max(0, Number(txLoss.replace(",", ".")) || 0),
      tx_antenna_gain_dbi: Number(txGain.replace(",", ".")) || 0,
      rx_antenna_gain_dbi: Number(rxGain.replace(",", ".")) || 0,
      rx_line_loss_db: Math.max(0, Number(rxLoss.replace(",", ".")) || 0),
      rx_sensitivity_dbm: sensDbm,
      rx_sensitivity_uv: null,
      reliability_pct: Math.min(99, Math.max(1, Number(reliability.replace(",", ".")) || 70)),
      use_two_rays: useTwoRays,
      clutter_enabled: clutterEnabled,
      tx_antenna_id: txAntennaId,
      rx_antenna_id: rxAntennaId,
      tx_auto_align: txAutoAlign,
      rx_auto_align: rxAutoAlign,
      tx_antenna_azimuth_deg: parseFloat(txAntAz) || 0,
      rx_antenna_azimuth_deg: parseFloat(rxAntAz) || 0,
      tx_tilt_deg: txAutoAlign && (parseFloat(txTilt) || 0) === 0 ? null : (parseFloat(txTilt) || 0),
      rx_tilt_deg: rxAutoAlign && (parseFloat(rxTilt) || 0) === 0 ? null : (parseFloat(rxTilt) || 0),
      step_m: 30.0,
    };
  }

  // Recálculo ao vivo com debounce 150ms + AbortController + requestId monotônico (F5)
  useEffect(() => {
    if (!auth.authenticated) {
      abortRef.current?.abort();
      setCalculating(false);
      return;
    }
    const payload = buildPayload();
    if (!payload) {
      abortRef.current?.abort();
      reqIdRef.current += 1;
      setCalculating(false);
      setResult(null);
      onActiveLinkChange(null);
      return;
    }

    const timer = window.setTimeout(async () => {
      abortRef.current?.abort();
      const ctrl = new AbortController();
      abortRef.current = ctrl;
      const myReqId = ++reqIdRef.current;
      setCalculating(true);
      setCalcErr(null);
      try {
        const resp = await api.calculateLink(payload, ctrl.signal);
        if (myReqId !== reqIdRef.current) return;
        setResult(resp.result);
        onActiveLinkChange({
          txLat: resp.tx_lat,
          txLon: resp.tx_lon,
          rxLat: resp.rx_lat,
          rxLon: resp.rx_lon,
          fadeMarginDb: resp.result.fade_margin_db,
        });
      } catch (err) {
        if ((err as Error).name === "AbortError") return;
        if (myReqId !== reqIdRef.current) return;
        setCalcErr(err instanceof Error ? err.message : "Erro ao calcular enlace");
      } finally {
        if (myReqId === reqIdRef.current) setCalculating(false);
      }
    }, 150);

    return () => window.clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [
    txSiteId,
    rxSiteId,
    customRx,
    txHeight,
    rxHeight,
    freqMhz,
    txPowerDbm,
    sensDbm,
    txLoss,
    txGain,
    rxGain,
    rxLoss,
    reliability,
    useTwoRays,
    clutterEnabled,
    txAntennaId,
    rxAntennaId,
    txAutoAlign,
    rxAutoAlign,
    txAntAz,
    rxAntAz,
    txTilt,
    rxTilt,
    sites,
  ]);

  function handleStartEditLink(lk: LinkRecord) {
    const p = (lk.params || {}) as Record<string, unknown>;
    setEditingLinkId(lk.id);
    setEditingLinkName(lk.name);
    setLinkName(lk.name);
    if (lk.tx_site_id) setTxSiteId(String(lk.tx_site_id));
    if (lk.rx_site_id) {
      setRxSiteId(String(lk.rx_site_id));
      setCustomRx(null);
    } else {
      setRxSiteId("");
      setCustomRx({ lat: lk.rx_lat, lon: lk.rx_lon, name: lk.rx_name || "Ponto RX" });
    }
    setTxHeight(String(lk.tx_antenna_height_m ?? 9));
    setRxHeight(String(lk.rx_antenna_height_m ?? 9));
    setFreqMhz(String(lk.freq_mhz ?? 919.875));
    const pw = Number(p.tx_power_w ?? 0.6);
    if (Number.isFinite(pw) && pw > 0) {
      const dbm = wattsToDbm(pw);
      setTxPowerDbm(dbm);
      setTxPowerDbmText(formatNum(dbm, 2));
      setTxPowerWText(formatWatts(pw));
    }
    if (p.rx_sensitivity_dbm !== undefined && p.rx_sensitivity_dbm !== null) {
      const s = Number(p.rx_sensitivity_dbm);
      if (Number.isFinite(s)) {
        setSensDbm(s);
        setSensDbmText(formatNum(s, 2));
        setSensUvText(formatNum(dbmToUv(s), 4));
      }
    }
    if (p.tx_line_loss_db !== undefined) setTxLoss(String(p.tx_line_loss_db));
    if (p.tx_antenna_gain_dbi !== undefined) setTxGain(String(p.tx_antenna_gain_dbi));
    if (p.rx_antenna_gain_dbi !== undefined) setRxGain(String(p.rx_antenna_gain_dbi));
    if (p.rx_line_loss_db !== undefined) setRxLoss(String(p.rx_line_loss_db));
    if (p.reliability_pct !== undefined) setReliability(String(p.reliability_pct));
    if (p.use_two_rays !== undefined) setUseTwoRays(Boolean(p.use_two_rays));
    setClutterEnabled(Boolean(p.clutter_enabled));
    const txAid = (lk as unknown as { tx_antenna_id?: number | null }).tx_antenna_id ?? (p.tx_antenna_id as number | null | undefined) ?? null;
    const rxAid = (lk as unknown as { rx_antenna_id?: number | null }).rx_antenna_id ?? (p.rx_antenna_id as number | null | undefined) ?? null;
    setTxAntennaId(txAid);
    setRxAntennaId(rxAid);
    setTxAutoAlign(p.tx_auto_align !== undefined ? Boolean(p.tx_auto_align) : true);
    setRxAutoAlign(p.rx_auto_align !== undefined ? Boolean(p.rx_auto_align) : true);
    setTxAntAz(String(p.tx_antenna_azimuth_deg ?? 0));
    setRxAntAz(String(p.rx_antenna_azimuth_deg ?? 0));
    setTxTilt(String(p.tx_tilt_deg ?? 0));
    setRxTilt(String(p.rx_tilt_deg ?? 0));
  }

  function handleCancelEditLink() {
    setEditingLinkId(null);
    setEditingLinkName("");
  }

  async function handleSaveLink(asCopy: boolean) {
    const payload = buildPayload();
    if (!payload) return;
    if (editingLinkId !== null && !asCopy) {
      const finalName = linkName.trim() || editingLinkName || "Enlace";
      await api.updateLink(editingLinkId, { ...payload, name: finalName, description: "" });
      setEditingLinkName(finalName);
      await onRefreshLinks();
      return;
    }
    const finalName = asCopy ? `${linkName.trim() || "Enlace"} (cópia)` : linkName.trim() || "Enlace";
    await api.saveLink({ ...payload, name: finalName, description: "" });
    if (asCopy) {
      setEditingLinkId(null);
      setEditingLinkName("");
    }
    await onRefreshLinks();
  }

  async function handleExportLinkPdf() {
    const payload = buildPayload();
    if (!payload) return;
    setExportingPdf(true);
    try {
      let mapImageBase64: string | null = null;
      const m = getMap?.();
      if (m) {
        try {
          mapImageBase64 = m.getCanvas().toDataURL("image/png");
        } catch {
          mapImageBase64 = null;
        }
      }
      const blob = editingLinkId !== null
        ? await api.exportSavedLinkPdf(editingLinkId, mapImageBase64, !auth.authenticated)
        : await api.exportLinkPdf({
            ...payload,
            name: linkName.trim() || "Enlace Ponto-a-Ponto",
            map_image_base64: mapImageBase64,
          });
      downloadBlob(blob, `${(linkName.trim() || "enlace").replace(/[^a-zA-Z0-9_-]+/g, "_")}.pdf`);
    } catch (err) {
      setCalcErr(err instanceof Error ? err.message : "Erro ao gerar PDF do enlace");
    } finally {
      setExportingPdf(false);
    }
  }

  async function handleCreatePreset() {
    if (!newPresetName.trim()) return;
    setPresetMsg(null);
    try {
      await api.createPreset({
        name: newPresetName.trim(),
        freq_mhz: Number(freqMhz.replace(",", ".")),
        tx_power_w: dbmToWatts(txPowerDbm),
        tx_line_loss_db: Number(txLoss.replace(",", ".")) || 0,
        tx_antenna_gain_dbi: Number(txGain.replace(",", ".")) || 0,
        rx_antenna_gain_dbi: Number(rxGain.replace(",", ".")) || 0,
        rx_line_loss_db: Number(rxLoss.replace(",", ".")) || 0,
        rx_sensitivity_dbm: sensDbm,
        reliability_pct: Number(reliability.replace(",", ".")) || 70,
        use_two_rays: useTwoRays,
        antenna_type: "Omni",
      });
      setNewPresetName("");
      setPresetMsg("Preset salvo.");
      await onRefreshPresets();
    } catch (err) {
      setPresetMsg(err instanceof Error ? err.message : "Erro ao salvar preset");
    }
  }

  const filteredLinks = savedLinks.filter((lk) => {
    const q = filterText.trim().toLowerCase();
    if (q && !lk.name.toLowerCase().includes(q) && !lk.tx_name.toLowerCase().includes(q) && !lk.rx_name.toLowerCase().includes(q)) {
      return false;
    }
    const fMin = filterFMin ? Number(filterFMin) : null;
    const fMax = filterFMax ? Number(filterFMax) : null;
    if (fMin !== null && Number.isFinite(fMin) && lk.freq_mhz < fMin) return false;
    if (fMax !== null && Number.isFinite(fMax) && lk.freq_mhz > fMax) return false;
    return true;
  });

  return (
    <div className="flex flex-col gap-3 p-3 text-xs">
      {/* Presets em 1 clique */}
      <div className="rounded-lg border border-slate-800 bg-slate-900/70 p-2">
        <div className="mb-1.5 font-semibold text-slate-300">Presets RF (1 clique)</div>
        <div className="flex flex-wrap gap-1">
          {presets.map((p) => (
            <div key={p.id} className="inline-flex items-center rounded bg-slate-800 text-[10px]">
              <button
                type="button"
                onClick={() => applyPreset(p)}
                className="px-2 py-1 text-slate-200 hover:text-sky-300"
              >
                {p.name}
              </button>
              {!p.is_builtin && (
                <VisibilityControl
                  auth={auth}
                  isPublic={p.is_public}
                  onToggle={async (nextPub) => {
                    await api.updatePreset(p.id, { is_public: nextPub });
                    await onRefreshPresets();
                  }}
                  onError={(m) => setPresetMsg(m)}
                />
              )}
              {!p.is_builtin && auth.authenticated && p.can_write !== false && (
                <button
                  type="button"
                  onClick={async () => {
                    await api.deletePreset(p.id);
                    await onRefreshPresets();
                  }}
                  className="pr-1.5 text-slate-400 hover:text-red-400"
                  title="Excluir preset"
                >
                  ×
                </button>
              )}
            </div>
          ))}
        </div>
        {auth.authenticated && (
          <div className="mt-2 flex gap-1" data-testid="save-preset-row">
            <input
              value={newPresetName}
              onChange={(e) => setNewPresetName(e.target.value)}
              placeholder="Salvar parâmetros atuais como preset..."
              className="flex-1 rounded border border-slate-700 bg-slate-950 px-2 py-1 text-[11px] text-slate-100"
            />
            <button
              type="button"
              onClick={() => void handleCreatePreset()}
              className="inline-flex items-center gap-1 rounded bg-slate-800 px-2 py-1 text-[11px] text-slate-100 hover:bg-slate-700"
            >
              <Plus className="h-3 w-3" /> Preset
            </button>
          </div>
        )}
        {presetMsg && <div className="mt-1 text-[10px] text-sky-300">{presetMsg}</div>}
      </div>

      {/* Seleção TX / RX e parâmetros RF */}
      <div className="grid grid-cols-2 gap-2 rounded-lg border border-slate-800 bg-slate-900/70 p-2.5">
        <div className="col-span-2">
          <label className="text-[10px] text-slate-400">Nome do enlace</label>
          <input
            value={linkName}
            onChange={(e) => setLinkName(e.target.value)}
            className="w-full rounded border border-slate-700 bg-slate-950 px-2 py-1 text-slate-100"
          />
        </div>
        <div>
          <label className="text-[10px] text-slate-400">Site TX</label>
          <select
            value={txSiteId}
            onChange={(e) => setTxSiteId(e.target.value)}
            className="w-full rounded border border-slate-700 bg-slate-950 px-1.5 py-1 text-slate-100"
          >
            <option value="">Selecione TX...</option>
            {sortSitesAlpha(sites).map((s) => (
              <option key={s.id} value={s.id}>{s.name}</option>
            ))}
          </select>
        </div>
        <div>
          <label className="text-[10px] text-slate-400">Site RX</label>
          <select
            value={rxSiteId}
            onChange={(e) => {
              setRxSiteId(e.target.value);
              setCustomRx(null);
            }}
            className="w-full rounded border border-slate-700 bg-slate-950 px-1.5 py-1 text-slate-100"
          >
            <option value="">{customRx ? `Ponto: ${customRx.name}` : "Selecione RX..."}</option>
            {sortSitesAlpha(sites).map((s) => (
              <option key={s.id} value={s.id}>{s.name}</option>
            ))}
          </select>
        </div>
        <div>
          <label className="text-[10px] text-slate-400">Altura TX (m)</label>
          <input value={txHeight} onChange={(e) => setTxHeight(e.target.value)} className="w-full rounded border border-slate-700 bg-slate-950 px-2 py-1 text-slate-100" />
        </div>
        <div>
          <label className="text-[10px] text-slate-400">Altura RX (m)</label>
          <input value={rxHeight} onChange={(e) => setRxHeight(e.target.value)} className="w-full rounded border border-slate-700 bg-slate-950 px-2 py-1 text-slate-100" />
        </div>
        <div>
          <label className="text-[10px] text-slate-400">Frequência (MHz)</label>
          <input value={freqMhz} onChange={(e) => setFreqMhz(e.target.value)} className="w-full rounded border border-slate-700 bg-slate-950 px-2 py-1 text-slate-100" />
        </div>
        <div>
          <label className="text-[10px] text-slate-400">Confiabilidade (%)</label>
          <input value={reliability} onChange={(e) => setReliability(e.target.value)} className="w-full rounded border border-slate-700 bg-slate-950 px-2 py-1 text-slate-100" />
        </div>
        <div>
          <label className="text-[10px] text-slate-400">Potência TX (W)</label>
          <input value={txPowerWText} onChange={(e) => onEditPowerW(e.target.value)} className="w-full rounded border border-slate-700 bg-slate-950 px-2 py-1 text-slate-100" />
        </div>
        <div>
          <label className="text-[10px] text-slate-400">Potência TX (dBm)</label>
          <input value={txPowerDbmText} onChange={(e) => onEditPowerDbm(e.target.value)} className="w-full rounded border border-slate-700 bg-slate-950 px-2 py-1 text-slate-100" />
        </div>
        <div>
          <label className="text-[10px] text-slate-400">Sensibilidade RX (dBm)</label>
          <input value={sensDbmText} onChange={(e) => onEditSensDbm(e.target.value)} className="w-full rounded border border-slate-700 bg-slate-950 px-2 py-1 text-slate-100" />
        </div>
        <div>
          <label className="text-[10px] text-slate-400">Sensibilidade RX (µV · 50Ω)</label>
          <input value={sensUvText} onChange={(e) => onEditSensUv(e.target.value)} className="w-full rounded border border-slate-700 bg-slate-950 px-2 py-1 text-slate-100" />
        </div>
        <div>
          <label className="text-[10px] text-slate-400">Ganho TX / Cabo (dBi / dB)</label>
          <div className="flex gap-1">
            <input value={txGain} onChange={(e) => setTxGain(e.target.value)} className="w-1/2 rounded border border-slate-700 bg-slate-950 px-1.5 py-1 text-slate-100" />
            <input value={txLoss} onChange={(e) => setTxLoss(e.target.value)} className="w-1/2 rounded border border-slate-700 bg-slate-950 px-1.5 py-1 text-slate-100" />
          </div>
        </div>
        <div>
          <label className="text-[10px] text-slate-400">Ganho RX / Cabo (dBi / dB)</label>
          <div className="flex gap-1">
            <input value={rxGain} onChange={(e) => setRxGain(e.target.value)} className="w-1/2 rounded border border-slate-700 bg-slate-950 px-1.5 py-1 text-slate-100" />
            <input value={rxLoss} onChange={(e) => setRxLoss(e.target.value)} className="w-1/2 rounded border border-slate-700 bg-slate-950 px-1.5 py-1 text-slate-100" />
          </div>
        </div>
        <div>
          <label className="text-[10px] text-slate-400">Antena TX (.ant)</label>
          <select
            data-testid="link-tx-antenna-select"
            value={txAntennaId ?? ""}
            onChange={(e) => {
              const v = e.target.value ? Number(e.target.value) : null;
              setTxAntennaId(v);
              if (v !== null) {
                const a = antennas.find((x) => x.id === v);
                if (a) setTxGain(String(a.nominal_gain_dbi));
              }
            }}
            className="w-full rounded border border-slate-700 bg-slate-950 px-1.5 py-1 text-slate-100"
          >
            <option value="">Padrão (isotrópico / ganho fixo)</option>
            {antennas.map((a) => (
              <option key={a.id} value={a.id}>{a.name} ({a.nominal_gain_dbi} dBi)</option>
            ))}
          </select>
        </div>
        <div>
          <label className="text-[10px] text-slate-400">Antena RX (.ant)</label>
          <select
            data-testid="link-rx-antenna-select"
            value={rxAntennaId ?? ""}
            onChange={(e) => {
              const v = e.target.value ? Number(e.target.value) : null;
              setRxAntennaId(v);
              if (v !== null) {
                const a = antennas.find((x) => x.id === v);
                if (a) setRxGain(String(a.nominal_gain_dbi));
              }
            }}
            className="w-full rounded border border-slate-700 bg-slate-950 px-1.5 py-1 text-slate-100"
          >
            <option value="">Padrão (isotrópico / ganho fixo)</option>
            {antennas.map((a) => (
              <option key={a.id} value={a.id}>{a.name} ({a.nominal_gain_dbi} dBi)</option>
            ))}
          </select>
        </div>
        {(txAntennaId !== null || rxAntennaId !== null) && (
          <div className="col-span-2 space-y-1.5 rounded border border-slate-800 bg-slate-950/60 p-1.5 text-[11px]">
            {txAntennaId !== null && (
              <div className="space-y-1">
                <label className="flex items-center gap-1.5 text-slate-300">
                  <input type="checkbox" checked={txAutoAlign} onChange={(e) => setTxAutoAlign(e.target.checked)} />
                  TX: Apontar automaticamente para o enlace
                </label>
                {!txAutoAlign && (
                  <div className="grid grid-cols-2 gap-1">
                    <input value={txAntAz} onChange={(e) => setTxAntAz(e.target.value)} placeholder="Azimute TX (°)" className="rounded border border-slate-700 bg-slate-900 px-1.5 py-0.5 text-slate-100" />
                    <input value={txTilt} onChange={(e) => setTxTilt(e.target.value)} placeholder="Tilt TX (° neg.=down)" className="rounded border border-slate-700 bg-slate-900 px-1.5 py-0.5 text-slate-100" />
                  </div>
                )}
              </div>
            )}
            {rxAntennaId !== null && (
              <div className="space-y-1">
                <label className="flex items-center gap-1.5 text-slate-300">
                  <input type="checkbox" checked={rxAutoAlign} onChange={(e) => setRxAutoAlign(e.target.checked)} />
                  RX: Apontar automaticamente para o enlace
                </label>
                {!rxAutoAlign && (
                  <div className="grid grid-cols-2 gap-1">
                    <input value={rxAntAz} onChange={(e) => setRxAntAz(e.target.value)} placeholder="Azimute RX (°)" className="rounded border border-slate-700 bg-slate-900 px-1.5 py-0.5 text-slate-100" />
                    <input value={rxTilt} onChange={(e) => setRxTilt(e.target.value)} placeholder="Tilt RX (° neg.=down)" className="rounded border border-slate-700 bg-slate-900 px-1.5 py-0.5 text-slate-100" />
                  </div>
                )}
              </div>
            )}
          </div>
        )}
        <label className="col-span-2 flex items-center gap-2 text-[11px] text-slate-300">
          <input type="checkbox" checked={useTwoRays} onChange={(e) => setUseTwoRays(e.target.checked)} />
          Usar Modelo Dois Raios (LoS)
        </label>
        <div className="col-span-2 rounded border border-slate-800 bg-slate-950/50 p-1.5">
          <label className="flex items-center gap-2 text-[11px] text-slate-200">
            <input type="checkbox" checked={clutterEnabled} onChange={(e) => setClutterEnabled(e.target.checked)} />
            Considerar clutter (floresta/urbano)
          </label>
          <div className="mt-0.5 pl-5 text-[10px] text-slate-400">
            Perda adicional estimada por árvores/construções (ESA WorldCover 2021, 10 m). Aproximação; não substitui medição.
          </div>
        </div>
        {editingLinkId !== null && (
          <div className="col-span-2 flex items-center justify-between rounded border border-amber-500/50 bg-amber-950/40 px-2 py-1 text-[11px] text-amber-200">
            <span className="truncate font-medium">Editando: {editingLinkName}</span>
            <button
              type="button"
              onClick={handleCancelEditLink}
              className="flex items-center gap-0.5 rounded px-1.5 py-0.5 text-[10px] text-amber-200 hover:bg-amber-900/60"
            >
              <X className="h-3 w-3" /> Cancelar edição
            </button>
          </div>
        )}
        {auth.authenticated && (
        <div className="col-span-2 flex flex-wrap gap-1.5">
          <button
            type="button"
            disabled={!result}
            onClick={() => void handleSaveLink(false)}
            className="flex flex-1 items-center justify-center gap-1 rounded bg-sky-600 px-2 py-1.5 font-medium text-white hover:bg-sky-500 disabled:opacity-40"
          >
            <Save className="h-3.5 w-3.5" /> {editingLinkId !== null ? "Atualizar enlace" : "Salvar"}
          </button>
          <button
            type="button"
            disabled={!result}
            onClick={() => void handleSaveLink(true)}
            className="flex items-center justify-center gap-1 rounded border border-slate-700 bg-slate-800 px-2 py-1.5 text-slate-200 hover:bg-slate-700 disabled:opacity-40"
          >
            <Copy className="h-3.5 w-3.5" /> Salvar como cópia
          </button>
          <button
            type="button"
            disabled={!result || exportingPdf}
            onClick={() => void handleExportLinkPdf()}
            className="flex items-center justify-center gap-1 rounded border border-emerald-700 bg-emerald-950/60 px-2 py-1.5 text-emerald-200 hover:bg-emerald-900/60 disabled:opacity-40"
          >
            <FileText className="h-3.5 w-3.5" /> {exportingPdf ? "PDF..." : "Baixar PDF"}
          </button>
        </div>
        )}
      </div>

      {calculating && <div className="text-[11px] text-sky-400">Calculando enlace...</div>}
      {calcErr && <div className="rounded bg-red-950/60 p-2 text-[11px] text-red-300">{calcErr}</div>}

      {/* Perfil de Elevação interativo */}
      <ProfileChart points={result?.profile ?? []} onHoverPoint={onHoverProfilePoint} />

      {/* Veredito de Viabilidade em Campo (UX-2) */}
      {result?.field_verdict && (
        <div
          data-testid="field-verdict-card"
          className={`rounded-lg border p-2.5 ${
            result.field_verdict.status === "bom"
              ? "border-emerald-600/70 bg-emerald-950/40"
              : result.field_verdict.status === "marginal"
              ? "border-amber-600/70 bg-amber-950/40"
              : "border-red-600/70 bg-red-950/40"
          }`}
        >
          <div className="mb-1 flex items-center justify-between gap-2">
            <span className="font-semibold text-slate-200">Veredito de Viabilidade em Campo</span>
            <span
              data-testid="field-verdict-label"
              className={`rounded-full px-2 py-0.5 text-[11px] font-bold ${
                result.field_verdict.status === "bom"
                  ? "bg-emerald-500 text-slate-950"
                  : result.field_verdict.status === "marginal"
                  ? "bg-amber-400 text-slate-950"
                  : "bg-red-500 text-white"
              }`}
            >
              {result.field_verdict.label}
            </span>
          </div>
          <div data-testid="field-verdict-summary" className="text-[11px] text-slate-100">
            {result.field_verdict.summary}
          </div>
          {result.field_verdict.factors.length > 0 && (
            <ul className="mt-1.5 grid grid-cols-1 gap-0.5 text-[10px] text-slate-300 sm:grid-cols-2">
              {result.field_verdict.factors.map((f) => (
                <li key={f.key}>
                  <span
                    className={
                      f.status === "ok"
                        ? "text-emerald-300"
                        : f.status === "ruim"
                        ? "text-red-300"
                        : f.status === "atencao" || f.status === "nao_avaliado"
                        ? "text-amber-300"
                        : "text-slate-400"
                    }
                  >
                    ●
                  </span>{" "}
                  {f.label}: <b>{typeof f.value === "boolean" ? (f.value ? "Livre" : "Obstruída") : f.value === null ? (f.key === "fresnel_clearance_pct" ? "não avaliada" : "—") : String(f.value)}</b>
                  {f.unit ? ` ${f.unit}` : ""}
                  {f.status === "nao_avaliado" && f.detail ? ` — ${f.detail}` : ""}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}

      {/* Cartão de Métricas PT-BR */}
      {result && (
        <div className="rounded-lg border border-slate-800 bg-slate-900/80 p-2.5">
          <div className="mb-2 flex items-center justify-between">
            <span className="font-semibold text-slate-200">Desempenho do Enlace</span>
            <span
              className="rounded-full px-2 py-0.5 text-[11px] font-bold text-slate-950"
              style={{ background: fadeMarginColor(result.fade_margin_db) }}
            >
              Margem de Desvanecimento: {result.fade_margin_db >= 0 ? "+" : ""}{result.fade_margin_db.toFixed(2)} dB
            </span>
          </div>
          <div className="grid grid-cols-2 gap-x-3 gap-y-1 text-[11px]">
            <div>Sinal RX: <b>{result.received_dbm.toFixed(2)} dBm</b> ({result.received_uv.toFixed(2)} µV)</div>
            <div>Distância: <b>{result.distance_km.toFixed(3)} km</b></div>
            <div>EIRP: <b>{result.eirp_w.toFixed(3)} W</b> ({result.eirp_dbm.toFixed(1)} dBm)</div>
            <div>Ganho do Sistema: <b>{result.system_gain_db.toFixed(2)} dB</b></div>
            {((result.tx_antenna_atten_db ?? 0) > 0 || (result.rx_antenna_atten_db ?? 0) > 0) && (
              <div className="col-span-2 text-amber-300">
                Atenuação por desalinhamento: TX <b>-{(result.tx_antenna_atten_db ?? 0).toFixed(2)} dB</b> • RX <b>-{(result.rx_antenna_atten_db ?? 0).toFixed(2)} dB</b>
              </div>
            )}
            <div>Espaço Livre: <b>{result.fspl_db.toFixed(2)} dB</b></div>
            <div>Obstrução: <b>{result.terrain_loss_db.toFixed(2)} dB</b></div>
            <div>Estatística: <b>{result.statistical_loss_db.toFixed(2)} dB</b></div>
            <div>Perda Total: <b>{result.total_path_loss_db.toFixed(2)} dB</b></div>
            {result.clutter_enabled && (
              <div className="col-span-2 text-emerald-300">
                Clutter (WorldCover 2021, 10 m): <b>+{(result.clutter_loss_db ?? 0).toFixed(2)} dB</b>
                {result.clutter_tx_label || result.clutter_rx_label
                  ? ` (TX: ${result.clutter_tx_label ?? "—"} · RX: ${result.clutter_rx_label ?? "—"})`
                  : ""}
              </div>
            )}
            <div>Azimute TN: <b>{result.azimuth_tx_tn.toFixed(2)}°</b> / <b>{result.azimuth_rx_tn.toFixed(2)}°</b></div>
            <div>Tilt TX / RX: <b>{result.tilt_tx_deg.toFixed(2)}°</b> / <b>{result.tilt_rx_deg.toFixed(2)}°</b></div>
          </div>
          {result.warnings.length > 0 && (
            <div className="mt-2 flex flex-col gap-1 rounded bg-amber-950/50 p-1.5 text-[10px] text-amber-300">
              {result.warnings.map((w, i) => (
                <div key={i} className="flex items-center gap-1">
                  <AlertTriangle className="h-3 w-3 shrink-0" /> {w}
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* Enlaces Salvos + Filtros */}
      <div className="rounded-lg border border-slate-800 bg-slate-900/60 p-2.5">
        <div className="mb-1.5 font-semibold text-slate-300">Enlaces Salvos ({filteredLinks.length})</div>
        <div className="mb-2 grid grid-cols-3 gap-1">
          <input value={filterText} onChange={(e) => setFilterText(e.target.value)} placeholder="Texto..." className="rounded border border-slate-700 bg-slate-950 px-1.5 py-1 text-[11px] text-slate-100" />
          <input value={filterFMin} onChange={(e) => setFilterFMin(e.target.value)} placeholder="MHz mín" className="rounded border border-slate-700 bg-slate-950 px-1.5 py-1 text-[11px] text-slate-100" />
          <input value={filterFMax} onChange={(e) => setFilterFMax(e.target.value)} placeholder="MHz máx" className="rounded border border-slate-700 bg-slate-950 px-1.5 py-1 text-[11px] text-slate-100" />
        </div>
        <div className="flex flex-col gap-1">
          {filteredLinks.map((lk) => (
            <div key={lk.id} className="flex items-center justify-between rounded border border-slate-800 bg-slate-950/70 px-2 py-1.5">
              <div className="truncate">
                <div className="flex items-center gap-1.5 font-medium text-slate-100">
                  <span className="h-2 w-2 rounded-full" style={{ background: fadeMarginColor(lk.result?.fade_margin_db ?? 0) }} />
                  <span className="truncate">{lk.name}</span>
                </div>
                <div className="text-[10px] text-slate-400">
                  {lk.freq_mhz} MHz • FM {(lk.result?.fade_margin_db ?? 0).toFixed(1)} dB
                </div>
              </div>
              <div className="flex items-center gap-0.5">
                <VisibilityControl
                  auth={auth}
                  isPublic={lk.is_public}
                  onToggle={async (nextPub) => {
                    const p = lk.params || {};
                    await api.updateLink(lk.id, {
                      ...p,
                      name: lk.name,
                      description: lk.description || "",
                      tx_site_id: lk.tx_site_id,
                      rx_site_id: lk.rx_site_id,
                      freq_mhz: lk.freq_mhz,
                      is_public: nextPub,
                    });
                    await onRefreshLinks();
                  }}
                  onError={(m) => setCalcErr(m)}
                />
                {auth.authenticated && lk.can_write !== false && (
                  <>
                    <button
                      type="button"
                      title="Editar enlace"
                      onClick={() => handleStartEditLink(lk)}
                      className="rounded p-1 text-slate-400 hover:text-sky-400"
                    >
                      <Pencil className="h-3.5 w-3.5" />
                    </button>
                    <button
                      type="button"
                      title="Excluir enlace"
                      onClick={async () => {
                        await api.deleteLink(lk.id);
                        if (editingLinkId === lk.id) handleCancelEditLink();
                        await onRefreshLinks();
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
    </div>
  );
}
