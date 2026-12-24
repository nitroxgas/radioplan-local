import test from "node:test";
import assert from "node:assert/strict";
import {
  attenToRadius,
  build3DMeshQuads,
  sampleHorizontalAtten,
  sampleVerticalAtten,
} from "./antennaGeometry.ts";

test("rotação polar e interpolação circular 359° -> 0°", () => {
  const h = Array.from({ length: 360 }, (_, az) => (az === 0 ? 0 : 20));
  assert.equal(sampleHorizontalAtten(h, 0, 0), 0);
  assert.equal(sampleHorizontalAtten(h, 90, 90), 0);
  assert.equal(sampleHorizontalAtten(h, 180, 0), 20);
  // Ponto médio entre 359° (20 dB) e 0° (0 dB)
  assert.ok(Math.abs(sampleHorizontalAtten(h, 359.5, 0) - 10) < 1e-6);
});

test("sampleVerticalAtten usa plano real ou estimativa suave quando nulo", () => {
  const v = Array.from({ length: 181 }, (_, i) => Math.abs(i - 90) * 0.2);
  assert.equal(sampleVerticalAtten(v, 0, 0), 0);
  assert.ok(Math.abs(sampleVerticalAtten(v, -10, -10) - 0) < 1e-6);
  // Sem plano V: estimativa suave com 0 dB no horizonte e > 0 dB em +60°
  assert.ok(Math.abs(sampleVerticalAtten(null, 0, 0)) < 1e-6);
  assert.ok(sampleVerticalAtten(null, 60, 0) > 5);
});

test("build3DMeshQuads gera 36x18=648 quads ordenados por profundidade e reage à câmera", () => {
  const h = Array.from({ length: 360 }, (_, az) => {
    const d = Math.min(az, 360 - az);
    return Math.min(30, d * 0.25);
  });
  const qIso = build3DMeshQuads(h, null, { yawDeg: 35, pitchDeg: 25, zoom: 1, width: 320, height: 240 });
  const qTop = build3DMeshQuads(h, null, { yawDeg: 0, pitchDeg: 89, zoom: 1, width: 320, height: 240 });
  assert.equal(qIso.length, 36 * 18);
  assert.ok(qIso[0].depth <= qIso[qIso.length - 1].depth);
  // Coordenadas projetadas mudam entre vistas Isométrica e Topo
  assert.notEqual(
    Math.round(qIso[qIso.length - 1].points[0][1]),
    Math.round(qTop[qTop.length - 1].points[0][1])
  );
  assert.equal(attenToRadius(0), 1);
  assert.equal(attenToRadius(40), 0);
});
