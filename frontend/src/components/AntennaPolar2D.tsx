import { useMemo, useState } from "react";
import { attenToRadius, sampleHorizontalAtten, sampleVerticalAtten } from "../lib/antennaGeometry";

interface AntennaPolar2DProps {
  hAtten: number[];
  vAtten: number[] | null;
  nominalGainDbi?: number;
  azimuthDeg?: number;
  tiltDeg?: number;
  compact?: boolean;
}

const RINGS_DB = [0, 3, 10, 20, 30];

export function AntennaPolar2D({
  hAtten,
  vAtten,
  nominalGainDbi = 0,
  azimuthDeg = 0,
  tiltDeg = 0,
  compact = false,
}: AntennaPolar2DProps) {
  const [hoverH, setHoverH] = useState<{ deg: number; atten: number } | null>(null);
  const [hoverV, setHoverV] = useState<{ deg: number; atten: number } | null>(null);

  const size = compact ? 120 : 168;
  const cx = size / 2;
  const cy = size / 2;
  const R = size * 0.41;

  const hPath = useMemo(() => {
    const pts: string[] = [];
    for (let az = 0; az < 360; az += 2) {
      const att = sampleHorizontalAtten(hAtten, az, azimuthDeg);
      const r = attenToRadius(att) * R;
      // 0° = Norte (topo), sentido horário
      const rad = ((az - 90) * Math.PI) / 180;
      const x = cx + r * Math.cos(rad);
      const y = cy + r * Math.sin(rad);
      pts.push((az === 0 ? "M" : "L") + x.toFixed(2) + "," + y.toFixed(2));
    }
    return pts.join(" ") + " Z";
  }, [hAtten, azimuthDeg, cx, cy, R]);

  const vPath = useMemo(() => {
    const pts: string[] = [];
    // Plano vertical: elevação -90° (baixo) .. 0° (direita) .. +90° (topo)
    for (let i = 0; i <= 180; i += 2) {
      const elev = -90 + i;
      const att = sampleVerticalAtten(vAtten, elev, tiltDeg);
      const r = attenToRadius(att) * R;
      const rad = (-elev * Math.PI) / 180;
      const x = cx + r * Math.cos(rad);
      const y = cy + r * Math.sin(rad);
      pts.push((i === 0 ? "M" : "L") + x.toFixed(2) + "," + y.toFixed(2));
    }
    // Espelha no lado traseiro para fechar o diagrama lateral
    for (let i = 180; i >= 0; i -= 2) {
      const elev = -90 + i;
      const att = sampleVerticalAtten(vAtten, elev, tiltDeg) + sampleHorizontalAtten(hAtten, 180, 0);
      const r = attenToRadius(att) * R;
      const rad = Math.PI + (elev * Math.PI) / 180;
      const x = cx + r * Math.cos(rad);
      const y = cy + r * Math.sin(rad);
      pts.push("L" + x.toFixed(2) + "," + y.toFixed(2));
    }
    return pts.join(" ") + " Z";
  }, [hAtten, vAtten, tiltDeg, cx, cy, R]);

  function handleMoveH(e: React.MouseEvent<SVGSVGElement>) {
    const rect = e.currentTarget.getBoundingClientRect();
    const dx = e.clientX - rect.left - cx;
    const dy = e.clientY - rect.top - cy;
    let deg = (Math.atan2(dy, dx) * 180) / Math.PI + 90;
    deg = ((deg % 360) + 360) % 360;
    const atten = sampleHorizontalAtten(hAtten, deg, azimuthDeg);
    setHoverH({ deg: Math.round(deg), atten });
  }

  function handleMoveV(e: React.MouseEvent<SVGSVGElement>) {
    const rect = e.currentTarget.getBoundingClientRect();
    const dx = e.clientX - rect.left - cx;
    const dy = e.clientY - rect.top - cy;
    let elev = (-Math.atan2(dy, Math.abs(dx) < 1e-3 ? 1e-3 : Math.abs(dx)) * 180) / Math.PI;
    elev = Math.max(-90, Math.min(90, elev));
    const atten = sampleVerticalAtten(vAtten, elev, tiltDeg);
    setHoverV({ deg: Math.round(elev), atten });
  }

  if (compact) {
    return (
      <div className="flex flex-col items-center">
        <svg
          data-testid="antenna-polar-h-mini"
          width={size}
          height={size}
          viewBox={"0 0 " + size + " " + size}
          className="rounded border border-slate-800 bg-slate-950"
        >
          {RINGS_DB.map((db) => (
            <circle
              key={db}
              cx={cx}
              cy={cy}
              r={attenToRadius(db) * R}
              fill="none"
              stroke={db === 3 ? "#f59e0b" : "#334155"}
              strokeDasharray={db === 3 ? "3 2" : undefined}
              strokeWidth={db === 3 ? 1.1 : 0.7}
            />
          ))}
          <path d={hPath} fill="rgba(56,189,248,0.28)" stroke="#38bdf8" strokeWidth={1.6} />
        </svg>
      </div>
    );
  }

  return (
    <div className="grid grid-cols-2 gap-2">
      {/* Plano Horizontal */}
      <div className="flex flex-col items-center rounded-lg border border-slate-800 bg-slate-950/90 p-2">
        <div className="mb-1 text-[10px] font-semibold text-sky-300">Horizontal (Azimute)</div>
        <svg
          data-testid="antenna-polar-h"
          width={size}
          height={size}
          viewBox={"0 0 " + size + " " + size}
          onMouseMove={handleMoveH}
          onMouseLeave={() => setHoverH(null)}
          className="cursor-crosshair"
        >
          {RINGS_DB.map((db) => (
            <circle
              key={db}
              cx={cx}
              cy={cy}
              r={attenToRadius(db) * R}
              fill="none"
              stroke={db === 3 ? "#f59e0b" : "#334155"}
              strokeDasharray={db === 3 ? "3 2" : undefined}
              strokeWidth={db === 3 ? 1.2 : 0.8}
            />
          ))}
          <line x1={cx} y1={cy - R} x2={cx} y2={cy + R} stroke="#1e293b" strokeWidth={0.8} />
          <line x1={cx - R} y1={cy} x2={cx + R} y2={cy} stroke="#1e293b" strokeWidth={0.8} />
          <text x={cx} y={10} textAnchor="middle" fill="#94a3b8" fontSize="9">0° N</text>
          <text x={size - 10} y={cy + 3} textAnchor="end" fill="#94a3b8" fontSize="9">90°</text>
          <text x={cx} y={size - 3} textAnchor="middle" fill="#94a3b8" fontSize="9">180°</text>
          <text x={10} y={cy + 3} textAnchor="start" fill="#94a3b8" fontSize="9">270°</text>
          <path data-testid="antenna-polar-h-path" d={hPath} fill="rgba(56,189,248,0.28)" stroke="#38bdf8" strokeWidth={1.8} />
        </svg>
        <div className="mt-1 h-4 text-[10px] text-slate-300">
          {hoverH
            ? hoverH.deg + "° • -" + hoverH.atten.toFixed(1) + " dB • " + (nominalGainDbi - hoverH.atten).toFixed(1) + " dBi"
            : "Anéis: 0 / -3 / -10 / -20 / -30 dB"}
        </div>
      </div>

      {/* Plano Vertical */}
      <div className="flex flex-col items-center rounded-lg border border-slate-800 bg-slate-950/90 p-2">
        <div className="mb-1 text-[10px] font-semibold text-emerald-300">
          Vertical (Elevação){!vAtten ? " • est." : ""}
        </div>
        <svg
          data-testid="antenna-polar-v"
          width={size}
          height={size}
          viewBox={"0 0 " + size + " " + size}
          onMouseMove={handleMoveV}
          onMouseLeave={() => setHoverV(null)}
          className="cursor-crosshair"
        >
          {RINGS_DB.map((db) => (
            <circle
              key={db}
              cx={cx}
              cy={cy}
              r={attenToRadius(db) * R}
              fill="none"
              stroke={db === 3 ? "#f59e0b" : "#334155"}
              strokeDasharray={db === 3 ? "3 2" : undefined}
              strokeWidth={db === 3 ? 1.2 : 0.8}
            />
          ))}
          <line x1={cx} y1={cy - R} x2={cx} y2={cy + R} stroke="#1e293b" strokeWidth={0.8} />
          <line x1={cx - R} y1={cy} x2={cx + R} y2={cy} stroke="#1e293b" strokeWidth={0.8} />
          <text x={cx} y={10} textAnchor="middle" fill="#94a3b8" fontSize="9">+90°</text>
          <text x={size - 6} y={cy + 3} textAnchor="end" fill="#94a3b8" fontSize="9">0°</text>
          <text x={cx} y={size - 3} textAnchor="middle" fill="#94a3b8" fontSize="9">-90°</text>
          <path data-testid="antenna-polar-v-path" d={vPath} fill="rgba(52,211,153,0.28)" stroke="#34d399" strokeWidth={1.8} />
        </svg>
        <div className="mt-1 h-4 text-[10px] text-slate-300">
          {hoverV
            ? (hoverV.deg >= 0 ? "+" : "") + hoverV.deg + "° • -" + hoverV.atten.toFixed(1) + " dB • " + (nominalGainDbi - hoverV.atten).toFixed(1) + " dBi"
            : "HPBW (-3 dB) em âmbar"}
        </div>
      </div>
    </div>
  );
}
