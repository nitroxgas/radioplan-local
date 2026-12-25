import assert from "node:assert/strict";
import test from "node:test";
import {
  filterPreviewItems,
  formatDiffSummary,
  ignoreReasonNeedsCoordinates,
  protectedFieldsFromLink,
  tokenPlaceholder,
} from "./meshmonitorHelpers.ts";

test("formatDiffSummary formata diffs em PT-BR", () => {
  const lines = formatDiffSummary({
    position: { de: "-27.58500, -48.53200", para: "-27.58530, -48.53180" },
    elevation: { de: null, para: 120.5 },
  });
  assert.equal(lines.length, 2);
  assert.match(lines[0], /^posição:/);
  assert.equal(lines[1], "elevação: — → 120.5");
});

test("filterPreviewItems filtra por ação e busca", () => {
  const items = [
    {
      node_id: "!11111111", name: "Morro A", role: "ROUTER", hw_model: "HELTEC_V3",
      action: "new" as const, reason: "novo nó", diff: {}, protected_fields: [], possible_match: null, warnings: [],
    },
    {
      node_id: "!22222222", name: "Móvel B", role: "CLIENT", hw_model: "TBEAM",
      action: "ignored" as const, reason: "sem posição GPS", diff: {}, protected_fields: [], possible_match: null, warnings: [],
    },
  ];
  assert.equal(filterPreviewItems(items, "new", "").length, 1);
  assert.equal(filterPreviewItems(items, "all", "2222").length, 1);
  assert.equal(filterPreviewItems(items, "ignored", "gps").length, 1);
});

test("tokenPlaceholder nunca expõe segredo e indica fonte", () => {
  assert.equal(tokenPlaceholder(false, "none", null), "mm_v1_...");
  assert.equal(tokenPlaceholder(true, "env", "••••abcd"), "••••abcd configurado (env)");
  assert.equal(tokenPlaceholder(true, "file", "••••9999"), "••••9999 configurado (arquivo)");
});

test("ignoreReasonNeedsCoordinates reconhece falta de GPS", () => {
  assert.equal(ignoreReasonNeedsCoordinates("sem posição GPS"), true);
  assert.equal(
    ignoreReasonNeedsCoordinates(
      "sem posição GPS — inclusão forçada ativa, mas o nó não pode ser plotado sem coordenadas válidas"
    ),
    true
  );
  assert.equal(ignoreReasonNeedsCoordinates("nó móvel"), false);
});

test("protectedFieldsFromLink inclui elevation (D-4)", () => {
  const fields = protectedFieldsFromLink({
    source_id: "default", node_id: "!01", node_num: 1, site_id: 10,
    last_synced_name: "A", last_synced_lat: 0, last_synced_lon: 0, last_synced_elevation: 50,
    last_synced_group: "MeshMonitor", last_synced_description: "", last_heard: null,
    last_synced_at: null, raw_role: "ROUTER", raw_hw_model: "HELTEC_V3",
    manual_name: true, manual_position: false, manual_elevation: true, manual_group: false, manual_description: false,
    ignored: false, created_at: "",
  });
  assert.deepEqual(fields, ["name", "elevation"]);
});
