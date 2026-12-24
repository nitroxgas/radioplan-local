// Smoke HTTP + Chrome Headless CDP (Node 24 nativo, sem Playwright)
import assert from "node:assert/strict";

const BASE = "http://127.0.0.1:8765";
const CDP_PORT = Number(process.env.CDP_PORT || 9229);

async function httpChecks() {
  const rRoot = await fetch(BASE + "/");
  assert.equal(rRoot.status, 200, "GET / status");
  const html = await rRoot.text();
  assert.ok(html.includes("RadioPlan Local"), "title PT-BR");

  const assetMatches = [...html.matchAll(/(?:src|href)="(\/assets\/[^"]+)"/g)].map((m) => m[1]);
  assert.ok(assetMatches.length >= 2, "JS e CSS referenciados no index.html");
  for (const a of assetMatches) {
    const ra = await fetch(BASE + a);
    assert.equal(ra.status, 200, "asset " + a);
  }

  const rHealth = await fetch(BASE + "/api/health");
  assert.equal(rHealth.status, 200);
  const health = await rHealth.json();
  assert.equal(health.status, "ok");

  const rPresets = await fetch(BASE + "/api/presets");
  assert.equal(rPresets.status, 200);
  const presets = await rPresets.json();
  assert.ok(presets.length >= 5, "presets seedados");

  const rParse = await fetch(BASE + "/api/coords/parse?q=" + encodeURIComponent('27°35\'51.2" S 48°27\'49.0" W'));
  assert.equal(rParse.status, 200);
  const parsed = await rParse.json();
  assert.equal(parsed.qra.qra6, "GG52SJ");

  const r404 = await fetch(BASE + "/api/inexistente");
  assert.equal(r404.status, 404);
  assert.ok((r404.headers.get("content-type") || "").includes("application/json"));

  console.log("HTTP_OK:", {
    assets: assetMatches,
    presets: presets.length,
    qra6: parsed.qra.qra6,
    api404Json: true,
  });
}

async function cdpChecks() {
  const listRes = await fetch("http://127.0.0.1:" + CDP_PORT + "/json/list");
  const targets = await listRes.json();
  const page = targets.find((t) => t.type === "page") || targets[0];
  assert.ok(page && page.webSocketDebuggerUrl, "CDP page target disponível");

  const ws = new WebSocket(page.webSocketDebuggerUrl);
  await new Promise((res, rej) => {
    ws.addEventListener("open", res, { once: true });
    ws.addEventListener("error", rej, { once: true });
  });

  let seq = 1;
  const pending = new Map();
  const consoleErrors = [];
  const pageErrors = [];
  const local404s = [];

  ws.addEventListener("message", (ev) => {
    const msg = JSON.parse(String(ev.data));
    if (msg.id && pending.has(msg.id)) {
      const { resolve, reject } = pending.get(msg.id);
      pending.delete(msg.id);
      if (msg.error) reject(new Error(msg.error.message));
      else resolve(msg.result);
    } else if (msg.method === "Runtime.consoleAPICalled" && msg.params.type === "error") {
      const txt = (msg.params.args || []).map((a) => a.value ?? a.description ?? "").join(" ");
      // Ignora eventual erro de WebGL puro do MapLibre em headless software se houver, mas registra tudo para inspeção
      consoleErrors.push(txt);
    } else if (msg.method === "Runtime.exceptionThrown") {
      pageErrors.push(msg.params.exceptionDetails?.text || JSON.stringify(msg.params));
    } else if (msg.method === "Network.responseReceived") {
      const { url, status } = msg.params.response;
      if (url.startsWith(BASE) && status >= 400) {
        local404s.push({ url, status });
      }
    }
  });

  const send = (method, params = {}) =>
    new Promise((resolve, reject) => {
      const id = seq++;
      pending.set(id, { resolve, reject });
      ws.send(JSON.stringify({ id, method, params }));
    });

  await send("Page.enable");
  await send("Runtime.enable");
  await send("Network.enable");
  await send("Page.navigate", { url: BASE + "/" });
  await new Promise((r) => setTimeout(r, 2500));

  const evalJs = async (expression) => {
    const r = await send("Runtime.evaluate", { expression, returnByValue: true, awaitPromise: true });
    if (r.exceptionDetails) throw new Error("eval exception: " + JSON.stringify(r.exceptionDetails));
    return r.result.value;
  };

  const title = await evalJs("document.title");
  const rootLen = await evalJs("document.getElementById('root')?.innerText.length || 0");
  assert.ok(title.includes("RadioPlan Local"), "title: " + title);
  assert.ok(rootLen > 50, "SPA montada no #root");

  const tabsSeen = {};
  for (const [tabLabel, expected] of [
    ["Sites", "Novo Site"],
    ["Enlaces", "TX"],
    ["Cobertura", "Calcular Cobertura"],
  ]) {
    const clicked = await evalJs(`(() => {
      const btns = Array.from(document.querySelectorAll('button'));
      const el = btns.find((b) => (b.textContent || '').trim() === ${JSON.stringify(tabLabel)});
      if (!el) return false;
      el.click();
      return true;
    })()`);
    assert.equal(clicked, true, "clicar aba " + tabLabel);
    await new Promise((r) => setTimeout(r, 600));
    const bodyText = await evalJs("document.getElementById('root')?.innerText || ''");
    assert.ok(bodyText.toLowerCase().includes(expected.toLowerCase()), "texto esperado na aba " + tabLabel + ": " + expected);
    tabsSeen[tabLabel] = true;
  }

  ws.close();
  console.log("CDP_OK:", {
    title,
    rootLen,
    tabsSeen,
    local404s,
    consoleErrors,
    pageErrors,
  });
  assert.equal(local404s.length, 0, "zero 404 nos assets/API locais: " + JSON.stringify(local404s));
  assert.equal(pageErrors.length, 0, "zero pageerror: " + JSON.stringify(pageErrors));
  assert.equal(consoleErrors.length, 0, "zero console.error: " + JSON.stringify(consoleErrors));
}

await httpChecks();
await cdpChecks();
