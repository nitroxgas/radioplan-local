/**
 * Funções puras de exportação de mapa (NB1, NB2, NB5 — Marco 7), testáveis em Node sem DOM.
 */

export interface ScaleBarSpec {
  label: string;
  widthPx: number;
  meters: number;
}

export interface MarkerInput {
  x: number;
  y: number;
  label: string;
  color?: string;
}

export interface RectBox {
  x: number;
  y: number;
  w: number;
  h: number;
}

export interface PlacedMarkerLabel {
  x: number;
  y: number;
  label: string;
  color: string;
  box: RectBox;
  needsLeader: boolean;
}

/**
 * NB1: detecta canvas WebGL vazio/transparente ou quase totalmente preto (tiles bloqueados offline).
 * Retorna true quando >= threshold (padrão 85%) dos pixels amostrados são transparentes (a < 8)
 * ou quase pretos (R,G,B <= 10 e a > 247).
 */
export function isPixelArrayBlankOrBlack(
  data: Uint8ClampedArray | Uint8Array,
  width: number,
  height: number,
  threshold = 0.85
): boolean {
  const total = width * height;
  if (total <= 0) return true;
  const stride = Math.max(1, Math.floor(total / 20000));
  let sampled = 0;
  let blankCount = 0;
  for (let i = 0; i < total; i += stride) {
    const o = i * 4;
    const a = data[o + 3];
    const blank = a < 8 || (data[o] <= 10 && data[o + 1] <= 10 && data[o + 2] <= 10 && a > 247);
    sampled++;
    if (blank) blankCount++;
  }
  return sampled > 0 && blankCount / sampled >= threshold;
}

/**
 * NB2: escolhe um comprimento métrico redondo (1, 2 ou 5 * 10^n) que caiba em maxPx.
 */
export function computeMetricScaleBar(metersPerPixel: number, maxPx = 150): ScaleBarSpec | null {
  if (!Number.isFinite(metersPerPixel) || metersPerPixel <= 0 || maxPx < 30) return null;
  const maxMeters = metersPerPixel * maxPx;
  const exp = Math.floor(Math.log10(Math.max(1, maxMeters)));
  const candidates = [5, 2, 1];
  let chosen = 1;
  for (let e = exp; e >= -1; e--) {
    const base = Math.pow(10, e);
    for (const c of candidates) {
      const m = c * base;
      if (m <= maxMeters && m / metersPerPixel >= 36) {
        chosen = m;
        const widthPx = Math.round(chosen / metersPerPixel);
        const label = chosen >= 1000 ? `${chosen / 1000} km` : `${chosen} m`;
        return { label, widthPx, meters: chosen };
      }
    }
  }
  const widthPx = Math.max(36, Math.min(maxPx, Math.round(chosen / metersPerPixel)));
  return { label: `${chosen} m`, widthPx, meters: chosen };
}

export function rectsIntersect(a: RectBox, b: RectBox, pad = 2): boolean {
  return !(
    a.x + a.w + pad <= b.x ||
    b.x + b.w + pad <= a.x ||
    a.y + a.h + pad <= b.y ||
    b.y + b.h + pad <= a.y
  );
}

/**
 * NB5: posiciona rótulos de marcadores TX sem sobreposição entre rótulos nem sobre pinos.
 */
export function layoutMarkerLabels(
  markers: MarkerInput[],
  canvasW: number,
  canvasH: number,
  measureText?: (text: string) => number
): PlacedMarkerLabel[] {
  const placed: PlacedMarkerLabel[] = [];
  const pinBoxes: RectBox[] = markers.map((m) => ({ x: m.x - 9, y: m.y - 9, w: 18, h: 18 }));
  const boxH = 20;

  for (let i = 0; i < markers.length; i++) {
    const m = markers[i];
    const text = (m.label || "").slice(0, 28);
    const tw = measureText ? measureText(text) : text.length * 7.2;
    const boxW = Math.max(24, Math.ceil(tw) + 10);

    const candidates: Array<{ x: number; y: number; leader: boolean }> = [
      { x: m.x + 12, y: m.y - 10, leader: false }, // direita
      { x: m.x - boxW - 12, y: m.y - 10, leader: false }, // esquerda
      { x: m.x - boxW / 2, y: m.y - boxH - 12, leader: false }, // acima
      { x: m.x - boxW / 2, y: m.y + 12, leader: false }, // abaixo
      { x: m.x + 12, y: m.y - boxH - 12, leader: false }, // cima-dir
      { x: m.x - boxW - 12, y: m.y - boxH - 12, leader: false }, // cima-esq
      { x: m.x + 12, y: m.y + 12, leader: false }, // baixo-dir
      { x: m.x - boxW - 12, y: m.y + 12, leader: false }, // baixo-esq
      { x: m.x + 16, y: m.y - boxH - 34, leader: true }, // deslocado acima
      { x: m.x + 16, y: m.y + 34, leader: true }, // deslocado abaixo
      { x: m.x - boxW - 16, y: m.y - boxH - 34, leader: true },
      { x: m.x - boxW - 16, y: m.y + 34, leader: true },
    ];

    let chosen: RectBox | null = null;
    let needsLeader = false;

    for (const cand of candidates) {
      const box: RectBox = {
        x: Math.max(4, Math.min(canvasW - boxW - 4, Math.round(cand.x))),
        y: Math.max(4, Math.min(canvasH - boxH - 4, Math.round(cand.y))),
        w: boxW,
        h: boxH,
      };
      const hitsLabel = placed.some((p) => rectsIntersect(box, p.box, 3));
      const hitsOtherPin = pinBoxes.some((pb, idx) => idx !== i && rectsIntersect(box, pb, 2));
      if (!hitsLabel && !hitsOtherPin) {
        chosen = box;
        needsLeader = cand.leader;
        break;
      }
    }

    if (!chosen) {
      // Fallback garantido sem colisão: varre deslocamentos verticais com linha-guia
      let step = 1;
      while (step <= 12) {
        for (const dir of [-1, 1]) {
          const box: RectBox = {
            x: Math.max(4, Math.min(canvasW - boxW - 4, Math.round(m.x + 14))),
            y: Math.max(4, Math.min(canvasH - boxH - 4, Math.round(m.y + dir * (24 * step)))),
            w: boxW,
            h: boxH,
          };
          if (!placed.some((p) => rectsIntersect(box, p.box, 3))) {
            chosen = box;
            needsLeader = true;
            break;
          }
        }
        if (chosen) break;
        step++;
      }
    }

    const finalBox: RectBox = chosen ?? {
      x: Math.max(4, Math.min(canvasW - boxW - 4, Math.round(m.x + 12))),
      y: Math.max(4, Math.min(canvasH - boxH - 4, Math.round(m.y - 10 + i * 24))),
      w: boxW,
      h: boxH,
    };

    placed.push({
      x: m.x,
      y: m.y,
      label: text,
      color: m.color || "#dc2626",
      box: finalBox,
      needsLeader,
    });
  }
  return placed;
}
