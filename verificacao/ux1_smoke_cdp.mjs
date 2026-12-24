// Smoke CDP Polimento UX 1: ordem alfabética pt-BR dos seletores + veredito UI x PDF.
import fs from "node:fs";
import path from "node:path";
import { execFileSync } from "node:child_process";

const CDP_PORT = Number(process.env.CDP_PORT || 9225);
const BASE_URL = "http://127.0.0.1:8765";
const DL_DIR = process.env.UX1_DL_DIR;

function assert(cond, msg) { if (!cond) throw new Error("ASSERT FAIL: " + msg); }
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function getWsUrl() {
  for (let i = 0; i < 40; i++) {
    try {
      const list = await (await fetch("http://127.0.0.1:" + CDP_PORT + "/json/list")).json();
      const page = list.find((t) => t.type === "page" && t.webSocketDebuggerUrl);
      if (page) return page.webSocketDebuggerUrl;
    } catch {}
    await sleep(250);
  }
  throw new Error("Chrome CDP não ficou pronto");
}

class CDP {
  constructor(ws) {
    this.ws = ws; this.id = 0; this.pending = new Map(); this.listeners = new Map();
    ws.onmessage = (ev) => {
      const msg = JSON.parse(ev.data);
      if (msg.id && this.pending.has(msg.id)) {
        const { resolve, reject } = this.pending.get(msg.id);
        this.pending.delete(msg.id);
        if (msg.error) reject(new Error(JSON.stringify(msg.error))); else resolve(msg.result);
      } else if (msg.method) {
        for (const fn of this.listeners.get(msg.method) || []) fn(msg.params);
      }
    };
  }
  on(m, fn) { if (!this.listeners.has(m)) this.listeners.set(m, []); this.listeners.get(m).push(fn); }
  send(method, params = {}) {
    const id = ++this.id;
    return new Promise((resolve, reject) => { this.pending.set(id, { resolve, reject }); this.ws.send(JSON.stringify({ id, method, params })); });
  }
  async eval(expression) {
    const r = await this.send("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true });
    if (r.exceptionDetails) throw new Error("Eval error: " + JSON.stringify(r.exceptionDetails));
    return r.result ? r.result.value : undefined;
  }
}

async function waitFor(cdp, expr, label, timeoutMs = 30000) {
  const t0 = Date.now();
  while (Date.now() - t0 < timeoutMs) { const ok = await cdp.eval(expr); if (ok) return ok; await sleep(200); }
  throw new Error("Timeout esperando: " + label);
}
const waitText = (cdp, text, label) =>
  waitFor(cdp, "Boolean(document.body && document.body.innerText && document.body.innerText.includes(" + JSON.stringify(text) + "))", label);
async function clickButton(cdp, text) {
  const ok = await cdp.eval("(() => { const b = [...document.querySelectorAll('button')].find(x => x.textContent && x.textContent.includes(" + JSON.stringify(text) + ") && !x.disabled); if (b) { b.click(); return true; } return false; })()");
  assert(ok, "Botão não encontrado: " + text);
}

// Opções de um <select> que contém o placeholder dado (sem o placeholder)
const optionsExpr = (placeholder) => "(() => { const s = [...document.querySelectorAll('select')].find(x => [...x.options].some(o => (o.textContent||'').includes(" + JSON.stringify(placeholder) + "))); return s ? [...s.options].filter(o => o.value !== '').map(o => o.textContent) : null; })()";

async function main() {
  const ws = new WebSocket(await getWsUrl());
  await new Promise((res, rej) => { ws.onopen = res; ws.onerror = rej; });
  const cdp = new CDP(ws);
  const consoleErrors = [], pageErrors = [], badHttp = [], calcIds = [];
  cdp.on("Runtime.consoleAPICalled", (p) => { if (p.type === "error") consoleErrors.push((p.args || []).map((a) => a.value ?? a.description ?? "").join(" ")); });
  cdp.on("Runtime.exceptionThrown", (p) => pageErrors.push(p.exceptionDetails?.text || JSON.stringify(p)));
  cdp.on("Network.responseReceived", (p) => { const u = p.response?.url || ""; const s = p.response?.status || 0; if (u.startsWith(BASE_URL) && s >= 400) badHttp.push(s + " " + u); if (u === BASE_URL + "/api/links/calculate" && s === 200) calcIds.push(p.requestId); });
  await cdp.send("Page.enable"); await cdp.send("Runtime.enable"); await cdp.send("Network.enable");
  await cdp.send("Emulation.setDeviceMetricsOverride", { width: 1440, height: 900, deviceScaleFactor: 1, mobile: false });
  await cdp.send("Browser.setDownloadBehavior", { behavior: "allow", downloadPath: DL_DIR });

  // Sites em ordem de criação NÃO alfabética, com acentos, números e homônimos
  const seed = [
    ["zeta", -27.60, -48.50], ["Nó 10", -27.58, -48.57], ["Érico", -27.57, -48.56], ["Bairro", -27.56, -48.55],
    ["Água", -27.55, -48.54], ["Nó 2", -27.54, -48.53], ["Faro", -27.53, -48.52], ["Morro da Cruz", -27.585, -48.532],
    ["Ilha Norte", -27.435, -48.41],
  ];
  for (const [name, lat, lon] of seed) {
    const r = await fetch(BASE_URL + "/api/sites", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name, lat, lon }) });
    assert(r.ok, "criar site " + name);
  }
  const expected = ["Água", "Bairro", "Érico", "Faro", "Ilha Norte", "Morro da Cruz", "Nó 2", "Nó 10", "zeta"];

  await cdp.send("Page.navigate", { url: BASE_URL });
  await waitText(cdp, "RadioPlan Local", "app carregou");

  // LinksTab: TX e RX
  await clickButton(cdp, "Enlaces");
  await waitFor(cdp, "(() => { const o = " + optionsExpr("Selecione TX...") + "; return o && o.length === 9; })()", "seletor TX com 9 sites");
  const tx = await cdp.eval(optionsExpr("Selecione TX..."));
  const rx = await cdp.eval(optionsExpr("Selecione RX..."));
  console.log("[UX-1 TX options]", JSON.stringify(tx));
  console.log("[UX-1 RX options]", JSON.stringify(rx));
  assert(JSON.stringify(tx) === JSON.stringify(expected), "TX fora de ordem alfabética pt-BR");
  assert(JSON.stringify(rx) === JSON.stringify(expected), "RX fora de ordem alfabética pt-BR");

  // CoverageTab: site
  await clickButton(cdp, "Cobertura");
  await waitFor(cdp, "(() => { const o = " + optionsExpr("Selecione o site...") + "; return o && o.length === 9; })()", "seletor site cobertura com 9 sites");
  const cov = await cdp.eval(optionsExpr("Selecione o site..."));
  console.log("[UX-1 Coverage site options]", JSON.stringify(cov));
  assert(JSON.stringify(cov) === JSON.stringify(expected), "Seletor de site da Cobertura fora de ordem");

  // UX-2: enlace Morro da Cruz -> Ilha Norte
  await clickButton(cdp, "Enlaces");
  await waitFor(cdp, optionsExpr("Selecione TX..."), "voltar Enlaces");
  const sites = await (await fetch(BASE_URL + "/api/sites")).json();
  const mdc = sites.find((s) => s.name === "Morro da Cruz");
  const ilha = sites.find((s) => s.name === "Ilha Norte");
  await cdp.eval("(() => { const sels = [...document.querySelectorAll('select')]; const tx = sels.find(s => [...s.options].some(o => (o.textContent||'').includes('Selecione TX...'))); const rx = sels.find(s => [...s.options].some(o => (o.textContent||'').includes('Selecione RX...'))); const set = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value').set; set.call(tx, '" + mdc.id + "'); tx.dispatchEvent(new Event('change', { bubbles: true })); set.call(rx, '" + ilha.id + "'); rx.dispatchEvent(new Event('change', { bubbles: true })); })()");
  await waitFor(cdp, "Boolean(document.querySelector('[data-testid=field-verdict-card]'))", "cartão de veredito", 45000);
  const ui = await cdp.eval("(() => ({ label: document.querySelector('[data-testid=field-verdict-label]').textContent.trim(), summary: document.querySelector('[data-testid=field-verdict-summary]').textContent.trim(), card: document.querySelector('[data-testid=field-verdict-card]').innerText }))()");
  console.log("[UX-2 UI label]", ui.label);
  console.log("[UX-2 UI summary]", ui.summary);

  assert(calcIds.length > 0, "nenhuma resposta de /api/links/calculate capturada");
  const calc = JSON.parse((await cdp.send("Network.getResponseBody", { requestId: calcIds[calcIds.length - 1] })).body);
  const apiV = calc.result.field_verdict;
  console.log("[UX-2 API verdict]", JSON.stringify({ status: apiV.status, label: apiV.label, margin: calc.result.fade_margin_db, fresnel_pct: calc.result.min_clearance_pct }));
  assert(ui.label === apiV.label, "rótulo UI != API");
  assert(ui.summary === apiV.summary, "resumo UI != API");

  // Baixar PDF pelo botão da UI e comparar
  await clickButton(cdp, "Baixar PDF");
  let pdfPath = null;
  for (let i = 0; i < 100; i++) {
    const files = fs.readdirSync(DL_DIR).filter((f) => f.endsWith(".pdf"));
    if (files.length) { pdfPath = path.join(DL_DIR, files[0]); break; }
    await sleep(200);
  }
  assert(pdfPath, "PDF não baixado pela UI");
  const txt = execFileSync("pdftotext", ["-enc", "UTF-8", pdfPath, "-"], { encoding: "utf-8" });
  const norm = txt.replace(/\s+/g, " ");
  const qCount = (txt.match(/\?/g) || []).length;
  console.log("[UX-2 PDF] tem título:", norm.includes("Veredito de Viabilidade em Campo"), "| tem rótulo:", norm.includes(ui.label), "| tem resumo:", norm.includes(ui.summary.replace(/\s+/g, " ")), "| '?' =", qCount);
  assert(norm.includes("Veredito de Viabilidade em Campo"), "PDF sem bloco de veredito");
  assert(norm.includes(ui.label), "PDF sem o rótulo da UI");
  if (!norm.includes(ui.summary.replace(/\s+/g, " "))) { const k = norm.indexOf("Veredito de Viabilidade"); console.log("[UX-2 PDF excerpt]", norm.slice(k, k + 700)); }
  assert(norm.includes(ui.summary.replace(/\s+/g, " ")), "PDF sem o resumo da UI");
  assert(qCount === 0, "PDF contém '?'");
  const pdfFactors = apiV.factors.map((f) => f.label);
  for (const fl of pdfFactors) assert(norm.includes(fl), "PDF sem fator " + fl);

  console.log("consoleErrors:", consoleErrors.length, "pageErrors:", pageErrors.length, "badHttp:", badHttp.length);
  if (consoleErrors.length) console.error("consoleErrors:", consoleErrors);
  if (pageErrors.length) console.error("pageErrors:", pageErrors);
  if (badHttp.length) console.error("badHttp:", badHttp);
  assert(consoleErrors.length === 0 && pageErrors.length === 0 && badHttp.length === 0, "erros no smoke");
  ws.close();
  console.log("SMOKE_UX1_CDP_PASS");
}

main().catch((e) => { console.error("SMOKE_UX1_CDP_FAIL:", e); process.exit(1); });
