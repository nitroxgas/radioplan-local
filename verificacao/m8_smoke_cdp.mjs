/**
 * Smoke CDP Marco 8 (Gate P8 CMD5)
 * Prova: modal MeshMonitor na aba Sites, salvar config/token (has_token=true, zero vazamento no DOM/API),
 * Testar conexão, Preview (dry-run), Sincronizar agora, novos sites na aba Sites e no mapa,
 * edição manual -> re-rodar preview vendo-o como protegido, 0 console.error, 0 pageerror, 0 4xx/5xx.
 */
const CDP_PORT = Number(process.env.CDP_PORT || 9224);
const BASE_URL = "http://127.0.0.1:8765";
const MOCK_URL = "http://127.0.0.1:" + (process.env.M8_MOCK_PORT || "18301");
const SENTINEL = "mm_v1_SMOKE_SECRET_2026";

function assert(cond, msg) {
  if (!cond) throw new Error("ASSERT FAIL: " + msg);
}

async function sleep(ms) {
  return new Promise((r) => setTimeout(r, ms));
}

async function getWsUrl() {
  for (let i = 0; i < 40; i++) {
    try {
      const res = await fetch(`http://127.0.0.1:${CDP_PORT}/json/list`);
      const list = await res.json();
      const page = list.find((t) => t.type === "page" && t.webSocketDebuggerUrl);
      if (page) return page.webSocketDebuggerUrl;
    } catch {}
    await sleep(250);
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

async function waitFor(cdp, predExpr, label, timeoutMs = 30000) {
  const t0 = Date.now();
  while (Date.now() - t0 < timeoutMs) {
    const ok = await cdp.eval(predExpr);
    if (ok) return ok;
    await sleep(200);
  }
  throw new Error("Timeout esperando: " + label);
}

async function waitForText(cdp, text, label, timeoutMs = 30000) {
  return waitFor(
    cdp,
    `Boolean(document.body && document.body.innerText && document.body.innerText.includes(${JSON.stringify(text)}))`,
    label,
    timeoutMs
  );
}

async function clickButtonContaining(cdp, text) {
  const ok = await cdp.eval(`(() => {
    const btns = [...document.querySelectorAll('button')];
    const b = btns.find(x => x.textContent && x.textContent.includes(${JSON.stringify(text)}) && !x.disabled);
    if (b) { b.click(); return true; }
    return false;
  })()`);
  assert(ok, "Botão não encontrado/habilitado: " + text);
}

async function setInputByPlaceholder(cdp, placeholderSubstr, value) {
  const ok = await cdp.eval(`(() => {
    const inputs = [...document.querySelectorAll('input')];
    const inp = inputs.find(x => (x.placeholder || '').includes(${JSON.stringify(placeholderSubstr)}));
    if (!inp) return false;
    const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
    setter.call(inp, ${JSON.stringify(value)});
    inp.dispatchEvent(new Event('input', { bubbles: true }));
    inp.dispatchEvent(new Event('change', { bubbles: true }));
    return true;
  })()`);
  assert(ok, "Input não encontrado para placeholder: " + placeholderSubstr);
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

  cdp.on("Runtime.consoleAPICalled", (p) => {
    if (p.type === "error") {
      consoleErrors.push((p.args || []).map((a) => a.value ?? a.description ?? "").join(" "));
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

  // 1) Abrir aplicação na aba Sites e abrir modal MeshMonitor
  await cdp.send("Page.navigate", { url: BASE_URL });
  await waitForText(cdp, "RadioPlan Local", "app carregou");
  await waitForText(cdp, "MeshMonitor", "botão MeshMonitor na aba Sites");
  await clickButtonContaining(cdp, "MeshMonitor");
  await waitForText(cdp, "1. Conexão e Token Bearer", "modal MeshMonitor carregado");
  console.log("[OK] Modal MeshMonitor aberto na aba Sites");

  // 2) Salvar URL do mock e salvar token (checar has_token=true e zero vazamento no DOM/API)
  await setInputByPlaceholder(cdp, "http://127.0.0.1:3001", MOCK_URL);
  await setInputByPlaceholder(cdp, "mm_v1_", SENTINEL);
  await clickButtonContaining(cdp, "Salvar token");
  await waitForText(cdp, "Token salvo com permissão restrita", "token salvo");

  const cfgResp = await fetch(`${BASE_URL}/api/integrations/meshmonitor/config`).then((r) => r.text());
  const cfgObj = JSON.parse(cfgResp);
  assert(cfgObj.has_token === true && cfgObj.token_source === "file", "has_token=true via file");
  assert(!cfgResp.includes(SENTINEL), "Token vazou na resposta da API!");
  const domHtml = await cdp.eval("document.documentElement.innerHTML");
  assert(!domHtml.includes(SENTINEL), "Token vazou no DOM!");
  console.log("[OK] Config e token salvos (has_token=true, mask=" + cfgObj.token_mask + ", zero vazamento no DOM/API)");

  // 3) Testar conexão
  await clickButtonContaining(cdp, "Testar conexão");
  await waitForText(cdp, "Conectado · 3 nó(s)", "teste de conexão OK");
  console.log("[OK] Testar conexão exibiu 3 nós");

  // 4) Preview (dry-run)
  await clickButtonContaining(cdp, "Ver prévia");
  await waitForText(cdp, "Prévia pronta: 2 novo(s), 0 atualizado(s), 0 protegido(s), 1 ignorado(s)", "preview dry-run");
  const sitesBefore = await fetch(`${BASE_URL}/api/sites`).then((r) => r.json());
  assert(sitesBefore.length === 0, "Preview não pode criar sites!");
  console.log("[OK] Preview dry-run exibiu 2 novos e 1 ignorado sem gravar sites");

  // 5) Sincronizar agora
  await clickButtonContaining(cdp, "Sincronizar agora");
  await waitForText(cdp, "Sincronização concluída: 2 criado(s)", "sync concluído");
  await cdp.eval("document.querySelector('button[aria-label=Fechar]')?.click()");
  await waitForText(cdp, "Morro da Cruz M8", "novo site visível na aba Sites");
  await waitForText(cdp, "Ilha Norte M8", "segundo site visível na aba Sites");
  console.log("[OK] Novos sites visíveis na aba Sites após sincronizar");

  // 6) Editar manualmente o site 1 + mutar nome remoto no mock -> re-rodar preview vendo-o como protegido
  const sitesAfter = await fetch(`${BASE_URL}/api/sites`).then((r) => r.json());
  const mdc = sitesAfter.find((s) => s.name === "Morro da Cruz M8");
  assert(mdc && mdc.id, "Morro da Cruz M8 encontrado");
  const updRes = await fetch(`${BASE_URL}/api/sites/${mdc.id}`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name: "Morro da Cruz Editado" }),
  });
  assert(updRes.ok, "Edição manual do site OK");
  await fetch(`${MOCK_URL}/__mutate_node1`, { method: "POST" });

  await clickButtonContaining(cdp, "MeshMonitor");
  await waitForText(cdp, "1. Conexão e Token Bearer", "modal reaberto e carregado");
  await clickButtonContaining(cdp, "Ver prévia");
  await waitForText(cdp, "1 protegido(s)", "site editado exibido como protegido no preview");
  console.log("[OK] Site editado manualmente apareceu como protegido no preview");

  // 7) Verificar saúde: 0 console.error, 0 pageerror, 0 4xx/5xx
  console.log("consoleErrors:", consoleErrors.length, "pageErrors:", pageErrors.length, "badHttp:", badHttp.length);
  if (consoleErrors.length) console.error("consoleErrors:", consoleErrors);
  if (pageErrors.length) console.error("pageErrors:", pageErrors);
  if (badHttp.length) console.error("badHttp:", badHttp);
  assert(consoleErrors.length === 0, "Zero console.error");
  assert(pageErrors.length === 0, "Zero pageerror");
  assert(badHttp.length === 0, "Zero 4xx/5xx inesperados");

  ws.close();
  console.log("SMOKE_M8_CDP_PASS");
}

main().catch((e) => {
  console.error("SMOKE_M8_CDP_FAIL:", e);
  process.exit(1);
});
