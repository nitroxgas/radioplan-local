/**
 * Utilitários puros de geometria polar 2D e projeção 3D (Canvas 2D leve — sem Three.js/Plotly).
 * Marco 5 — RadioPlan Local.
 */

export const MAX_SCALE_DB = 40.0;

/** Interpola atenuação horizontal (0..359°) com rotação de azimute (graus). */
export function sampleHorizontalAtten(
  hAtten: readonly number[],
  worldAzDeg: number,
  antennaAzDeg = 0
): number {
  if (hAtten.length === 0) return 0;
  const rel = (((worldAzDeg - antennaAzDeg) % 360) + 360) % 360;
  const i0 = Math.floor(rel) % hAtten.length;
  const i1 = (i0 + 1) % hAtten.length;
  const frac = rel - Math.floor(rel);
  return hAtten[i0] + frac * (hAtten[i1] - hAtten[i0]);
}

/** Interpola atenuação vertical (-90°..+90°, 181 amostras) ou estimativa suave cos² se ausente. */
export function sampleVerticalAtten(
  vAtten: readonly number[] | null,
  elevDeg: number,
  tiltDeg = 0
): number {
  const rel = Math.max(-90, Math.min(90, elevDeg - tiltDeg));
  if (!vAtten || vAtten.length < 181) {
    // Estimativa visual suave quando .ant tem apenas plano horizontal
    const c = Math.max(0.05, Math.cos((rel * Math.PI) / 180));
    return Math.min(MAX_SCALE_DB, -20 * Math.log10(c));
  }
  const pos = rel + 90;
  const i0 = Math.max(0, Math.min(180, Math.floor(pos)));
  const i1 = Math.min(180, i0 + 1);
  const frac = pos - i0;
  return vAtten[i0] + frac * (vAtten[i1] - vAtten[i0]);
}

/** Mapeia atenuação positiva (0..40 dB) para raio normalizado [0..1] (0 dB = 1.0, >=40 dB = 0.0). */
export function attenToRadius(attenDb: number, maxScaleDb = MAX_SCALE_DB): number {
  const clamped = Math.max(0, Math.min(maxScaleDb, attenDb));
  return 1 - clamped / maxScaleDb;
}

/** Converte atenuação (0..40 dB) em cor RGB legível (quente = pico 0 dB, frio = nulo). */
export function attenToColor(attenDb: number, maxScaleDb = MAX_SCALE_DB): string {
  const t = Math.max(0, Math.min(1, attenDb / maxScaleDb));
  // 0 dB -> vermelho/laranja (#f97316), 10 dB -> amarelo (#eab308), 20 dB -> verde/ciano (#06b6d4), 40 dB -> azul escuro (#1e3a8a)
  let r: number;
  let g: number;
  let b: number;
  if (t < 0.33) {
    const k = t / 0.33;
    r = Math.round(239 + (234 - 239) * k);
    g = Math.round(68 + (179 - 68) * k);
    b = Math.round(68 + (8 - 68) * k);
  } else if (t < 0.66) {
    const k = (t - 0.33) / 0.33;
    r = Math.round(234 + (6 - 234) * k);
    g = Math.round(179 + (182 - 179) * k);
    b = Math.round(8 + (212 - 8) * k);
  } else {
    const k = (t - 0.66) / 0.34;
    r = Math.round(6 + (30 - 6) * k);
    g = Math.round(182 + (58 - 182) * k);
    b = Math.round(212 + (138 - 212) * k);
  }
  return `rgb(${r},${g},${b})`;
}

export interface ProjectedQuad {
  points: Array<[number, number]>;
  depth: number;
  color: string;
}

export interface View3DParams {
  yawDeg: number;
  pitchDeg: number;
  zoom: number;
  width: number;
  height: number;
  antennaAzDeg?: number;
  tiltDeg?: number;
  nAz?: number;
  nEl?: number;
}

/** Projeta um ponto 3D (x,y,z) com rotação yaw/pitch e perspectiva para Canvas 2D. */
export function projectPoint3D(
  x: number,
  y: number,
  z: number,
  yawRad: number,
  pitchRad: number,
  cx: number,
  cy: number,
  scale: number
): { sx: number; sy: number; depth: number } {
  const cyaw = Math.cos(yawRad);
  const syaw = Math.sin(yawRad);
  const x1 = x * cyaw - y * syaw;
  const y1 = x * syaw + y * cyaw;
  const z1 = z;

  const cp = Math.cos(pitchRad);
  const sp = Math.sin(pitchRad);
  const y2 = y1 * cp - z1 * sp;
  const z2 = y1 * sp + z1 * cp;

  const camDist = 3.2;
  const persp = camDist / Math.max(0.6, camDist - y2);
  return {
    sx: cx + x1 * scale * persp,
    sy: cy - z2 * scale * persp,
    depth: y2,
  };
}

/** Gera malha 3D (36 x 18 quads) ordenada por profundidade (painter's algorithm). */
export function build3DMeshQuads(
  hAtten: readonly number[],
  vAtten: readonly number[] | null,
  view: View3DParams
): ProjectedQuad[] {
  const nAz = view.nAz ?? 36;
  const nEl = view.nEl ?? 18;
  const yawRad = (view.yawDeg * Math.PI) / 180;
  const pitchRad = (view.pitchDeg * Math.PI) / 180;
  const cx = view.width * 0.5;
  const cy = view.height * 0.52;
  const scale = Math.min(view.width, view.height) * 0.36 * view.zoom;
  const antAz = view.antennaAzDeg ?? 0;
  const tilt = view.tiltDeg ?? 0;

  // Grade de vértices (nEl + 1) x (nAz + 1)
  const verts: Array<Array<{ sx: number; sy: number; depth: number; atten: number }>> = [];
  for (let ie = 0; ie <= nEl; ie++) {
    const elevDeg = -90 + (180 * ie) / nEl;
    const elRad = (elevDeg * Math.PI) / 180;
    const cosEl = Math.cos(elRad);
    const sinEl = Math.sin(elRad);
    const vAtt = sampleVerticalAtten(vAtten, elevDeg, tilt);

    const row: Array<{ sx: number; sy: number; depth: number; atten: number }> = [];
    for (let ia = 0; ia <= nAz; ia++) {
      const azDeg = (360 * ia) / nAz;
      const azRad = (azDeg * Math.PI) / 180;
      const hAtt = sampleHorizontalAtten(hAtten, azDeg, antAz);
      const totalAtt = Math.min(MAX_SCALE_DB, hAtt + vAtt);
      const r = Math.max(0.03, attenToRadius(totalAtt));
      // 0° = Norte (+Y), 90° = Leste (+X), +Z = cima
      const x = r * cosEl * Math.sin(azRad);
      const y = r * cosEl * Math.cos(azRad);
      const z = r * sinEl;
      const p = projectPoint3D(x, y, z, yawRad, pitchRad, cx, cy, scale);
      row.push({ ...p, atten: totalAtt });
    }
    verts.push(row);
  }

  const quads: ProjectedQuad[] = [];
  for (let ie = 0; ie < nEl; ie++) {
    for (let ia = 0; ia < nAz; ia++) {
      const p00 = verts[ie][ia];
      const p10 = verts[ie][ia + 1];
      const p11 = verts[ie + 1][ia + 1];
      const p01 = verts[ie + 1][ia];
      const avgDepth = (p00.depth + p10.depth + p11.depth + p01.depth) * 0.25;
      const avgAtten = (p00.atten + p10.atten + p11.atten + p01.atten) * 0.25;
      quads.push({
        points: [
          [p00.sx, p00.sy],
          [p10.sx, p10.sy],
          [p11.sx, p11.sy],
          [p01.sx, p01.sy],
        ],
        depth: avgDepth,
        color: attenToColor(avgAtten),
      });
    }
  }

  // Painter's algorithm: desenha do mais distante (menor depth) ao mais próximo (maior depth)
  quads.sort((a, b) => a.depth - b.depth);
  return quads;
}
