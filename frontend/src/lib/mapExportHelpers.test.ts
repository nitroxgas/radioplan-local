import test from "node:test";
import assert from "node:assert/strict";
import {
  computeMetricScaleBar,
  isPixelArrayBlankOrBlack,
  layoutMarkerLabels,
  rectsIntersect,
} from "./mapExportHelpers.ts";

test("NB1: isPixelArrayBlankOrBlack exige >= 85% vazio/preto e não dá falso positivo em mapas reais", () => {
  const w = 100;
  const h = 100;
  const total = w * h;

  // 90% preto + 10% colorido -> true (>= 85%)
  const arr90 = new Uint8ClampedArray(total * 4);
  for (let i = 0; i < total; i++) {
    const o = i * 4;
    if (i < total * 0.9) {
      arr90[o] = 2; arr90[o + 1] = 2; arr90[o + 2] = 2; arr90[o + 3] = 255;
    } else {
      arr90[o] = 200; arr90[o + 1] = 200; arr90[o + 2] = 0; arr90[o + 3] = 255;
    }
  }
  assert.equal(isPixelArrayBlankOrBlack(arr90, w, h, 0.85), true);

  // 70% escuro + 30% satélite/terreno -> false (< 85%)
  const arr70 = new Uint8ClampedArray(total * 4);
  for (let i = 0; i < total; i++) {
    const o = i * 4;
    if (i < total * 0.7) {
      arr70[o] = 4; arr70[o + 1] = 4; arr70[o + 2] = 4; arr70[o + 3] = 255;
    } else {
      arr70[o] = 35; arr70[o + 1] = 65; arr70[o + 2] = 45; arr70[o + 3] = 255;
    }
  }
  assert.equal(isPixelArrayBlankOrBlack(arr70, w, h, 0.85), false);
});

test("NB2: computeMetricScaleBar escolhe valores métricos redondos (1/2/5 * 10^n)", () => {
  const s1 = computeMetricScaleBar(20, 150); // até 3000 m -> 2 km
  assert.ok(s1 !== null);
  assert.equal(s1.label, "2 km");
  assert.equal(s1.widthPx, 100);

  const s2 = computeMetricScaleBar(5, 140); // até 700 m -> 500 m
  assert.ok(s2 !== null);
  assert.equal(s2.label, "500 m");
  assert.equal(s2.widthPx, 100);
});

test("NB5: layoutMarkerLabels evita colisão entre rótulos de 2+ sites muito próximos", () => {
  const placed = layoutMarkerLabels(
    [
      { x: 300, y: 250, label: "Morro da Cruz" },
      { x: 306, y: 254, label: "Ponte Hercílio" },
      { x: 302, y: 258, label: "Estação Centro" },
    ],
    1000,
    620
  );
  assert.equal(placed.length, 3);
  for (let i = 0; i < placed.length; i++) {
    for (let j = i + 1; j < placed.length; j++) {
      assert.equal(
        rectsIntersect(placed[i].box, placed[j].box, 0),
        false,
        `rótulos ${i} e ${j} não devem se sobrepor`
      );
    }
  }
});
