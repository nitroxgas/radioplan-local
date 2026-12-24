import type maplibregl from "maplibre-gl";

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


/**
 * NB1: detecta canvas WebGL vazio/transparente ou totalmente preto (tiles bloqueados offline).
 * Exige que TODOS os pixels amostrados sejam transparentes (alpha < 8) ou quase pretos
 * (RGB <= 10) — mapas reais (claro, satélite, escuro) sempre têm pixels visíveis não pretos.
 */
function isCanvasBlankOrBlack(ctx: CanvasRenderingContext2D, w: number, h: number): boolean {
  const data = ctx.getImageData(0, 0, w, h).data;
  const total = w * h;
  const stride = Math.max(1, Math.floor(total / 20000));
  let sampled = 0;
  for (let i = 0; i < total; i += stride) {
    const o = i * 4;
    const a = data[o + 3];
    const blank = a < 8 || (data[o] <= 10 && data[o + 1] <= 10 && data[o + 2] <= 10 && a > 247);
    sampled++;
    if (!blank) return false;
  }
  return sampled > 0;
}

function drawMarker(
  ctx: CanvasRenderingContext2D,
  x: number,
  y: number,
  label: string,
  color = "#dc2626"
) {
  ctx.save();
  ctx.beginPath();
  ctx.arc(x, y, 7, 0, Math.PI * 2);
  ctx.fillStyle = color;
  ctx.fill();
  ctx.lineWidth = 2.5;
  ctx.strokeStyle = "#ffffff";
  ctx.stroke();

  if (label) {
    ctx.font = "bold 12px system-ui, -apple-system, 'Segoe UI', sans-serif";
    const text = label.slice(0, 28);
    const tw = ctx.measureText(text).width;
    const bx = x + 10;
    const by = y - 10;
    ctx.fillStyle = "rgba(15, 23, 42, 0.85)";
    ctx.fillRect(bx - 4, by - 2, tw + 8, 18);
    ctx.fillStyle = "#ffffff";
    ctx.textBaseline = "top";
    ctx.fillText(text, bx, by);
  }
  ctx.restore();
}

/**
 * Compõe PNG com mapa base WebGL do MapLibre + marcadores TX projetados + barra de título/legenda (P3).
 * Faz fallback gracioso (overlay.png sobre fundo claro + marcadores + legenda) se CORS/offline/WebGL falhar.
 */
export async function composeMapPng(opts: ComposeMapOptions): Promise<string> {
  const footerHeight = 92;
  let baseCanvas: HTMLCanvasElement | null = null;
  let mapW = 1000;
  let mapH = 620;
  let usedWebGL = false;

  if (opts.map) {
    try {
      const glCanvas = opts.map.getCanvas();
      if (glCanvas && glCanvas.width > 0 && glCanvas.height > 0) {
        // Testar toDataURL no glCanvas para detectar CORS taint cedo
        glCanvas.toDataURL("image/png");
        mapW = glCanvas.width;
        mapH = glCanvas.height;
        baseCanvas = document.createElement("canvas");
        baseCanvas.width = mapW;
        baseCanvas.height = mapH + footerHeight;
        const ctx = baseCanvas.getContext("2d");
        if (ctx) {
          ctx.drawImage(glCanvas, 0, 0);
          if (isCanvasBlankOrBlack(ctx, mapW, mapH)) {
            throw new Error("canvas WebGL vazio ou preto — usar fallback claro");
          }
          const dpr = glCanvas.width / Math.max(1, glCanvas.clientWidth || glCanvas.width);
          for (const mk of opts.markers || []) {
            const pt = opts.map.project([mk.lon, mk.lat]);
            const px = pt.x * dpr;
            const py = pt.y * dpr;
            if (px >= -20 && px <= mapW + 20 && py >= -20 && py <= mapH + 20) {
              drawMarker(ctx, px, py, mk.label, mk.color);
            }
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
    // Fallback gracioso: overlay transparente sobre fundo claro + marcadores proporcionais + legenda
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

    if (opts.fallbackOverlayUrl) {
      try {
        const img = await loadImage(opts.fallbackOverlayUrl);
        const pad = 20;
        const availW = mapW - pad * 2;
        const availH = mapH - pad * 2;
        const scale = Math.min(availW / img.width, availH / img.height);
        const dw = img.width * scale;
        const dh = img.height * scale;
        const dx = (mapW - dw) / 2;
        const dy = (mapH - dh) / 2;
        ctx.drawImage(img, dx, dy, dw, dh);

        if (opts.bounds && opts.markers) {
          const { north, south, east, west } = opts.bounds;
          const dLon = Math.max(1e-9, east - west);
          const dLat = Math.max(1e-9, north - south);
          for (const mk of opts.markers) {
            const px = dx + ((mk.lon - west) / dLon) * dw;
            const py = dy + ((north - mk.lat) / dLat) * dh;
            drawMarker(ctx, px, py, mk.label, mk.color);
          }
        }
      } catch {
        // Sem overlay disponível, mantém grade neutra
      }
    }
    drawFooterBar(ctx, mapW, mapH, footerHeight, opts.title, opts.subtitle, opts.legend);
  }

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
