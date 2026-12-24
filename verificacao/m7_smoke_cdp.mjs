/**
 * Smoke CDP Marco 7 (Gate P7 CMD5)
 * Prova: NB1 (OSM online, Satélite online, tiles bloqueados offline PNG + PDF),
 * NB2 (barra de escala métrica WebGL + fallback), NB5 (2 TX próximos sem colisão de rótulos),
 * clutter em enlace e cobertura, população individual e combinada com invariantes,
 * painel de cache regional (status + limpeza), 0 console.error, 0 pageerror, 0 4xx/5xx inesperados.
 */
const CDP_PORT = Number(process.env.CDP_PORT || 9223);
const BASE_URL = "http://127.0.0.1:8765";

function assert(cond, msg) {
  if (!cond) throw new Error("ASSERT FAIL: " + msg);
}

async function getWsUrl() {
  for (let i = 0; i < 40; i++) {
    try {
      const res = await fetch(`http://127.0.0.1:${CDP_PORT}/json/list`);
      const list = await res.json();
      const page = list.find((t) => t.type === "page" && t.webSocketDebuggerUrl);
      if (page) return page.webSocketDebuggerUrl;
    } catch {}
    await new Promise((r) => setTimeout(r, 250));
  }
  throw new Error("Chrome CDP não ficou pronto");
}

class CDP {
  constructor(ws) {
    this.ws = ws;
    this.id = 0;
    this.pending = new Map();
    this.listeners = new Map();
    ws.onmessage = (ev) => {
      const msg = JSON.parse(ev.data);
      if (msg.id && this.pending.has(msg.id)) {
        const { resolve, reject } = this.pending.get(msg.id);
        this.pending.delete(msg.id);
        if (msg.error) reject(new Error(JSON.stringify(msg.error)));
        else resolve(msg.result);
      } else if (msg.method) {
        const fns = this.listeners.get(msg.method) || [];
        for (const fn of fns) fn(msg.params);
      }
    };
  }
  on(method, fn) {
    if (!this.listeners.has(method)) this.listeners.set(method, []);
    this.listeners.get(method).push(fn);
  }
  send(method, params = {}) {
    const id = ++this.id;
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject });
      this.ws.send(JSON.stringify({ id, method, params }));
    });
  }
  async eval(expr) {
    const r = await this.send("Runtime.evaluate", {
      expression: expr,
      awaitPromise: true,
      returnByValue: true,
    });
    if (r.exceptionDetails) {
      throw new Error("Eval error: " + JSON.stringify(r.exceptionDetails));
    }
    return r.result ? r.result.value : undefined;
  }
}

async function sleep(ms) {
  return new Promise((r) => setTimeout(r, ms));
}

async function waitFor(cdp, predExpr, label, timeoutMs = 45000) {
  const t0 = Date.now();
  while (Date.now() - t0 < timeoutMs) {
    const ok = await cdp.eval(predExpr);
    if (ok) return ok;
    await sleep(300);
  }
  throw new Error("Timeout esperando: " + label);
}

async function waitForText(cdp, text, label, timeoutMs = 45000) {
  return waitFor(cdp, `Boolean(document.body && document.body.innerText && document.body.innerText.includes(${JSON.stringify(text)}))`, label, timeoutMs);
}

function boxesIntersect(a, b) {
  return !(a.x + a.w <= b.x || b.x + b.w <= a.x || a.y + a.h <= b.y || b.y + b.h <= a.y);
}

async function clickButtonContaining(cdp, text) {
  const clicked = await cdp.eval(`(() => {
    const btns = [...document.querySelectorAll('button')];
    const b = btns.find(x => x.textContent && x.textContent.includes(${JSON.stringify(text)}) && !x.disabled);
    if (b) { b.click(); return true; }
    return false;
  })()`);
  assert(clicked, "Botão não encontrado/habilitado: " + text);
}

async function clickAnyContaining(cdp, text) {
  const clicked = await cdp.eval(`(() => {
    const els = [...document.querySelectorAll('button, div, span, li')].filter(
      x => x.textContent && x.textContent.trim() === ${JSON.stringify(text)}
    );
    const el = els[els.length - 1] || [...document.querySelectorAll('button, div, span, li')].find(
      x => x.children.length === 0 && x.textContent && x.textContent.includes(${JSON.stringify(text)})
    );
    if (el) { el.click(); return true; }
    return false;
  })()`);
  assert(clicked, "Elemento não encontrado: " + text);
}

async function setBasemap(cdp, value) {
  const ok = await cdp.eval(`(() => {
    const sels = [...document.querySelectorAll('select')];
    const sel = sels.find(s => [...s.options].some(o => o.value === ${JSON.stringify(value)}));
    if (!sel) return false;
    const setter = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value').set;
    setter.call(sel, ${JSON.stringify(value)});
    sel.dispatchEvent(new Event('change', { bubbles: true }));
    return true;
  })()`);
  assert(ok, "Select basemap não encontrado para " + value);
}

async function main() {
  const wsUrl = await getWsUrl();
  const ws = new WebSocket(wsUrl);
  await new Promise((resolve, reject) => {
    ws.onopen = resolve;
    ws.onerror = reject;
  });
  const cdp = new CDP(ws);

  const consoleErrors = [];
  const pageErrors = [];
  const badHttp = [];
  let allowBlockedTileFailures = false;

  cdp.on("Runtime.consoleAPICalled", (p) => {
    if (p.type === "error") {
      const txt = (p.args || []).map((a) => a.value ?? a.description ?? "").join(" ");
      if (allowBlockedTileFailures && /Failed to load resource|ERR_BLOCKED_BY_CLIENT|tile|AJAXError/i.test(txt)) return;
      consoleErrors.push(txt);
    }
  });
  cdp.on("Runtime.exceptionThrown", (p) => {
    pageErrors.push(p.exceptionDetails?.text || JSON.stringify(p));
  });
  cdp.on("Network.responseReceived", (p) => {
    const url = p.response?.url || "";
    const status = p.response?.status || 0;
    if (url.startsWith(BASE_URL) && status >= 400) {
      badHttp.push(`${status} ${url}`);
    }
  });

  await cdp.send("Page.enable");
  await cdp.send("Runtime.enable");
  await cdp.send("Network.enable");
  await cdp.send("Emulation.setDeviceMetricsOverride", {
    width: 1440,
    height: 900,
    deviceScaleFactor: 1,
    mobile: false,
  });

  // 1) Abrir aplicação
  await cdp.send("Page.navigate", { url: BASE_URL });
  await waitForText(cdp, "RadioPlan Local", "app carregou");
  console.log("[OK] App carregou em", BASE_URL);

  // Criar 2 sites próximos em Florianópolis (~380 m entre eles)
  const s1 = await fetch(`${BASE_URL}/api/sites`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name: "Morro da Cruz A", lat: -27.5850, lon: -48.5320 }),
  }).then((r) => r.json());
  const s2 = await fetch(`${BASE_URL}/api/sites`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name: "Morro da Cruz B", lat: -27.5875, lon: -48.5345 }),
  }).then((r) => r.json());
  assert(s1.id && s2.id, "Sites criados");
  console.log("[OK] 2 sites próximos criados:", s1.id, s2.id);

  // Recarregar UI para listar sites
  await cdp.send("Page.navigate", { url: BASE_URL });
  await waitForText(cdp, "Morro da Cruz A", "sites na UI");
  await sleep(3000);

  // 2) Enlace com clutter habilitado via UI (Aba Enlaces)
  await clickButtonContaining(cdp, "Enlaces");
  await waitForText(cdp, "Considerar clutter", "aba Enlaces com toggle clutter");
  await cdp.eval(`(() => {
    const sels = [...document.querySelectorAll('select')].filter(s =>
      [...s.options].some(o => o.textContent && o.textContent.includes('Morro da Cruz A'))
    );
    const setter = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value').set;
    if (sels.length >= 2) {
      setter.call(sels[0], String(${s1.id}));
      sels[0].dispatchEvent(new Event('change', { bubbles: true }));
      setter.call(sels[1], String(${s2.id}));
      sels[1].dispatchEvent(new Event('change', { bubbles: true }));
    }
    const labels = [...document.querySelectorAll('label')];
    const lbl = labels.find(l => l.textContent && l.textContent.includes('Considerar clutter'));
    const cb = lbl && lbl.querySelector('input[type="checkbox"]');
    if (cb && !cb.checked) cb.click();
  })()`);
  await waitForText(cdp, "Clutter (WorldCover 2021, 10 m)", "resultado clutter no enlace", 45000);
  console.log("[OK] Enlace com clutter exibiu perda e classes TX/RX na UI");

  // 3) 2 Coberturas com clutter habilitado (3 km, low)
  async function runCov(siteId, name) {
    const resp = await fetch(`${BASE_URL}/api/coverages/jobs`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        site_id: siteId,
        name,
        freq_mhz: 915,
        tx_power_w: 1,
        antenna_height_m: 12,
        mobile_height_m: 2,
        max_range_km: 3,
        resolution: "rapida",
        clutter_enabled: true,
      }),
    });
    const job = await resp.json();
    assert(resp.ok && job.job_id, "POST /api/coverages/jobs falhou: " + JSON.stringify(job));
    for (let i = 0; i < 120; i++) {
      const st = await fetch(`${BASE_URL}/api/coverages/jobs/${job.job_id}`).then((r) => r.json());
      if (st.status === "completed") return st.coverage_id;
      if (st.status === "failed") throw new Error("Job erro: " + st.error);
      await sleep(500);
    }
    throw new Error("Timeout job cobertura " + name);
  }
  const cov1Id = await runCov(s1.id, "Cob A Clutter");
  const cov2Id = await runCov(s2.id, "Cob B Clutter");
  console.log("[OK] 2 coberturas com clutter concluídas:", cov1Id, cov2Id);

  // Recarregar na aba Cobertura e selecionar Cob A
  await cdp.send("Page.navigate", { url: BASE_URL });
  await waitForText(cdp, "RadioPlan Local", "app recarregado");
  await clickButtonContaining(cdp, "Cobertura");
  await waitForText(cdp, "Cob A Clutter", "coberturas listadas");
  await clickAnyContaining(cdp, "Cob A Clutter");
  await sleep(3500); // espera overlay + mapa OSM online

  // 4) NB1 + NB2 — OSM ONLINE
  await cdp.eval(`window.__lastMapExportMeta = null;`);
  await clickButtonContaining(cdp, "Baixar PNG (com mapa)");
  const metaOsm = await waitFor(cdp, "window.__lastMapExportMeta", "meta export OSM", 20000);
  console.log("[NB1/NB2 OSM online]", JSON.stringify(metaOsm));
  assert(metaOsm.usedWebGL === true, "OSM online NÃO deve disparar fallback!");
  assert(metaOsm.scaleBar && metaOsm.scaleBar.widthPx > 0 && /m|km/.test(metaOsm.scaleBar.label), "NB2 barra de escala métrica no OSM WebGL");

  // 5) NB1 + NB2 — SATÉLITE ONLINE
  await setBasemap(cdp, "satellite");
  await sleep(4000); // espera tiles Esri satélite
  await cdp.eval(`window.__lastMapExportMeta = null;`);
  await clickButtonContaining(cdp, "Baixar PNG (com mapa)");
  const metaSat = await waitFor(cdp, "window.__lastMapExportMeta", "meta export Satélite", 20000);
  console.log("[NB1/NB2 Satélite online]", JSON.stringify(metaSat));
  assert(metaSat.usedWebGL === true, "Satélite online NÃO deve disparar fallback!");
  assert(metaSat.scaleBar && metaSat.scaleBar.widthPx > 0 && /m|km/.test(metaSat.scaleBar.label), "NB2 barra de escala métrica no Satélite WebGL");

  // 6) População individual sob demanda via UI
  await clickButtonContaining(cdp, "Calcular população coberta");
  await waitForText(cdp, "WorldPop 2020 constrained (UNadj), ~100 m", "população individual exibida", 60000);
  const popInd = await fetch(`${BASE_URL}/api/coverages/${cov1Id}/population`, { method: "POST" }).then((r) => r.json());
  assert(popInd.population.population_strong + popInd.population.population_weak === popInd.population.population_total, "Invariante população individual");
  console.log("[OK] População individual:", JSON.stringify({
    strong: popInd.population.population_strong,
    weak: popInd.population.population_weak,
    total: popInd.population.population_total,
    source: popInd.population.source,
  }));

  // 7) Combinar as 2 coberturas (2 TX próximos) + testar população combinada + NB5
  const comb = await fetch(`${BASE_URL}/api/coverages/combine`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ coverage_ids: [cov1Id, cov2Id], name: "Comb Proxima NB5", mode: "best_signal" }),
  }).then((r) => r.json());
  assert(comb.id, "Combinação criada");

  await cdp.send("Page.navigate", { url: BASE_URL });
  await waitForText(cdp, "RadioPlan Local", "app recarregado para combinada");
  await clickButtonContaining(cdp, "Cobertura");
  await waitForText(cdp, "Combinar (2)", "sub-aba Combinar");
  await clickButtonContaining(cdp, "Combinar (2)");
  await waitForText(cdp, "Comb Proxima NB5", "combinada listada");
  await clickAnyContaining(cdp, "Comb Proxima NB5");
  await sleep(3000);

  // População combinada via UI
  await clickButtonContaining(cdp, "Calcular população coberta");
  await waitForText(cdp, "Redundância", "população combinada exibida", 45000);
  const popComb = await fetch(`${BASE_URL}/api/coverages/combined/${comb.id}/population?mode=overlap`, { method: "POST" }).then((r) => r.json());
  assert(popComb.population.population_strong + popComb.population.population_weak === popComb.population.population_total, "Invariante população combinada");
  console.log("[OK] População combinada:", JSON.stringify({
    strong: popComb.population.population_strong,
    weak: popComb.population.population_weak,
    total: popComb.population.population_total,
    redundant: popComb.population.population_redundant,
  }));

  // NB5: Exportar PNG da combinada com 2 TX próximos e verificar interseção ZERO das labelBoxes
  await cdp.eval(`window.__lastMapExportMeta = null;`);
  await clickButtonContaining(cdp, "Baixar PNG (com mapa)");
  const metaComb = await waitFor(cdp, "window.__lastMapExportMeta", "meta export combinada NB5", 20000);
  console.log("[NB5 Combinada 2 TX próximos]", JSON.stringify(metaComb));
  assert(metaComb.labelBoxes && metaComb.labelBoxes.length === 2, "Deve haver 2 labelBoxes na combinada");
  assert(!boxesIntersect(metaComb.labelBoxes[0].box, metaComb.labelBoxes[1].box), "NB5 FALHOU: caixas de rótulo TX se sobrepuseram!");
  console.log("[OK] NB5 interseção ZERO comprovada entre os 2 rótulos TX próximos");

  // 8) Painel de cache regional (status + limpeza)
  const cacheBefore = await fetch(`${BASE_URL}/api/cache/regional/status`).then((r) => r.json());
  console.log("[Cache regional antes]", JSON.stringify(cacheBefore));
  assert(cacheBefore.clutter.bytes > 0 && cacheBefore.population.bytes > 0, "Cache regional deve ter clutter e population > 0");
  await clickButtonContaining(cdp, "Individual");
  await waitForText(cdp, "Dados regionais (Cache)", "painel de cache regional visível");
  const delRes = await fetch(`${BASE_URL}/api/cache/regional/clutter`, { method: "DELETE" }).then((r) => r.json());
  assert(Array.isArray(delRes.cleared) && delRes.cleared.includes("clutter") && delRes.status.clutter.bytes === 0, "Limpeza clutter ok: " + JSON.stringify(delRes));
  const cacheAfter = await fetch(`${BASE_URL}/api/cache/regional/status`).then((r) => r.json());
  assert(cacheAfter.clutter.bytes === 0 && cacheAfter.population.bytes > 0, "Clutter zerado e population preservado");
  console.log("[OK] Painel cache regional status + limpeza comprovados");

  // 9) NB1 + NB2 — TILES BLOQUEADOS OFFLINE (Network.setBlockedURLs) no PNG e no PDF!
  allowBlockedTileFailures = true;
  await cdp.send("Network.setBlockedURLs", {
    urls: [
      "*://tile.openstreetmap.org/*",
      "*://*.tile.openstreetmap.org/*",
      "*://server.arcgisonline.com/*",
      "*://*.arcgisonline.com/*",
    ],
  });
  await cdp.send("Network.setCacheDisabled", { cacheDisabled: true });
  await cdp.send("Page.navigate", { url: BASE_URL });
  await waitForText(cdp, "RadioPlan Local", "app carregado offline tiles");
  await clickButtonContaining(cdp, "Cobertura");
  await waitForText(cdp, "Cob A Clutter", "Cob A listada offline");
  await clickAnyContaining(cdp, "Cob A Clutter");
  await sleep(2500);

  // 9a) PNG offline com tiles bloqueados → fallback claro + barra de escala NB2
  await cdp.eval(`window.__lastMapExportMeta = null;`);
  await clickButtonContaining(cdp, "Baixar PNG (com mapa)");
  const metaOffPng = await waitFor(cdp, "window.__lastMapExportMeta", "meta export PNG offline", 20000);
  console.log("[NB1/NB2 Offline PNG]", JSON.stringify(metaOffPng));
  assert(metaOffPng.usedWebGL === false, "Tiles bloqueados offline DEVEM disparar fallback no PNG!");
  assert(metaOffPng.scaleBar && metaOffPng.scaleBar.widthPx > 0, "NB2 barra de escala métrica no fallback PNG");

  // 9b) PDF offline com tiles bloqueados → fallback claro + barra de escala NB2
  await cdp.eval(`window.__lastMapExportMeta = null;`);
  await clickButtonContaining(cdp, "Baixar PDF");
  const metaOffPdf = await waitFor(cdp, "window.__lastMapExportMeta", "meta export PDF offline", 20000);
  console.log("[NB1/NB2 Offline PDF]", JSON.stringify(metaOffPdf));
  assert(metaOffPdf.usedWebGL === false, "Tiles bloqueados offline DEVEM disparar fallback no PDF!");
  assert(metaOffPdf.scaleBar && metaOffPdf.scaleBar.widthPx > 0, "NB2 barra de escala métrica no fallback PDF");

  // 10) Checar erros de console, página e HTTP
  console.log("consoleErrors:", consoleErrors.length, "pageErrors:", pageErrors.length, "badHttp:", badHttp.length);
  if (consoleErrors.length) console.error("consoleErrors:", consoleErrors);
  if (pageErrors.length) console.error("pageErrors:", pageErrors);
  if (badHttp.length) console.error("badHttp:", badHttp);
  assert(consoleErrors.length === 0, "Zero console.error");
  assert(pageErrors.length === 0, "Zero pageerror");
  assert(badHttp.length === 0, "Zero 4xx/5xx inesperados");

  ws.close();
  console.log("SMOKE_M7_CDP_PASS");
}

main().catch((e) => {
  console.error("SMOKE_M7_CDP_FAIL:", e);
  process.exit(1);
});
