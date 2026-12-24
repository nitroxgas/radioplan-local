import test from "node:test";
import assert from "node:assert/strict";
import { dbmToUv, dbmToWatts, formatWatts, uvToDbm, wattsToDbm } from "./rfUnits.ts";

test("conversões 50 ohm coerentes com M1", () => {
  assert.ok(Math.abs(wattsToDbm(1.0) - 30.0) < 1e-9);
  assert.ok(Math.abs(dbmToWatts(30.0) - 1.0) < 1e-9);
  assert.ok(Math.abs(dbmToUv(0.0) - 223606.79775) < 0.01);
  assert.ok(Math.abs(dbmToUv(-107.0) - 1.0) < 2e-3);
  assert.ok(Math.abs(dbmToUv(-117.46) - 0.30) < 2e-3);
});

test("round-trip W <-> dBm e dBm <-> uV sem drift (20 alternâncias)", () => {
  let dbm = wattsToDbm(0.6);
  for (let i = 0; i < 20; i++) {
    dbm = wattsToDbm(dbmToWatts(dbm));
  }
  assert.ok(Math.abs(dbmToWatts(dbm) - 0.6) < 1e-12);

  let sens = -117.46;
  for (let i = 0; i < 20; i++) {
    sens = uvToDbm(dbmToUv(sens));
  }
  assert.ok(Math.abs(sens - -117.46) < 1e-11);
});

test("NB6: formatWatts adaptativo nunca exibe '0' para potência muito baixa", () => {
  const wLow = dbmToWatts(-107.0);
  const formattedLow = formatWatts(wLow);
  assert.notEqual(formattedLow, "0");
  assert.match(formattedLow, /^2.00e-14$/);
  assert.equal(formatWatts(0.6), "0.6");
  assert.equal(formatWatts(0.001), "0.001");
  assert.equal(formatWatts(0.0005), "5.00e-4");
  assert.equal(formatWatts(0), "");
});

test("entradas inválidas rejeitadas", () => {
  assert.throws(() => wattsToDbm(0));
  assert.throws(() => wattsToDbm(-1));
  assert.throws(() => uvToDbm(0));
  assert.throws(() => uvToDbm(-0.5));
});
