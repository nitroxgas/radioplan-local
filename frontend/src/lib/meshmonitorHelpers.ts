import type { MeshMonitorAction, MeshMonitorLinkRecord, MeshMonitorPreviewItem, MeshMonitorTokenSource } from "../types.ts";

const FIELD_LABELS: Record<string, string> = {
  name: "nome",
  position: "posição",
  elevation: "elevação",
  group: "grupo",
  description: "descrição",
};

export function fieldLabelPtBr(field: string): string {
  return FIELD_LABELS[field] ?? field;
}

export function formatDiffSummary(diff: Record<string, { de: unknown; para: unknown }>): string[] {
  const out: string[] = [];
  for (const [k, v] of Object.entries(diff)) {
    const label = fieldLabelPtBr(k);
    const de = v.de === null || v.de === undefined || v.de === "" ? "—" : String(v.de);
    const para = v.para === null || v.para === undefined || v.para === "" ? "—" : String(v.para);
    out.push(`${label}: ${de} → ${para}`);
  }
  return out;
}

export function filterPreviewItems(
  items: MeshMonitorPreviewItem[],
  actionFilter: MeshMonitorAction | "all",
  query: string
): MeshMonitorPreviewItem[] {
  const q = query.trim().toLowerCase();
  return items.filter((it) => {
    if (actionFilter !== "all" && it.action !== actionFilter) return false;
    if (!q) return true;
    return (
      it.name.toLowerCase().includes(q) ||
      it.node_id.toLowerCase().includes(q) ||
      it.role.toLowerCase().includes(q) ||
      it.reason.toLowerCase().includes(q)
    );
  });
}

export function tokenPlaceholder(
  hasToken: boolean,
  source: MeshMonitorTokenSource,
  mask: string | null
): string {
  if (!hasToken || source === "none") return "mm_v1_...";
  const srcLabel = source === "env" ? "env" : "arquivo";
  return `${mask || "••••"} configurado (${srcLabel})`;
}

export function protectedFieldsFromLink(link: MeshMonitorLinkRecord | null | undefined): string[] {
  if (!link) return [];
  const out: string[] = [];
  if (link.manual_name) out.push("name");
  if (link.manual_position) out.push("position");
  if (link.manual_elevation) out.push("elevation");
  if (link.manual_group) out.push("group");
  if (link.manual_description) out.push("description");
  return out;
}

export function ignoreReasonNeedsCoordinates(reason: string): boolean {
  const r = reason.toLowerCase();
  return r.includes("sem posição gps") || r.includes("(0,0)") || r.includes("fora da faixa");
}

export function formatUnixSecondsLocal(ts: number | null | undefined): string {
  if (!ts || !Number.isFinite(ts)) return "—";
  try {
    return new Date(ts * 1000).toLocaleString("pt-BR");
  } catch {
    return "—";
  }
}
