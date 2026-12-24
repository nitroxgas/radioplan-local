/** Ordenação alfabética pt-BR de sites para seletores (Polimento UX 1 — U2). Pura e imutável. */
export interface SortableSite {
  id: number;
  name: string;
}

export function sortSitesAlpha<T extends SortableSite>(sites: readonly T[]): T[] {
  return [...sites].sort(
    (a, b) => a.name.localeCompare(b.name, "pt-BR", { sensitivity: "base", numeric: true }) || (a.id - b.id)
  );
}
