import assert from "node:assert/strict";
import test from "node:test";
import { sortSitesAlpha } from "./siteSort.ts";

const names = (arr: { name: string }[]) => arr.map((s) => s.name);

test("sortSitesAlpha não muta o array original", () => {
  const orig = [{ id: 2, name: "Zeta" }, { id: 1, name: "Alfa" }];
  const copy = orig.map((s) => ({ ...s }));
  const sorted = sortSitesAlpha(orig);
  assert.deepEqual(orig, copy);
  assert.notEqual(sorted, orig);
  assert.deepEqual(names(sorted), ["Alfa", "Zeta"]);
});

test("sortSitesAlpha respeita acentos pt-BR", () => {
  const sorted = sortSitesAlpha([
    { id: 1, name: "Bairro" }, { id: 2, name: "Água" }, { id: 3, name: "Faro" }, { id: 4, name: "Érico" },
  ]);
  assert.deepEqual(names(sorted), ["Água", "Bairro", "Érico", "Faro"]);
});

test("sortSitesAlpha ordena números naturalmente", () => {
  const sorted = sortSitesAlpha([{ id: 1, name: "Nó 10" }, { id: 2, name: "Nó 2" }, { id: 3, name: "Nó 1" }]);
  assert.deepEqual(names(sorted), ["Nó 1", "Nó 2", "Nó 10"]);
});

test("sortSitesAlpha é case-insensitive", () => {
  const sorted = sortSitesAlpha([{ id: 1, name: "beta" }, { id: 2, name: "Alfa" }, { id: 3, name: "ALFA 2" }]);
  assert.deepEqual(names(sorted), ["Alfa", "ALFA 2", "beta"]);
});

test("sortSitesAlpha desempata homônimos por id", () => {
  const sorted = sortSitesAlpha([{ id: 9, name: "Base" }, { id: 3, name: "base" }, { id: 5, name: "BASE" }]);
  assert.deepEqual(sorted.map((s) => s.id), [3, 5, 9]);
});
