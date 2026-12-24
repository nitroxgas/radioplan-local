import type maplibregl from "maplibre-gl";
import {
  computeMetricScaleBar,
  isPixelArrayBlankOrBlack,
  layoutMarkerLabels,
  type PlacedMarkerLabel,
  type ScaleBarSpec,
} from "./mapExportHelpers";

export interface MapLegendItem {
  color: string;
  label: string;
}

export interface MapMarkerPoint {
  lat: number;
  lon: number;
  label: string;
  color?: string;
}

export interface ComposeMapOptions {
  map: maplibregl.Map | null;
  title: string;
  subtitle?: string;
  legend: MapLegendItem[];
  markers?: MapMarkerPoint[];
  fallbackOverlayUrl?: string | null;
  bounds?: { north: number; south: number; east: number; west: number } | null;
}

function haversineMeters(lat1: number, lon1: number, lat2: number, lon2: number): number {
  const R = 6371000;
  const toRad = (d: number) => (d * Math.PI) / 180;
  const dLat = toRad(lat2 - lat1);
  const dLon = toRad(lon2 - lon1);
  const a =
    Math.sin(dLat / 2) ** 2 +
    Math.cos(toRad(lat1)) * Math.cos(toRad(lat2)) * Math.sin(dLon / 2) ** 2;
  return 2 * R * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a));
}

function loadImage(url: string): Promise<HTMLImageElement> {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.crossOrigin = "anonymous";
    img.onload = () => resolve(img);
    img.onerror = () => reject(new Error("Falha ao carregar imagem de overlay"));
    img.src = url;
  });
}

function drawFooterBar(
  ctx: CanvasRenderingContext2D,
  width: number,
  mapHeight: number,
  footerHeight: number,
  title: string,
  subtitle: string | undefined,
  legend: MapLegendItem[]
) {
  ctx.fillStyle = "#0f172a";
  ctx.fillRect(0, mapHeight, width, footerHeight);
  ctx.fillStyle = "#334155";
  ctx.fillRect(0, mapHeight, width, 2);

  ctx.fillStyle = "#f8fafc";
  ctx.font = "bold 18px system-ui, -apple-system, 'Segoe UI', sans-serif";
  ctx.textBaseline = "top";
  ctx.fillText(title.slice(0, 90), 18, mapHeight + 12);

  const dateStr = new Date().toLocaleDateString("pt-BR");
  const rightMeta = `RadioPlan Local · ${dateStr}`;
  ctx.font = "12px system-ui, -apple-system, 'Segoe UI', sans-serif";
  ctx.fillStyle = "#94a3b8";
  const rightW = ctx.measureText(rightMeta).width;
  ctx.fillText(rightMeta, Math.max(18, width - rightW - 18), mapHeight + 16);

  if (subtitle) {
    ctx.fillStyle = "#cbd5e1";
    ctx.font = "13px system-ui, -apple-system, 'Segoe UI', sans-serif";
    ctx.fillText(subtitle.slice(0, 120), 18, mapHeight + 38);
  }

  let lx = 18;
  const ly = mapHeight + (subtitle ? 64 : 44);
  ctx.font = "13px system-ui, -apple-system, 'Segoe UI', sans-serif";
  for (const item of legend) {
    ctx.fillStyle = item.color;
    ctx.fillRect(lx, ly + 2, 16, 12);
    ctx.strokeStyle = "#e2e8f0";
    ctx.lineWidth = 1;
    ctx.strokeRect(lx, ly + 2, 16, 12);
    ctx.fillStyle = "#f1f5f9";
    ctx.fillText(item.label, lx + 22, ly);
    lx += 36 + ctx.measureText(item.label).width;
    if (lx > width - 160) break;
  }
}

function drawScaleBar(
  ctx: CanvasRenderingContext2D,
  spec: ScaleBarSpec,
  mapHeight: number
) {
  ctx.save();
  const x = 16;
  const y = mapHeight - 34;
  const padX = 8;
  const boxW = spec.widthPx + padX * 2;
  const boxH = 24;
  ctx.fillStyle = "rgba(15, 23, 42, 0.82)";
  ctx.fillRect(x, y, boxW, boxH);
  ctx.strokeStyle = "#cbd5e1";
  ctx.lineWidth = 1;
  ctx.strokeRect(x, y, boxW, boxH);

  const bx = x + padX;
  const by = y + 17;
  ctx.strokeStyle = "#ffffff";
  ctx.lineWidth = 2;
  ctx.beginPath();
  ctx.moveTo(bx, by - 4);
  ctx.lineTo(bx, by);
  ctx.lineTo(bx + spec.widthPx, by);
  ctx.lineTo(bx + spec.widthPx, by - 4);
  ctx.stroke();

  ctx.fillStyle = "#f8fafc";
  ctx.font = "bold 11px system-ui, -apple-system, 'Segoe UI', sans-serif";
  ctx.textBaseline = "top";
  ctx.fillText(spec.label, bx, y + 2);
  ctx.restore();
}

function drawMarkersWithLayout(
  ctx: CanvasRenderingContext2D,
  rawMarkers: Array<{ x: number; y: number; label: string; color?: string }>,
  mapW: number,
  mapH: number
): PlacedMarkerLabel[] {
  ctx.save();
  ctx.font = "bold 12px system-ui, -apple-system, 'Segoe UI', sans-serif";
  const placed = layoutMarkerLabels(rawMarkers, mapW, mapH, (t) => ctx.measureText(t).width);

  // 1) Desenhar linhas-guia e pinos
  for (const pm of placed) {
    if (pm.needsLeader && pm.label) {
      const cx = pm.box.x + pm.box.w / 2;
      const cy = pm.box.y + pm.box.h / 2;
      ctx.strokeStyle = "rgba(15, 23, 42, 0.85)";
      ctx.lineWidth = 1.5;
      ctx.beginPath();
      ctx.moveTo(pm.x, pm.y);
      ctx.lineTo(cx, cy);
      ctx.stroke();
    }
    ctx.beginPath();
    ctx.arc(pm.x, pm.y, 7, 0, Math.PI * 2);
    ctx.fillStyle = pm.color;
    ctx.fill();
    ctx.lineWidth = 2.5;
    ctx.strokeStyle = "#ffffff";
    ctx.stroke();
  }

  // 2) Desenhar rótulos sem sobreposição (NB5)
  ctx.font = "bold 12px system-ui, -apple-system, 'Segoe UI', sans-serif";
  ctx.textBaseline = "top";
  for (const pm of placed) {
    if (!pm.label) continue;
    ctx.fillStyle = "rgba(15, 23, 42, 0.88)";
    ctx.fillRect(pm.box.x, pm.box.y, pm.box.w, pm.box.h);
    ctx.strokeStyle = "rgba(255, 255, 255, 0.35)";
    ctx.lineWidth = 1;
    ctx.strokeRect(pm.box.x, pm.box.y, pm.box.w, pm.box.h);
    ctx.fillStyle = "#ffffff";
    ctx.fillText(pm.label, pm.box.x + 5, pm.box.y + 3);
  }
  ctx.restore();
  return placed;
}

/**
 * Compõe PNG com mapa base WebGL do MapLibre + marcadores TX sem colisão (NB5)
 * + barra de escala métrica (NB2) + barra de título/legenda (P3).
 * Faz fallback gracioso (overlay.png sobre fundo claro) quando CORS/offline/WebGL >= 85% preto (NB1).
 */
export async function composeMapPng(opts: ComposeMapOptions): Promise<string> {
  const footerHeight = 92;
  let baseCanvas: HTMLCanvasElement | null = null;
  let mapW = 1000;
  let mapH = 620;
  let usedWebGL = false;
  let scaleBar: ScaleBarSpec | null = null;
  let placedLabels: PlacedMarkerLabel[] = [];

  if (opts.map) {
    try {
      const glCanvas = opts.map.getCanvas();
      if (glCanvas && glCanvas.width > 0 && glCanvas.height > 0) {
        glCanvas.toDataURL("image/png");
        mapW = glCanvas.width;
        mapH = glCanvas.height;
        baseCanvas = document.createElement("canvas");
        baseCanvas.width = mapW;
        baseCanvas.height = mapH + footerHeight;
        const ctx = baseCanvas.getContext("2d");
        if (ctx) {
          ctx.drawImage(glCanvas, 0, 0);
          const imgData = ctx.getImageData(0, 0, mapW, mapH).data;
          if (isPixelArrayBlankOrBlack(imgData, mapW, mapH, 0.85)) {
            throw new Error("canvas WebGL vazio ou preto (>= 85%) — usar fallback claro");
          }
          const dpr = glCanvas.width / Math.max(1, glCanvas.clientWidth || glCanvas.width);
          const projected: Array<{ x: number; y: number; label: string; color?: string }> = [];
          for (const mk of opts.markers || []) {
            const pt = opts.map.project([mk.lon, mk.lat]);
            const px = pt.x * dpr;
            const py = pt.y * dpr;
            if (px >= -20 && px <= mapW + 20 && py >= -20 && py <= mapH + 20) {
              projected.push({ x: px, y: py, label: mk.label, color: mk.color });
            }
          }
          placedLabels = drawMarkersWithLayout(ctx, projected, mapW, mapH);

          // NB2: barra de escala métrica calculada via map.unproject
          try {
            const cssW = glCanvas.clientWidth || mapW;
            const cssH = glCanvas.clientHeight || mapH;
            const p1 = opts.map.unproject([cssW * 0.25, cssH * 0.5]);
            const p2 = opts.map.unproject([cssW * 0.75, cssH * 0.5]);
            const distM = haversineMeters(p1.lat, p1.lng, p2.lat, p2.lng);
            const mpp = distM / Math.max(1, cssW * 0.5 * dpr);
            scaleBar = computeMetricScaleBar(mpp, Math.min(180, Math.round(mapW * 0.22)));
            if (scaleBar) drawScaleBar(ctx, scaleBar, mapH);
          } catch {
            scaleBar = null;
          }

          drawFooterBar(ctx, mapW, mapH, footerHeight, opts.title, opts.subtitle, opts.legend);
          usedWebGL = true;
        }
      }
    } catch {
      usedWebGL = false;
      baseCanvas = null;
    }
  }

  if (!usedWebGL || !baseCanvas) {
    mapW = 1000;
    mapH = 620;
    baseCanvas = document.createElement("canvas");
    baseCanvas.width = mapW;
    baseCanvas.height = mapH + footerHeight;
    const ctx = baseCanvas.getContext("2d");
    if (!ctx) throw new Error("Canvas 2D indisponível");
    ctx.fillStyle = "#f1f5f9";
    ctx.fillRect(0, 0, mapW, mapH);
    ctx.strokeStyle = "#e2e8f0";
    ctx.lineWidth = 1;
    for (let x = 0; x < mapW; x += 60) {
      ctx.beginPath();
      ctx.moveTo(x, 0);
      ctx.lineTo(x, mapH);
      ctx.stroke();
    }
    for (let y = 0; y < mapH; y += 60) {
      ctx.beginPath();
      ctx.moveTo(0, y);
      ctx.lineTo(mapW, y);
      ctx.stroke();
    }

    let drawW = mapW - 40;
    let drawX = 20;
    let drawY = 20;
    let drawH = mapH - 40;

    if (opts.fallbackOverlayUrl) {
      try {
        const img = await loadImage(opts.fallbackOverlayUrl);
        const pad = 20;
        const availW = mapW - pad * 2;
        const availH = mapH - pad * 2;
        const scale = Math.min(availW / img.width, availH / img.height);
        drawW = img.width * scale;
        drawH = img.height * scale;
        drawX = (mapW - drawW) / 2;
        drawY = (mapH - drawH) / 2;
        ctx.drawImage(img, drawX, drawY, drawW, drawH);
      } catch {
        // mantém grade neutra
      }
    }

    if (opts.bounds) {
      const { north, south, east, west } = opts.bounds;
      const dLon = Math.max(1e-9, east - west);
      const dLat = Math.max(1e-9, north - south);
      if (opts.markers) {
        const projected = opts.markers.map((mk) => ({
          x: drawX + ((mk.lon - west) / dLon) * drawW,
          y: drawY + ((north - mk.lat) / dLat) * drawH,
          label: mk.label,
          color: mk.color,
        }));
        placedLabels = drawMarkersWithLayout(ctx, projected, mapW, mapH);
      }
      // NB2: barra de escala métrica no fallback pela extensão geográfica do overlay
      const midLat = (north + south) / 2;
      const widthM = haversineMeters(midLat, west, midLat, east);
      scaleBar = computeMetricScaleBar(widthM / Math.max(1, drawW), 160);
      if (scaleBar) drawScaleBar(ctx, scaleBar, mapH);
    }

    drawFooterBar(ctx, mapW, mapH, footerHeight, opts.title, opts.subtitle, opts.legend);
  }

  // Metadados úteis para auditoria/smoke automatizado (NB1, NB2, NB5)
  (window as unknown as Record<string, unknown>).__lastMapExportMeta = {
    usedWebGL,
    width: mapW,
    height: mapH + footerHeight,
    scaleBar,
    labelBoxes: placedLabels.map((p) => ({ label: p.label, box: p.box, needsLeader: p.needsLeader })),
  };

  return baseCanvas.toDataURL("image/png");
}

export function downloadDataUrl(dataUrl: string, filename: string) {
  const a = document.createElement("a");
  a.href = dataUrl;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
}

export function downloadBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 5000);
}
