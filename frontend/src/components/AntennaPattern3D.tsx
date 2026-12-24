import { useEffect, useRef, useState } from "react";
import { build3DMeshQuads } from "../lib/antennaGeometry";

interface AntennaPattern3DProps {
  hAtten: number[];
  vAtten: number[] | null;
  azimuthDeg?: number;
  tiltDeg?: number;
}

export function AntennaPattern3D({
  hAtten,
  vAtten,
  azimuthDeg = 0,
  tiltDeg = 0,
}: AntennaPattern3DProps) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const [yawDeg, setYawDeg] = useState(35);
  const [pitchDeg, setPitchDeg] = useState(25);
  const [zoom, setZoom] = useState(1.0);
  const dragRef = useRef<{ x: number; y: number; yaw: number; pitch: number } | null>(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const width = canvas.width;
    const height = canvas.height;
    ctx.fillStyle = "#020617";
    ctx.fillRect(0, 0, width, height);

    const quads = build3DMeshQuads(hAtten, vAtten, {
      yawDeg,
      pitchDeg,
      zoom,
      width,
      height,
      antennaAzDeg: azimuthDeg,
      tiltDeg,
      nAz: 36,
      nEl: 18,
    });

    ctx.lineWidth = 0.45;
    ctx.strokeStyle = "rgba(15,23,42,0.55)";
    for (const q of quads) {
      ctx.beginPath();
      ctx.moveTo(q.points[0][0], q.points[0][1]);
      ctx.lineTo(q.points[1][0], q.points[1][1]);
      ctx.lineTo(q.points[2][0], q.points[2][1]);
      ctx.lineTo(q.points[3][0], q.points[3][1]);
      ctx.closePath();
      ctx.fillStyle = q.color;
      ctx.fill();
      ctx.stroke();
    }

    // Legenda de escala de cor no rodapé do canvas
    ctx.fillStyle = "#94a3b8";
    ctx.font = "10px sans-serif";
    ctx.fillText("0 dB (pico)", 8, height - 8);
    ctx.fillText("-40 dB", width - 42, height - 8);
  }, [hAtten, vAtten, yawDeg, pitchDeg, zoom, azimuthDeg, tiltDeg]);

  return (
    <div className="rounded-lg border border-slate-800 bg-slate-950/90 p-2">
      <div className="mb-1.5 flex items-center justify-between gap-1">
        <span className="text-[11px] font-semibold text-slate-200">Diagrama 3D (arraste para girar)</span>
        <div className="flex gap-1 text-[10px]">
          <button
            type="button"
            onClick={() => { setYawDeg(35); setPitchDeg(25); setZoom(1.0); }}
            className="rounded border border-slate-700 bg-slate-900 px-1.5 py-0.5 text-slate-200 hover:bg-slate-800"
          >
            Isométrica
          </button>
          <button
            type="button"
            onClick={() => { setYawDeg(0); setPitchDeg(88); setZoom(1.0); }}
            className="rounded border border-slate-700 bg-slate-900 px-1.5 py-0.5 text-slate-200 hover:bg-slate-800"
          >
            Topo (H)
          </button>
          <button
            type="button"
            onClick={() => { setYawDeg(90); setPitchDeg(0); setZoom(1.0); }}
            className="rounded border border-slate-700 bg-slate-900 px-1.5 py-0.5 text-slate-200 hover:bg-slate-800"
          >
            Lateral (V)
          </button>
        </div>
      </div>

      <canvas
        ref={canvasRef}
        data-testid="antenna-3d-canvas"
        width={336}
        height={220}
        onMouseDown={(e) => {
          dragRef.current = { x: e.clientX, y: e.clientY, yaw: yawDeg, pitch: pitchDeg };
        }}
        onMouseMove={(e) => {
          if (!dragRef.current) return;
          const dx = e.clientX - dragRef.current.x;
          const dy = e.clientY - dragRef.current.y;
          setYawDeg(dragRef.current.yaw + dx * 0.6);
          setPitchDeg(Math.max(-89, Math.min(89, dragRef.current.pitch + dy * 0.5)));
        }}
        onMouseUp={() => { dragRef.current = null; }}
        onMouseLeave={() => { dragRef.current = null; }}
        onWheel={(e) => {
          e.preventDefault();
          setZoom((z) => Math.max(0.6, Math.min(1.8, z + (e.deltaY < 0 ? 0.1 : -0.1))));
        }}
        className="w-full cursor-grab rounded border border-slate-800 active:cursor-grabbing"
      />

      <div className="mt-1.5 flex items-center justify-between text-[10px] text-slate-400">
        <div className="flex items-center gap-1">
          <span>Escala:</span>
          <span className="inline-block h-2 w-16 rounded" style={{ background: "linear-gradient(90deg, #ef4444, #eab308, #06b6d4, #1e3a8a)" }} />
        </div>
        <div className="flex items-center gap-1">
          <button type="button" onClick={() => setZoom((z) => Math.max(0.6, z - 0.15))} className="rounded border border-slate-700 px-1.5">-</button>
          <span>{Math.round(zoom * 100)}%</span>
          <button type="button" onClick={() => setZoom((z) => Math.min(1.8, z + 0.15))} className="rounded border border-slate-700 px-1.5">+</button>
        </div>
      </div>

      {!vAtten && (
        <div className="mt-1.5 rounded border border-amber-700/50 bg-amber-950/30 px-2 py-1 text-[10px] text-amber-200">
          Este arquivo .ant possui apenas o plano horizontal; o plano vertical no 3D usa estimativa visual suave.
        </div>
      )}
    </div>
  );
}
