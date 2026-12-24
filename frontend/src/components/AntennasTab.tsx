import { useMemo, useState } from "react";
import { Upload, Download, Trash2, Save, AlertTriangle } from "lucide-react";
import { api } from "../lib/api";
import type { AntennaRecord, AuthCapabilities, BuiltinAntennaRecord } from "../types";
import { VisibilityControl } from "./VisibilityControl";
import { AntennaPolar2D } from "./AntennaPolar2D";
import { AntennaPattern3D } from "./AntennaPattern3D";

interface AntennasTabProps {
  auth: AuthCapabilities;
  antennas: AntennaRecord[];
  builtins: BuiltinAntennaRecord[];
  onRefreshAntennas: () => Promise<void>;
}

export function AntennasTab({ auth, antennas, builtins, onRefreshAntennas }: AntennasTabProps) {
  const [selectedKey, setSelectedKey] = useState<string>(
    antennas.length > 0 ? "custom:" + antennas[0].id : "builtin:yagi"
  );
  const [previewAz, setPreviewAz] = useState(0);
  const [previewTilt, setPreviewTilt] = useState(0);

  // Upload
  const [uploadName, setUploadName] = useState("");
  const [uploadGain, setUploadGain] = useState("12");
  const [uploadDesc, setUploadDesc] = useState("");
  const [uploading, setUploading] = useState(false);
  const [uploadErr, setUploadErr] = useState<string | null>(null);
  const [dragActive, setDragActive] = useState(false);

  // Edição inline de antena customizada
  const [editName, setEditName] = useState("");
  const [editGain, setEditGain] = useState("");
  const [editDesc, setEditDesc] = useState("");
  const [savingEdit, setSavingEdit] = useState(false);

  const activeItem = useMemo(() => {
    if (selectedKey.startsWith("custom:")) {
      const id = Number(selectedKey.slice(7));
      const found = antennas.find((a) => a.id === id);
      if (found) return { kind: "custom" as const, data: found };
    }
    if (selectedKey.startsWith("builtin:")) {
      const k = selectedKey.slice(8);
      const found = builtins.find((b) => b.key === k);
      if (found) return { kind: "builtin" as const, data: found };
    }
    if (antennas.length > 0) return { kind: "custom" as const, data: antennas[0] };
    if (builtins.length > 0) return { kind: "builtin" as const, data: builtins[0] };
    return null;
  }, [selectedKey, antennas, builtins]);

  function selectCustom(a: AntennaRecord) {
    setSelectedKey("custom:" + a.id);
    setEditName(a.name);
    setEditGain(String(a.nominal_gain_dbi));
    setEditDesc(a.description || "");
  }

  async function handleFileUpload(file: File | null) {
    if (!file) return;
    setUploading(true);
    setUploadErr(null);
    try {
      const gainNum = parseFloat(uploadGain);
      const created = await api.uploadAntenna(
        file,
        uploadName.trim() || undefined,
        uploadDesc.trim() || undefined,
        Number.isFinite(gainNum) ? gainNum : 0
      );
      await onRefreshAntennas();
      selectCustom(created);
      setUploadName("");
      setUploadDesc("");
    } catch (e) {
      setUploadErr(e instanceof Error ? e.message : "Erro ao importar arquivo .ant");
    } finally {
      setUploading(false);
    }
  }

  async function handleSaveEdit(id: number) {
    setSavingEdit(true);
    try {
      const gainNum = parseFloat(editGain);
      await api.patchAntenna(id, {
        name: editName.trim() || undefined,
        description: editDesc,
        nominal_gain_dbi: Number.isFinite(gainNum) ? gainNum : undefined,
      });
      await onRefreshAntennas();
    } finally {
      setSavingEdit(false);
    }
  }

  return (
    <div className="flex flex-col gap-3 p-3 text-xs">
      {/* Upload drag-and-drop de .ant */}
      {auth.authenticated && (
      <div
        onDragOver={(e) => { e.preventDefault(); setDragActive(true); }}
        onDragLeave={() => setDragActive(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDragActive(false);
          const f = e.dataTransfer.files?.[0] ?? null;
          void handleFileUpload(f);
        }}
        className={"rounded-lg border border-dashed p-2.5 " + (dragActive ? "border-sky-400 bg-sky-950/30" : "border-slate-700 bg-slate-900/70")}
      >
        <div className="mb-1.5 font-semibold text-slate-200">Importar Antena (.ant Radio Mobile)</div>
        <div className="mb-1.5 grid grid-cols-3 gap-1.5">
          <input
            value={uploadName}
            onChange={(e) => setUploadName(e.target.value)}
            placeholder="Nome (opcional)"
            className="col-span-2 rounded border border-slate-700 bg-slate-950 px-2 py-1 text-[11px] text-slate-100"
          />
          <input
            type="number"
            step="0.1"
            value={uploadGain}
            onChange={(e) => setUploadGain(e.target.value)}
            placeholder="dBi"
            title="Ganho nominal (dBi)"
            className="rounded border border-slate-700 bg-slate-950 px-2 py-1 text-[11px] text-slate-100"
          />
        </div>
        <input
          value={uploadDesc}
          onChange={(e) => setUploadDesc(e.target.value)}
          placeholder="Descrição (opcional)"
          className="mb-2 w-full rounded border border-slate-700 bg-slate-950 px-2 py-1 text-[11px] text-slate-100"
        />
        <label className="flex cursor-pointer items-center justify-center gap-1.5 rounded bg-sky-600 py-1.5 text-xs font-medium text-white hover:bg-sky-500">
          <Upload className="h-3.5 w-3.5" />
          <span>{uploading ? "Importando..." : "Escolher ou arrastar arquivo .ant"}</span>
          <input
            data-testid="antenna-file-input"
            type="file"
            accept=".ant,.txt"
            className="hidden"
            onChange={(e) => {
              const f = e.target.files?.[0] ?? null;
              void handleFileUpload(f);
              e.target.value = "";
            }}
          />
        </label>
        <div className="mt-1 text-[10px] text-slate-400">
          Formatos aceitos: 360 (H), 541 (H+V) ou 720 (H+V 360°) • máx. 512 KB
        </div>
        {uploadErr && <div className="mt-1 text-[11px] text-red-400">{uploadErr}</div>}
      </div>
      )}

      {/* Visualizador 2D + 3D da antena selecionada */}
      {activeItem && (
        <div className="flex flex-col gap-2 rounded-lg border border-sky-800/70 bg-slate-900/90 p-2.5">
          <div className="flex items-center justify-between gap-2">
            <div className="min-w-0">
              <div className="truncate font-semibold text-sky-300">{activeItem.data.name}</div>
              <div className="text-[10px] text-slate-400">
                {activeItem.kind === "builtin" ? "Padrão embutido" : "Formato: " + activeItem.data.source_format}
                {" • Ganho: " + activeItem.data.nominal_gain_dbi + " dBi"}
              </div>
            </div>
            {activeItem.kind === "custom" && (
              <a
                href={"/api/antennas/" + activeItem.data.id + "/download.ant"}
                download={"antena_" + activeItem.data.id + ".ant"}
                className="inline-flex shrink-0 items-center gap-1 rounded border border-slate-700 bg-slate-800 px-2 py-1 text-[10px] text-slate-200 hover:bg-slate-700"
              >
                <Download className="h-3 w-3" /> .ant
              </a>
            )}
          </div>

          {/* Métricas */}
          <div className="grid grid-cols-4 gap-1 text-center text-[10px]">
            <div className="rounded border border-slate-800 bg-slate-950/70 p-1">
              <div className="text-slate-400">HPBW H</div>
              <div className="font-semibold text-slate-100">{activeItem.data.hpbw_h_deg.toFixed(1)}°</div>
            </div>
            <div className="rounded border border-slate-800 bg-slate-950/70 p-1">
              <div className="text-slate-400">HPBW V</div>
              <div className="font-semibold text-slate-100">
                {activeItem.data.hpbw_v_deg !== null ? activeItem.data.hpbw_v_deg.toFixed(1) + "°" : "—"}
              </div>
            </div>
            <div className="rounded border border-slate-800 bg-slate-950/70 p-1">
              <div className="text-slate-400">F/B</div>
              <div className="font-semibold text-slate-100">{activeItem.data.front_to_back_db.toFixed(1)} dB</div>
            </div>
            <div className="rounded border border-slate-800 bg-slate-950/70 p-1">
              <div className="text-slate-400">Aten. Máx.</div>
              <div className="font-semibold text-slate-100">{activeItem.data.max_atten_db.toFixed(1)} dB</div>
            </div>
          </div>

          {/* Sliders de azimute e tilt ao vivo */}
          <div className="grid grid-cols-2 gap-2 text-[10px] text-slate-300">
            <label className="flex flex-col gap-0.5">
              <span>Azimute: <b>{previewAz}°</b></span>
              <input
                data-testid="antenna-az-slider"
                type="range"
                min={0}
                max={359}
                value={previewAz}
                onChange={(e) => setPreviewAz(Number(e.target.value))}
              />
            </label>
            <label className="flex flex-col gap-0.5">
              <span>Tilt: <b>{previewTilt}°</b> (neg. = downtilt)</span>
              <input
                type="range"
                min={-30}
                max={30}
                value={previewTilt}
                onChange={(e) => setPreviewTilt(Number(e.target.value))}
              />
            </label>
          </div>

          <AntennaPolar2D
            hAtten={activeItem.data.h_atten_db}
            vAtten={activeItem.data.v_atten_db}
            nominalGainDbi={activeItem.data.nominal_gain_dbi}
            azimuthDeg={previewAz}
            tiltDeg={previewTilt}
          />

          <AntennaPattern3D
            hAtten={activeItem.data.h_atten_db}
            vAtten={activeItem.data.v_atten_db}
            azimuthDeg={previewAz}
            tiltDeg={previewTilt}
          />

          {activeItem.data.warnings.length > 0 && (
            <div className="space-y-1 rounded border border-amber-700/50 bg-amber-950/30 p-1.5 text-[10px] text-amber-200">
              {activeItem.data.warnings.map((w, i) => (
                <div key={i} className="flex items-start gap-1">
                  <AlertTriangle className="mt-0.5 h-3 w-3 shrink-0 text-amber-400" />
                  <span>{w}</span>
                </div>
              ))}
            </div>
          )}

          {/* Edição inline para antenas customizadas */}
          {activeItem.kind === "custom" && auth.authenticated && activeItem.data.can_write !== false && (
            <div className="mt-1 space-y-1.5 border-t border-slate-800 pt-2">
              <div className="text-[10px] font-semibold text-slate-300">Editar metadados</div>
              <div className="grid grid-cols-3 gap-1">
                <input
                  value={editName}
                  onChange={(e) => setEditName(e.target.value)}
                  placeholder="Nome"
                  className="col-span-2 rounded border border-slate-700 bg-slate-950 px-2 py-1 text-[11px] text-slate-100"
                />
                <input
                  type="number"
                  step="0.1"
                  value={editGain}
                  onChange={(e) => setEditGain(e.target.value)}
                  placeholder="dBi"
                  className="rounded border border-slate-700 bg-slate-950 px-2 py-1 text-[11px] text-slate-100"
                />
              </div>
              <input
                value={editDesc}
                onChange={(e) => setEditDesc(e.target.value)}
                placeholder="Descrição"
                className="w-full rounded border border-slate-700 bg-slate-950 px-2 py-1 text-[11px] text-slate-100"
              />
              <button
                type="button"
                disabled={savingEdit}
                onClick={() => void handleSaveEdit(activeItem.data.id)}
                className="inline-flex items-center gap-1 rounded bg-slate-800 px-2.5 py-1 text-[11px] text-slate-100 hover:bg-slate-700"
              >
                <Save className="h-3 w-3" /> {savingEdit ? "Salvando..." : "Salvar alterações"}
              </button>
            </div>
          )}
        </div>
      )}

      {/* Lista: Minhas antenas (.ant) */}
      <div className="rounded-lg border border-slate-800 bg-slate-900/60 p-2.5">
        <div className="mb-1.5 font-semibold text-slate-300">Minhas antenas (.ant) ({antennas.length})</div>
        {antennas.length === 0 ? (
          <div className="text-[11px] text-slate-500">Nenhuma antena .ant importada ainda.</div>
        ) : (
          <div className="flex flex-col gap-1">
            {antennas.map((a) => (
              <div
                key={a.id}
                onClick={() => selectCustom(a)}
                className={"flex cursor-pointer items-center justify-between rounded border px-2 py-1.5 " + (selectedKey === "custom:" + a.id ? "border-sky-500 bg-sky-950/40" : "border-slate-800 bg-slate-950/70 hover:border-slate-700")}
              >
                <div className="min-w-0 flex-1">
                  <div className="truncate font-medium text-slate-100">{a.name}</div>
                  <div className="text-[10px] text-slate-400">
                    {a.nominal_gain_dbi} dBi • HPBW {a.hpbw_h_deg.toFixed(0)}° • F/B {a.front_to_back_db.toFixed(1)} dB
                  </div>
                </div>
                <div className="flex items-center gap-1">
                  <VisibilityControl
                    auth={auth}
                    isPublic={a.is_public}
                    onToggle={async (nextPub) => {
                      await api.patchAntenna(a.id, { is_public: nextPub });
                      await onRefreshAntennas();
                    }}
                    onError={(m) => setUploadErr(m)}
                  />
                  {auth.authenticated && a.can_write !== false && (
                    <button
                      type="button"
                      title="Excluir antena"
                      onClick={async (e) => {
                        e.stopPropagation();
                        await api.deleteAntenna(a.id);
                        if (selectedKey === "custom:" + a.id) setSelectedKey("builtin:yagi");
                        await onRefreshAntennas();
                      }}
                      className="rounded p-1 text-slate-400 hover:text-red-400"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  )}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Lista: Padrões embutidos */}
      <div className="rounded-lg border border-slate-800 bg-slate-900/60 p-2.5">
        <div className="mb-1.5 font-semibold text-slate-300">Padrões embutidos ({builtins.length})</div>
        <div className="flex flex-col gap-1">
          {builtins.map((b) => (
            <button
              key={b.key}
              type="button"
              onClick={() => setSelectedKey("builtin:" + b.key)}
              className={"flex w-full items-center justify-between rounded border px-2 py-1.5 text-left " + (selectedKey === "builtin:" + b.key ? "border-sky-500 bg-sky-950/40" : "border-slate-800 bg-slate-950/70 hover:border-slate-700")}
            >
              <div className="min-w-0">
                <div className="truncate font-medium text-slate-100">{b.name}</div>
                <div className="text-[10px] text-slate-400">
                  HPBW H {b.hpbw_h_deg.toFixed(0)}° • F/B {b.front_to_back_db.toFixed(1)} dB
                </div>
              </div>
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}
