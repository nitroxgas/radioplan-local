import { useMemo, useState } from "react";
import type { ProfilePoint } from "../types";

interface ProfileChartProps {
  points: ProfilePoint[];
  onHoverPoint: (pt: ProfilePoint | null) => void;
}

export function ProfileChart({ points, onHoverPoint }: ProfileChartProps) {
  const [hoverIdx, setHoverIdx] = useState<number | null>(null);

  const geom = useMemo(() => {
    if (points.length < 2) return null;
    const W = 540;
    const H = 200;
    const padL = 42;
    const padR = 12;
    const padT = 14;
    const padB = 26;
    const plotW = W - padL - padR;
    const plotH = H - padT - padB;
    const maxD = points[points.length - 1].distance_m || 1;

    let minY = Infinity;
    let maxY = -Infinity;
    for (const p of points) {
      const eff = p.terrain_m + p.bulge_m;
      const top = p.los_height_m + p.fresnel_radius_m;
      const bot = p.los_height_m - p.fresnel_radius_m;
      minY = Math.min(minY, eff, bot, p.los_height_m);
      maxY = Math.max(maxY, eff, top, p.los_height_m);
    }
    const span = Math.max(10, maxY - minY);
    minY -= span * 0.08;
    maxY += span * 0.08;

    const sx = (d: number) => padL + (d / maxD) * plotW;
    const sy = (h: number) => padT + plotH - ((h - minY) / (maxY - minY)) * plotH;

    const terrainPts = points.map((p) => `${sx(p.distance_m).toFixed(1)},${sy(p.terrain_m + p.bulge_m).toFixed(1)}`);
    const terrainArea = `M ${sx(0).toFixed(1)},${(padT + plotH).toFixed(1)} L ${terrainPts.join(" L ")} L ${sx(maxD).toFixed(1)},${(padT + plotH).toFixed(1)} Z`;
    const terrainLine = `M ${terrainPts.join(" L ")}`;
    const losLine = `M ${sx(0).toFixed(1)},${sy(points[0].los_height_m).toFixed(1)} L ${sx(maxD).toFixed(1)},${sy(points[points.length - 1].los_height_m).toFixed(1)}`;

    const f100Bot = `M ${points.map((p) => `${sx(p.distance_m).toFixed(1)},${sy(p.los_height_m - p.fresnel_radius_m).toFixed(1)}`).join(" L ")}`;
    const f100Top = `M ${points.map((p) => `${sx(p.distance_m).toFixed(1)},${sy(p.los_height_m + p.fresnel_radius_m).toFixed(1)}`).join(" L ")}`;
    const f60Bot = `M ${points.map((p) => `${sx(p.distance_m).toFixed(1)},${sy(p.los_height_m - 0.6 * p.fresnel_radius_m).toFixed(1)}`).join(" L ")}`;

    const obstructedSegments: string[] = [];
    let curSeg: string[] = [];
    for (const p of points) {
      const obstructed = p.clearance_m < 0 || (p.clearance_pct !== null && p.clearance_pct < 60);
      if (obstructed) {
        curSeg.push(`${sx(p.distance_m).toFixed(1)},${sy(p.terrain_m + p.bulge_m).toFixed(1)}`);
      } else if (curSeg.length > 0) {
        if (curSeg.length >= 2) obstructedSegments.push(`M ${curSeg.join(" L ")}`);
        curSeg = [];
      }
    }
    if (curSeg.length >= 2) obstructedSegments.push(`M ${curSeg.join(" L ")}`);

    return {
      W,
      H,
      padL,
      padR,
      padT,
      padB,
      plotW,
      plotH,
      maxD,
      minY,
      maxY,
      sx,
      sy,
      terrainArea,
      terrainLine,
      losLine,
      f100Bot,
      f100Top,
      f60Bot,
      obstructedSegments,
    };
  }, [points]);

  if (!geom) {
    return (
      <div className="rounded border border-slate-800 bg-slate-900/60 p-3 text-xs text-slate-400">
        Selecione TX e RX para ver o perfil de elevação e 1ª Zona de Fresnel.
      </div>
    );
  }

  const activePt = hoverIdx !== null ? points[hoverIdx] : null;

  return (
    <div className="rounded border border-slate-800 bg-slate-950/90 p-2">
      <div className="mb-1 flex items-center justify-between text-[11px] text-slate-400">
        <span>Perfil de Elevação (k=4/3, LoS, Fresnel 100% e 60%)</span>
        <span className="flex items-center gap-2">
          <span className="inline-flex items-center gap-1"><span className="h-2 w-2 rounded-full bg-sky-400" />LoS</span>
          <span className="inline-flex items-center gap-1"><span className="h-2 w-2 rounded-full bg-amber-400" />F60%</span>
          <span className="inline-flex items-center gap-1"><span className="h-2 w-2 rounded-full bg-red-500" />Obstrução</span>
        </span>
      </div>
      <svg
        viewBox={`0 0 ${geom.W} ${geom.H}`}
        className="w-full select-none"
        onMouseLeave={() => {
          setHoverIdx(null);
          onHoverPoint(null);
        }}
        onMouseMove={(e) => {
          const rect = e.currentTarget.getBoundingClientRect();
          const xSvg = ((e.clientX - rect.left) / rect.width) * geom.W;
          const frac = Math.max(0, Math.min(1, (xSvg - geom.padL) / geom.plotW));
          const idx = Math.round(frac * (points.length - 1));
          setHoverIdx(idx);
          onHoverPoint(points[idx]);
        }}
      >
        {/* Grade horizontal */}
        {[0, 0.25, 0.5, 0.75, 1].map((f) => {
          const y = geom.padT + geom.plotH * f;
          const elevVal = geom.maxY - (geom.maxY - geom.minY) * f;
          return (
            <g key={f}>
              <line x1={geom.padL} y1={y} x2={geom.W - geom.padR} y2={y} stroke="#1e293b" strokeWidth={1} />
              <text x={geom.padL - 4} y={y + 3} textAnchor="end" fill="#64748b" fontSize={9}>
                {Math.round(elevVal)}m
              </text>
            </g>
          );
        })}

        {/* Terreno */}
        <path d={geom.terrainArea} fill="#334155" fillOpacity={0.75} />
        <path d={geom.terrainLine} fill="none" stroke="#94a3b8" strokeWidth={1.5} />

        {/* Obstruções em vermelho */}
        {geom.obstructedSegments.map((d, i) => (
          <path key={i} d={d} fill="none" stroke="#ef4444" strokeWidth={2.5} />
        ))}

        {/* Fresnel 100% e 60% */}
        <path d={geom.f100Top} fill="none" stroke="#38bdf8" strokeWidth={0.9} strokeDasharray="3 3" strokeOpacity={0.55} />
        <path d={geom.f100Bot} fill="none" stroke="#38bdf8" strokeWidth={1.1} strokeDasharray="4 3" />
        <path d={geom.f60Bot} fill="none" stroke="#f59e0b" strokeWidth={1.2} strokeDasharray="2 2" />

        {/* LoS */}
        <path d={geom.losLine} fill="none" stroke="#38bdf8" strokeWidth={1.8} />

        {/* Eixo X */}
        {[0, 0.5, 1].map((f) => {
          const x = geom.padL + geom.plotW * f;
          const dKm = (geom.maxD * f) / 1000;
          return (
            <text key={f} x={x} y={geom.H - 6} textAnchor={f === 0 ? "start" : f === 1 ? "end" : "middle"} fill="#64748b" fontSize={9}>
              {dKm.toFixed(2)} km
            </text>
          );
        })}

        {/* Cursor ativo */}
        {activePt && (
          <g>
            <line
              x1={geom.sx(activePt.distance_m)}
              y1={geom.padT}
              x2={geom.sx(activePt.distance_m)}
              y2={geom.padT + geom.plotH}
              stroke="#e2e8f0"
              strokeWidth={1}
              strokeDasharray="2 2"
            />
            <circle
              cx={geom.sx(activePt.distance_m)}
              cy={geom.sy(activePt.terrain_m + activePt.bulge_m)}
              r={3.5}
              fill="#ef4444"
              stroke="#ffffff"
              strokeWidth={1}
            />
          </g>
        )}
      </svg>

      {activePt && (
        <div className="mt-1 flex flex-wrap gap-x-3 gap-y-0.5 rounded bg-slate-900 px-2 py-1 text-[11px] text-slate-200">
          <span>Dist: <b>{(activePt.distance_m / 1000).toFixed(2)} km</b></span>
          <span>Terreno: <b>{activePt.terrain_m.toFixed(1)} m</b></span>
          <span>Folga: <b className={activePt.clearance_m < 0 ? "text-red-400" : "text-emerald-400"}>{activePt.clearance_m.toFixed(1)} m</b></span>
          {activePt.clearance_pct !== null && (
            <span>F1: <b className={activePt.clearance_pct < 60 ? "text-amber-400" : "text-emerald-400"}>{activePt.clearance_pct.toFixed(0)}%</b></span>
          )}
        </div>
      )}
    </div>
  );
}
