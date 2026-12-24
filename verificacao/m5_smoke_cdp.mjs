// Smoke HTTP + Chrome Headless CDP — Marco 5 (4 abas, upload .ant, SVG 2D H/V, Canvas 3D getImageData, seletores RF)
import assert from "node:assert/strict";

const BASE = "http://127.0.0.1:8765";
const CDP_PORT = Number(process.env.CDP_PORT || 9233);
const ANT_FILE = process.env.ANT_FILE;
assert.ok(ANT_FILE, "ANT_FILE precisa ser informado");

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

  const rBuiltins = await fetch(BASE + "/api/antennas/builtins");
  assert.equal(rBuiltins.status, 200);
  const builtins = await rBuiltins.json();
  assert.equal(builtins.length, 4);

  console.log("HTTP_OK:", { assets, builtins: builtins.length });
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
  await send("DOM.enable");
  await send("Page.navigate", { url: BASE + "/" });
  await new Promise((r) => setTimeout(r, 2500));

  const evalJs = async (expression) => {
    const r = await send("Runtime.evaluate", { expression, returnByValue: true, awaitPromise: true });
    if (r.exceptionDetails) throw new Error("eval exception: " + JSON.stringify(r.exceptionDetails));
    return r.result.value;
  };

  const clickButtonExact = async (label) => {
    const ok = await evalJs(`(() => {
      const btns = Array.from(document.querySelectorAll('button'));
      const el = btns.find((b) => (b.textContent || '').trim() === ${JSON.stringify(label)});
      if (!el || el.disabled) return false;
      el.click();
      return true;
    })()`);
    assert.equal(ok, true, "clicar botao: " + label);
    await new Promise((r) => setTimeout(r, 500));
  };

  // 1) Navegar pelas 4 abas: Sites -> Antenas
  await clickButtonExact("Sites");
  await clickButtonExact("Antenas");

  // 2) Upload real de arquivo .ant via DOM.setFileInputFiles
  const doc = await send("DOM.getDocument", { depth: -1 });
  const q = await send("DOM.querySelector", {
    nodeId: doc.root.nodeId,
    selector: '[data-testid=\"antenna-file-input\"]',
  });
  assert.ok(q.nodeId > 0, "input file .ant encontrado");
  await send("DOM.setFileInputFiles", { nodeId: q.nodeId, files: [ANT_FILE] });
  await new Promise((r) => setTimeout(r, 1200));

  const antText = await evalJs("document.getElementById('root')?.innerText || ''");
  assert.ok(antText.includes("smoke_yagi"), "antena importada listada na UI");

  // 3) Validar SVG 2D H/V (paths não vazios + mudança real ao rotacionar azimute)
  const hPath0 = await evalJs("document.querySelector('[data-testid=\"antenna-polar-h-path\"]')?.getAttribute('d') || ''");
  const vPath0 = await evalJs("document.querySelector('[data-testid=\"antenna-polar-v-path\"]')?.getAttribute('d') || ''");
  assert.ok(hPath0.length > 100 && vPath0.length > 100, "SVG 2D H e V com geometria real");

  // Mudar slider de azimute para 90° (dispara setter nativo + input event para React)
  await evalJs(`(() => {
    const inp = document.querySelector('[data-testid=\"antenna-az-slider\"]');
    const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
    setter.call(inp, '90');
    inp.dispatchEvent(new Event('input', { bubbles: true }));
    inp.dispatchEvent(new Event('change', { bubbles: true }));
  })()`);
  await new Promise((r) => setTimeout(r, 300));
  const hPath90 = await evalJs("document.querySelector('[data-testid=\"antenna-polar-h-path\"]')?.getAttribute('d') || ''");
  assert.notEqual(hPath0, hPath90, "SVG 2D horizontal rotaciona ao vivo com azimute");

  // 4) Validar Canvas 3D via getImageData (não vazio/não uniforme + muda ao trocar vistas Isométrica -> Topo (H) -> Lateral (V))
  const canvasStats = async () =>
    evalJs(`(() => {
      const c = document.querySelector('[data-testid=\"antenna-3d-canvas\"]');
      const ctx = c.getContext('2d');
      const d = ctx.getImageData(0, 0, c.width, c.height).data;
      let nonBg = 0;
      let hash = 0;
      for (let i = 0; i < d.length; i += 4) {
        const r = d[i], g = d[i+1], b = d[i+2];
        // fundo é #020617 (2, 6, 23)
        if (r !== 2 || g !== 6 || b !== 23) nonBg++;
        hash = ((hash * 31) + r + g * 3 + b * 7) >>> 0;
      }
      return { nonBg, hash };
    })()`);

  await clickButtonExact("Isométrica");
  const stIso = await canvasStats();
  await clickButtonExact("Topo (H)");
  const stTop = await canvasStats();
  await clickButtonExact("Lateral (V)");
  const stLat = await canvasStats();

  assert.ok(stIso.nonBg > 1000 && stTop.nonBg > 1000 && stLat.nonBg > 1000, "Canvas 3D com pixels desenhados");
  assert.notEqual(stIso.hash, stTop.hash, "Canvas 3D muda de Isométrica para Topo (H)");
  assert.notEqual(stTop.hash, stLat.hash, "Canvas 3D muda de Topo (H) para Lateral (V)");

  // 5) Conferir seletor .ant em Cobertura e Enlaces
  await clickButtonExact("Cobertura");
  const covOpts = await evalJs("Array.from(document.querySelector('[data-testid=\"coverage-antenna-select\"]')?.options || []).map(o => o.text)");
  assert.ok(covOpts.some((t) => t.includes("smoke_yagi")), "antena .ant presente no seletor de Cobertura");

  await clickButtonExact("Enlaces");
  const linkOpts = await evalJs("Array.from(document.querySelector('[data-testid=\"link-tx-antenna-select\"]')?.options || []).map(o => o.text)");
  assert.ok(linkOpts.some((t) => t.includes("smoke_yagi")), "antena .ant presente no seletor TX de Enlaces");

  ws.close();
  console.log("CDP_OK:", {
    tabsTested: ["Sites", "Antenas", "Cobertura", "Enlaces"],
    svg2dRotated: hPath0 !== hPath90,
    canvas3d: { iso: stIso, top: stTop, lat: stLat },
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
