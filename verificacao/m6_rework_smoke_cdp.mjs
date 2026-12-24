// Smoke retrabalho Marco 6 (B1/NB1/NB3/NB4): HTTP + Chrome Headless CDP
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { writeFileSync, mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const BASE = "http://127.0.0.1:8765";
const CDP_PORT = Number(process.env.CDP_PORT || 9232);
const OUT = process.env.OUT_DIR || mkdtempSync(join(tmpdir(), "m6-rework-"));

async function apiJson(path, init) {
  const res = await fetch(BASE + path, init);
  assert.ok(res.ok, `${init?.method || "GET"} ${path} -> HTTP ${res.status}`);
  return res.json();
}
async function waitJob(jobId) {
  const t0 = Date.now();
  while (Date.now() - t0 < 30000) {
    const st = await apiJson("/api/coverages/jobs/" + jobId);
    if (["completed", "failed", "cancelled"].includes(st.status)) return st;
    await new Promise((r) => setTimeout(r, 120));
  }
  throw new Error("timeout job " + jobId);
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function seedData() {
  const mk = (name, lat, lon) => apiJson("/api/sites", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name, lat, lon }) });
  const s1 = await mk("Morro da Cruz", -27.585, -48.532);
  const s2 = await mk("Ponte Hercílio", -27.593, -48.565);
  const covIds = [];
  for (const [s, nm] of [[s1, "Cobertura Smoke A"], [s2, "Cobertura Smoke B"]]) {
    const j = await apiJson("/api/coverages/jobs", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name: nm, site_id: s.id, freq_mhz: 915.0, max_range_km: 3.0, resolution: "rapida" }) });
    const st = await waitJob(j.job_id);
    assert.equal(st.status, "completed", nm);
    covIds.push(st.coverage_id);
  }
  const comb = await apiJson("/api/coverages/combine", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ coverage_ids: covIds, name: "Combinação Rework M6", mode: "best_signal" }) });
  console.log("SEED_OK:", { covIds, comb: comb.id, sources: comb.sources.map((s) => [s.lat, s.lon]) });
  return { covIds, comb };
}

async function main(ids) {
  const targets = await (await fetch(`http://127.0.0.1:${CDP_PORT}/json/list`)).json();
  const page = targets.find((t) => t.type === "page") || targets[0];
  const ws = new WebSocket(page.webSocketDebuggerUrl);
  await new Promise((res, rej) => { ws.addEventListener("open", res, { once: true }); ws.addEventListener("error", rej, { once: true }); });
  let seq = 1;
  const pending = new Map();
  const consoleErrors = [], pageErrors = [], httpErrors = [];
  const pdfPosts = [];
  ws.addEventListener("message", (ev) => {
    const msg = JSON.parse(String(ev.data));
    if (msg.id && pending.has(msg.id)) {
      const { resolve, reject } = pending.get(msg.id); pending.delete(msg.id);
      if (msg.error) reject(new Error(msg.error.message)); else resolve(msg.result);
    } else if (msg.method === "Runtime.consoleAPICalled" && msg.params.type === "error") {
      consoleErrors.push(msg.params.args.map((a) => a.value ?? a.description).join(" "));
    } else if (msg.method === "Runtime.exceptionThrown") {
      pageErrors.push(msg.params.exceptionDetails?.text || "exception");
    } else if (msg.method === "Network.responseReceived") {
      const { url, status } = msg.params.response;
      if (url.startsWith(BASE) && status >= 400) httpErrors.push({ url, status });
    } else if (msg.method === "Network.requestWillBeSent") {
      const rq = msg.params.request;
      if (rq.method === "POST" && rq.url.includes("/export.pdf")) pdfPosts.push({ url: rq.url, postData: rq.postData || "" });
    }
  });
  const send = (method, params = {}) => new Promise((resolve, reject) => { const id = seq++; pending.set(id, { resolve, reject }); ws.send(JSON.stringify({ id, method, params })); });
  const evalJs = async (expression) => {
    const r = await send("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true });
    if (r.exceptionDetails) throw new Error("JS exception: " + (r.exceptionDetails.exception?.description || r.exceptionDetails.text));
    return r.result?.value;
  };
  const clickText = (txt) => evalJs(`(() => { const b = [...document.querySelectorAll("button")].find(b => b.textContent?.includes(${JSON.stringify(txt)})); if (!b) throw new Error("botão não encontrado: " + ${JSON.stringify(txt)}); if (b.disabled) throw new Error("botão desabilitado: " + ${JSON.stringify(txt)}); b.click(); return true; })()`);

  await send("Page.enable"); await send("Runtime.enable"); await send("Network.enable");
  await send("Page.navigate", { url: BASE + "/" });
  await sleep(3000);

  // NB4
  await clickText("Enlaces"); await sleep(800);
  const linksTxt = await evalJs("document.body.innerText");
  const nb4 = {
    hasNewLabel: linksTxt.includes("Usar Modelo Dois Raios (LoS)"),
    hasRedundant: linksTxt.includes("Usar reflexão em dois raios (Modelo Dois Raios (LoS))"),
    hasFadeMargin: linksTxt.includes("Fade Margin"),
  };
  assert.deepEqual(nb4, { hasNewLabel: true, hasRedundant: false, hasFadeMargin: false }, "NB4/NB3 Marco 6");

  // Cobertura -> NB3 seletor
  await clickText("Cobertura"); await sleep(800);
  const resOptions = await evalJs("[...document.querySelectorAll('select option')].map(o => o.textContent)");
  assert.ok(resOptions.includes("Média (Padrão · 360×120 · ~8 s)"), "NB3 rótulo exato: " + JSON.stringify(resOptions));
  assert.ok(resOptions.some((t) => t.includes("Ultra (720×240")), "Ultra");
  assert.ok(resOptions.some((t) => t.includes("Máxima (1080×320")), "Máxima");

  // Combinar -> selecionar combinação
  await clickText("Combinar ("); await sleep(800);
  await evalJs(`(() => { const el = [...document.querySelectorAll("div")].find(d => d.className.includes("cursor-pointer") && d.textContent?.includes("Combinação Rework M6")); if (!el) throw new Error("combinação salva não encontrada"); el.click(); return true; })()`);
  await sleep(2500); // tiles + fitBounds

  // Info do mapa WebGL real
  const mapInfo = await evalJs(`(() => {
    const c = document.querySelector(".maplibregl-canvas");
    if (!c) throw new Error("canvas maplibre ausente");
    const off = document.createElement("canvas"); off.width = c.width; off.height = c.height;
    const ctx = off.getContext("2d"); ctx.drawImage(c, 0, 0);
    const d = ctx.getImageData(0, 0, c.width, c.height).data;
    const colors = new Set(); let dark = 0, n = 0;
    for (let i = 0; i < c.width * c.height; i += 37) { const o = i*4; colors.add(d[o]+","+d[o+1]+","+d[o+2]); if (d[o] < 12 && d[o+1] < 12 && d[o+2] < 12) dark++; n++; }
    return { w: c.width, h: c.height, cssW: c.clientWidth, cssH: c.clientHeight, dpr: window.devicePixelRatio, distinctColors: colors.size, darkFrac: dark / n };
  })()`);
  console.log("MAP_WEBGL:", mapInfo);

  // Interceptar downloads (anchor click)
  await evalJs(`(() => {
    window.__dl = [];
    const orig = HTMLAnchorElement.prototype.click;
    HTMLAnchorElement.prototype.click = function () {
      if (this.download) { window.__dl.push({ href: this.href, download: this.download }); return; }
      return orig.apply(this, arguments);
    };
    return true;
  })()`);

  await clickText("Baixar PNG (com mapa)");
  let pngHref = null;
  for (let i = 0; i < 60 && !pngHref; i++) { await sleep(100); pngHref = await evalJs("(window.__dl.find(x => x.download.endsWith('_mapa.png')) || {}).href || null"); }
  assert.ok(pngHref && pngHref.startsWith("data:image/png;base64,"), "PNG combinado capturado");
  const pngPath = join(OUT, "combinado_mapa.png");
  writeFileSync(pngPath, Buffer.from(pngHref.split(",")[1], "base64"));
  const pngDlName = await evalJs("window.__dl.find(x => x.download.endsWith('_mapa.png')).download");

  await clickText("Baixar PDF");
  let pdfHref = null;
  for (let i = 0; i < 80 && !pdfHref; i++) { await sleep(100); pdfHref = await evalJs("(window.__dl.find(x => x.download.endsWith('.pdf')) || {}).href || null"); }
  assert.ok(pdfHref, "PDF combinado baixado");
  await sleep(500);
  const combPost = pdfPosts.find((p) => p.url.includes(`/api/coverages/combined/${ids.comb.id}/export.pdf`));
  assert.ok(combPost, "POST /api/coverages/combined/{id}/export.pdf observado: " + JSON.stringify(pdfPosts.map((p) => p.url)));
  const body = JSON.parse(combPost.postData || "{}");
  assert.ok(typeof body.map_image_base64 === "string" && body.map_image_base64.startsWith("data:image/png;base64,"), "map_image_base64 presente no POST");
  const sentPath = join(OUT, "pdf_post_map_image.png");
  writeFileSync(sentPath, Buffer.from(body.map_image_base64.split(",")[1], "base64"));
  const pdfRes = await fetch(combPost.url, { method: "POST", headers: { "Content-Type": "application/json" }, body: combPost.postData });
  assert.equal(pdfRes.status, 200);
  const pdfPath = join(OUT, "combinado.pdf");
  writeFileSync(pdfPath, Buffer.from(await pdfRes.arrayBuffer()));

  ws.close();
  const result = {
    nb4, resOptions, mapInfo, pngDlName, pngPath,
    pdfPost: { url: combPost.url, mode: body.mode ?? null, mapB64Chars: body.map_image_base64.length },
    sentPath, pdfPath,
    consoleErrors, pageErrors, httpErrors,
  };
  console.log("CDP_RESULT:", JSON.stringify(result, null, 2));
  assert.deepEqual(consoleErrors, [], "zero console.error");
  assert.deepEqual(pageErrors, [], "zero pageerror");
  assert.deepEqual(httpErrors, [], "zero 4xx/5xx");
}

seedData().then(main).then(() => console.log("REWORK_SMOKE_BROWSER_PASS")).catch((e) => { console.error("SMOKE_FAILED:", e); process.exit(1); });
