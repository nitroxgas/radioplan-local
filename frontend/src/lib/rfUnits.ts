/**
 * Conversões RF 50 Ω terminada (coerentes com M1 / backend rf.py).
 * Fonte única de verdade: dBm (evita loop e drift em inputs bidirecionais — F5).
 */
export const Z0_OHM = 50.0;

export function wattsToDbm(watts: number): number {
  if (!Number.isFinite(watts) || watts <= 0) {
    throw new RangeError("Potência (W) deve ser > 0");
  }
  return 10 * Math.log10(watts * 1000);
}

export function dbmToWatts(dbm: number): number {
  if (!Number.isFinite(dbm)) {
    throw new RangeError("Potência (dBm) inválida");
  }
  return Math.pow(10, dbm / 10) / 1000;
}

export function dbmToUv(dbm: number, z = Z0_OHM): number {
  const pW = dbmToWatts(dbm);
  return Math.sqrt(pW * z) * 1e6;
}

export function uvToDbm(uv: number, z = Z0_OHM): number {
  if (!Number.isFinite(uv) || uv <= 0) {
    throw new RangeError("Tensão (µV) deve ser > 0");
  }
  const pW = Math.pow(uv * 1e-6, 2) / z;
  return wattsToDbm(pW);
}

export function formatNum(value: number, decimals = 2): string {
  if (!Number.isFinite(value)) return "";
  return Number(value.toFixed(decimals)).toString();
}

/** Formatação adaptativa de potência em Watts apenas para exibição (NB6).
 * >= 0.001 W em decimal limpo; < 0.001 W em notação científica (nunca "0" para positivo).
 */
export function formatWatts(watts: number): string {
  if (!Number.isFinite(watts) || watts <= 0) return "";
  if (watts >= 0.001) {
    return Number(watts.toFixed(4)).toString();
  }
  return watts.toExponential(2);
}

export const JOB_STATUS_LABELS: Record<string, string> = {
  queued: "Na fila",
  running: "Calculando",
  completed: "Concluída",
  cancelled: "Cancelada",
  failed: "Falhou",
};

export function formatJobStatus(status: string): string {
  return JOB_STATUS_LABELS[status] ?? status;
}

export function fadeMarginColor(marginDb: number): string {
  if (marginDb >= 10) return "#22c55e";
  if (marginDb >= 0) return "#eab308";
  return "#ef4444";
}

const GROUP_PALETTE = [
  "#38bdf8",
  "#a78bfa",
  "#34d399",
  "#fb923c",
  "#f472b6",
  "#facc15",
  "#60a5fa",
  "#4ade80",
];

export function groupColor(groupName: string): string {
  const g = (groupName || "").trim().toLowerCase();
  if (!g) return "#94a3b8";
  let h = 0;
  for (let i = 0; i < g.length; i++) {
    h = (h * 31 + g.charCodeAt(i)) >>> 0;
  }
  return GROUP_PALETTE[h % GROUP_PALETTE.length];
}
