// Smoke HTTP + Chrome Headless CDP — Marco 4 (Sites, Enlaces, Cobertura Individual + Combinar)
import assert from "node:assert/strict";

const BASE = "http://127.0.0.1:8765";
const CDP_PORT = Number(process.env.CDP_PORT || 9231);

async function httpChecks() {
  const rRoot = await fetch(BASE + "/");
  assert.equal(rRoot.status, 200);
  const html = await rRoot.text();
  assert.ok(html.includes("RadioPlan Local"));

  const assets = [...html.matchAll(/(?:src|href)="(\/assets\/[^"]+)"/g)].map((m) => m[1]);
  assert.ok(assets.length >= 2);
  for (const a of assets) {
    const ra = await fetch(BASE + a);
    assert.equal(ra.status, 200, "asset " + a);
  }

  const rHealth = await fetch(BASE + "/api/health");
  assert.equal(rHealth.status, 200);

  const rNb5 = await fetch(BASE + "/api/coords/parse?q=" + encodeURIComponent("S 27 35 51.2 W 48 27 49.0"));
  assert.equal(rNb5.status, 200);
  const nb5 = await rNb5.json();
  assert.equal(nb5.qra.qra6, "GG52SJ");

  const rCovs = await fetch(BASE + "/api/coverages");
  assert.equal(rCovs.status, 200);
  const covs = await rCovs.json();
  assert.ok(covs.length >= 2, "pelo menos 2 coberturas no DB temporario do smoke");

  const rComb = await fetch(BASE + "/api/coverages/combined");
  assert.equal(rComb.status, 200);

  console.log("HTTP_OK:", { assets, nb5Qra6: nb5.qra.qra6, seedCoverages: covs.length });
}

async function cdpChecks() {
  const listRes = await fetch("http://127.0.0.1:" + CDP_PORT + "/json/list");
  const targets = await listRes.json();
  const page = targets.find((t) => t.type === "page") || targets[0];
  assert.ok(page && page.webSocketDebuggerUrl);

  const ws = new WebSocket(page.webSocketDebuggerUrl);
  await new Promise((res, rej) => {
    ws.addEventListener("open", res, { once: true });
    ws.addEventListener("error", rej, { once: true });
  });

  let seq = 1;
  const pending = new Map();
  const consoleErrors = [];
  const pageErrors = [];
  const local4xx = [];

  ws.addEventListener("message", (ev) => {
    const msg = JSON.parse(String(ev.data));
    if (msg.id && pending.has(msg.id)) {
      const { resolve, reject } = pending.get(msg.id);
      pending.delete(msg.id);
      if (msg.error) reject(new Error(msg.error.message));
      else resolve(msg.result);
    } else if (msg.method === "Runtime.consoleAPICalled" && msg.params.type === "error") {
      consoleErrors.push((msg.params.args || []).map((a) => a.value ?? a.description ?? "").join(" "));
    } else if (msg.method === "Runtime.exceptionThrown") {
      pageErrors.push(msg.params.exceptionDetails?.text || JSON.stringify(msg.params));
    } else if (msg.method === "Network.responseReceived") {
      const { url, status } = msg.params.response;
      if (url.startsWith(BASE) && status >= 400) {
        local4xx.push({ url, status });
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

  const clickButtonStartingWith = async (prefix) => {
    const ok = await evalJs(`(() => {
      const btns = Array.from(document.querySelectorAll('button'));
      const el = btns.find((b) => (b.textContent || '').trim().startsWith(${JSON.stringify(prefix)}));
      if (!el || el.disabled) return false;
      el.click();
      return true;
    })()`);
    assert.equal(ok, true, "clicar botao: " + prefix);
    await new Promise((r) => setTimeout(r, 600));
  };

  // 1) Aba Sites
  await clickButtonStartingWith("Sites");
  const tSites = await evalJs("document.getElementById('root')?.innerText || ''");
  assert.ok(tSites.includes("Novo Site"));

  // 2) Aba Enlaces — confirmar ausência de "System Gain"
  await clickButtonStartingWith("Enlaces");
  const tLinks = await evalJs("document.getElementById('root')?.innerText || ''");
  assert.ok(!tLinks.includes("System Gain"), "zero System Gain na UI");

  // 3) Aba Cobertura -> Individual -> Combinar (2)
  await clickButtonStartingWith("Cobertura");
  const tCovInd = await evalJs("document.getElementById('root')?.innerText || ''");
  assert.ok(tCovInd.includes("Individual") && tCovInd.includes("Combinar"));

  await clickButtonStartingWith("Combinar (");
  await clickButtonStartingWith("Selecionar filtradas");
  await clickButtonStartingWith("Combinar selecionadas (2)");
  await new Promise((r) => setTimeout(r, 1000));

  const tCombBest = await evalJs("document.getElementById('root')?.innerText || ''");
  assert.ok(tCombBest.includes("Área Total"), "card Area Total");
  assert.ok(tCombBest.includes("Sobreposição"), "card Sobreposicao");
  assert.ok(tCombBest.includes("Ganho vs maior indiv."), "card Ganho");
  assert.ok(tCombBest.includes("Baixar PNG") && tCombBest.includes("Baixar KMZ"), "botoes PNG/KMZ");

  // Alternar Melhor Sinal <-> Redundância (Sobreposição)
  await clickButtonStartingWith("Redundância (Sobreposição)");
  const tCombOv = await evalJs("document.getElementById('root')?.innerText || ''");
  assert.ok(tCombOv.includes("1 estação") && tCombOv.includes("2 estações") && tCombOv.includes("3+ estações"));
  await clickButtonStartingWith("Melhor Sinal");

  // Verificar zero strings de status em inglês na UI
  for (const bad of ["System Gain", "Status: queued", "Status: running", "Status: completed", "Status: cancelled", "Status: failed"]) {
    assert.ok(!tCombOv.includes(bad), "string em ingles proibida: " + bad);
  }

  ws.close();
  console.log("CDP_OK:", {
    tabsTested: ["Sites", "Enlaces", "Cobertura/Individual", "Cobertura/Combinar", "Melhor Sinal", "Redundância (Sobreposição)"],
    local4xx,
    consoleErrors,
    pageErrors,
  });
  assert.equal(local4xx.length, 0, "zero 4xx locais: " + JSON.stringify(local4xx));
  assert.equal(pageErrors.length, 0, "zero pageerror: " + JSON.stringify(pageErrors));
  assert.equal(consoleErrors.length, 0, "zero console.error: " + JSON.stringify(consoleErrors));
}

await httpChecks();
await cdpChecks();
