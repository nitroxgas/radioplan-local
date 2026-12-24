// Smoke Marco 6: HTTP + Chrome Headless CDP (Node 24 nativo)
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { writeFileSync, mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const BASE = "http://127.0.0.1:8765";
const CDP_PORT = Number(process.env.CDP_PORT || 9231);

async function apiJson(path, init) {
  const res = await fetch(BASE + path, init);
  assert.ok(res.ok, `${init?.method || "GET"} ${path} -> HTTP ${res.status}`);
  return res.json();
}

async function waitJob(jobId) {
  const t0 = Date.now();
  while (Date.now() - t0 < 30000) {
    const st = await apiJson("/api/coverages/jobs/" + jobId);
    if (st.status === "completed" || st.status === "failed" || st.status === "cancelled") return st;
    await new Promise((r) => setTimeout(r, 120));
  }
  throw new Error("timeout aguardando job " + jobId);
}

async function seedData() {
  const s1 = await apiJson("/api/sites", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name: "Morro da Cruz", lat: -27.585, lon: -48.532 }),
  });
  const s2 = await apiJson("/api/sites", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name: "Ponte Hercílio", lat: -27.593, lon: -48.565 }),
  });
  const link = await apiJson("/api/links", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      name: "Enlace Smoke M6",
      tx_site_id: s1.id,
      rx_site_id: s2.id,
      freq_mhz: 915.0,
      step_m: 100.0,
    }),
  });
  const j1 = await apiJson("/api/coverages/jobs", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      name: "Cobertura Smoke A",
      site_id: s1.id,
      freq_mhz: 915.0,
      max_range_km: 3.0,
      resolution: "rapida",
    }),
  });
  const st1 = await waitJob(j1.job_id);
  assert.equal(st1.status, "completed", "cobertura A");

  const j2 = await apiJson("/api/coverages/jobs", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      name: "Cobertura Smoke B",
      site_id: s2.id,
      freq_mhz: 915.0,
      max_range_km: 3.0,
      resolution: "rapida",
    }),
  });
  const st2 = await waitJob(j2.job_id);
  assert.equal(st2.status, "completed", "cobertura B");

  const comb = await apiJson("/api/coverages/combine", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      coverage_ids: [st1.coverage_id, st2.coverage_id],
      name: "Combinação Smoke M6",
      mode: "best_signal",
    }),
  });

  console.log("SEED_OK:", { s1: s1.id, s2: s2.id, link: link.id, cov1: st1.coverage_id, cov2: st2.coverage_id, comb: comb.id });
  return { s1, s2, link, cov1Id: st1.coverage_id, cov2Id: st2.coverage_id, comb };
}

async function verifyPdfs(ids) {
  const tmp = mkdtempSync(join(tmpdir(), "m6-pdf-"));
  try {
    const checks = [
      { name: "cov.pdf", url: `/api/coverages/${ids.cov1Id}/export.pdf`, mustContain: ["Cobertura", "km²", "Frequência"] },
      { name: "comb.pdf", url: `/api/coverages/combined/${ids.comb.id}/export.pdf?mode=best_signal`, mustContain: ["Combinação", "Sobreposição", "km²"] },
      { name: "link.pdf", url: `/api/links/${ids.link.id}/export.pdf`, mustContain: ["Enlace", "Margem de Desvanecimento", "Fresnel"] },
    ];
    for (const c of checks) {
      const res = await fetch(BASE + c.url);
      assert.equal(res.status, 200, c.url);
      assert.ok((res.headers.get("content-type") || "").includes("application/pdf"), c.url + " content-type");
      const buf = Buffer.from(await res.arrayBuffer());
      assert.ok(buf.subarray(0, 5).toString("ascii") === "%PDF-", c.url + " header %PDF-");
      const fp = join(tmp, c.name);
      writeFileSync(fp, buf);
      const txt = execFileSync("pdftotext", [fp, "-"], { encoding: "utf8" });
      for (const token of c.mustContain) {
        assert.ok(txt.includes(token), `${c.name} deveria conter "${token}"`);
      }
      console.log("PDF_OK:", { file: c.name, bytes: buf.length, tokens: c.mustContain });
    }
  } finally {
    rmSync(tmp, { recursive: true, force: true });
  }
}

async function cdpChecks(ids) {
  const targets = await (await fetch(`http://127.0.0.1:${CDP_PORT}/json/list`)).json();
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
  const apiErrors = [];

  ws.addEventListener("message", (ev) => {
    const msg = JSON.parse(String(ev.data));
    if (msg.id && pending.has(msg.id)) {
      const { resolve, reject } = pending.get(msg.id);
      pending.delete(msg.id);
      if (msg.error) reject(new Error(msg.error.message));
      else resolve(msg.result);
    } else if (msg.method === "Runtime.consoleAPICalled" && msg.params.type === "error") {
      consoleErrors.push(msg.params.args.map((a) => a.value ?? a.description).join(" "));
    } else if (msg.method === "Runtime.exceptionThrown") {
      pageErrors.push(msg.params.exceptionDetails?.text || "exception");
    } else if (msg.method === "Network.responseReceived") {
      const { url, status } = msg.params.response;
      if (url.startsWith(BASE + "/api/") && status >= 400) {
        apiErrors.push({ url, status });
      }
    }
  });

  const send = (method, params = {}) =>
    new Promise((resolve, reject) => {
      const id = seq++;
      pending.set(id, { resolve, reject });
      ws.send(JSON.stringify({ id, method, params }));
    });

  const evalJs = async (expression) => {
    const r = await send("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true });
    if (r.exceptionDetails) {
      throw new Error("JS exception: " + (r.exceptionDetails.exception?.description || r.exceptionDetails.text));
    }
    return r.result?.value;
  };

  await send("Page.enable");
  await send("Runtime.enable");
  await send("Network.enable");
  await send("Page.navigate", { url: BASE + "/" });
  await new Promise((r) => setTimeout(r, 2500));

  // 1) Aba Enlaces: conferir ausência de "Fade Margin" e "Two-Ray em LoS" (NB3), clicar Editar enlace (P1) e Atualizar enlace
  await evalJs(`(() => {
    const btn = [...document.querySelectorAll("button")].find(b => b.textContent?.includes("Enlaces"));
    if (!btn) throw new Error("Botão Enlaces não encontrado");
    btn.click();
  })()`);
  await new Promise((r) => setTimeout(r, 800));

  const linksText = await evalJs(`document.body.innerText`);
  assert.ok(!linksText.includes("Fade Margin"), "NB3: 'Fade Margin' não deve aparecer no DOM");
  assert.ok(!linksText.includes("Two-Ray em LoS"), "NB3: 'Two-Ray em LoS' não deve aparecer no DOM");
  assert.ok(linksText.includes("Modelo Dois Raios (LoS)"), "NB3: 'Modelo Dois Raios (LoS)' visível");

  // Clicar no botão Editar do enlace salvo
  await evalJs(`(() => {
    const btn = document.querySelector('button[title="Editar enlace"]');
    if (!btn) throw new Error("Botão Editar enlace não encontrado");
    btn.click();
  })()`);
  await new Promise((r) => setTimeout(r, 900));

  const editLinkState = await evalJs(`(() => {
    const txt = document.body.innerText;
    return {
      hasBadge: txt.includes("Editando: Enlace Smoke M6"),
      hasUpdateBtn: txt.includes("Atualizar enlace"),
      hasCopyBtn: txt.includes("Salvar como cópia"),
      hasPdfBtn: txt.includes("Baixar PDF"),
      hasMargem: txt.includes("Margem de Desvanecimento"),
    };
  })()`);
  assert.deepEqual(editLinkState, {
    hasBadge: true, hasUpdateBtn: true, hasCopyBtn: true, hasPdfBtn: true, hasMargem: true,
  }, "LinksTab edição in-place + NB3 + PDF");

  // Testar Atualizar enlace (PUT)
  await evalJs(`(() => {
    const btn = [...document.querySelectorAll("button")].find(b => b.textContent?.includes("Atualizar enlace"));
    if (!btn || btn.disabled) throw new Error("Botão Atualizar enlace desabilitado");
    btn.click();
  })()`);
  await new Promise((r) => setTimeout(r, 800));

  // 2) Aba Cobertura: conferir seletor Ultra/Máxima (P4), Editar cobertura (P1), Renomear e Baixar PNG (com mapa) (P3)
  await evalJs(`(() => {
    const btn = [...document.querySelectorAll("button")].find(b => b.textContent?.includes("Cobertura"));
    if (!btn) throw new Error("Botão Cobertura não encontrado");
    btn.click();
  })()`);
  await new Promise((r) => setTimeout(r, 800));

  const resOptions = await evalJs(`[...document.querySelectorAll("select option")].map(o => o.textContent)`);
  assert.ok(resOptions.some(t => t.includes("Ultra (720×240")), "P4: opção Ultra com grade e tempo");
  assert.ok(resOptions.some(t => t.includes("Máxima (1080×320")), "P4: opção Máxima com grade e tempo");

  // Clicar em Editar cobertura
  await evalJs(`(() => {
    const btn = document.querySelector('button[title="Editar cobertura"]');
    if (!btn) throw new Error("Botão Editar cobertura não encontrado");
    btn.click();
  })()`);
  await new Promise((r) => setTimeout(r, 800));

  const covEditState = await evalJs(`(() => {
    const txt = document.body.innerText;
    return {
      hasBadge: txt.includes("Editando cobertura:"),
      hasRecalc: txt.includes("Recalcular e atualizar"),
      hasCopy: txt.includes("Calcular como cópia"),
      hasRename: txt.includes("Renomear"),
      hasPngMap: txt.includes("Baixar PNG (com mapa)"),
      hasPdf: txt.includes("Baixar PDF"),
      hasKmz: txt.includes("Baixar KMZ"),
    };
  })()`);
  assert.deepEqual(covEditState, {
    hasBadge: true, hasRecalc: true, hasCopy: true, hasRename: true, hasPngMap: true, hasPdf: true, hasKmz: true,
  }, "CoverageTab edição + P2/P3");

  // Interceptar clique em Baixar PNG (com mapa) para validar o dataURL PNG gerado sem SecurityError!
  const pngCheck = await evalJs(`(async () => {
    let capturedHref = null;
    let capturedDownload = null;
    const origClick = HTMLAnchorElement.prototype.click;
    HTMLAnchorElement.prototype.click = function() {
      if (this.download && this.download.endsWith("_mapa.png")) {
        capturedHref = this.href;
        capturedDownload = this.download;
        return;
      }
      return origClick.apply(this, arguments);
    };
    try {
      const btn = [...document.querySelectorAll("button")].find(b => b.textContent?.includes("Baixar PNG (com mapa)"));
      if (!btn) throw new Error("Botão Baixar PNG (com mapa) não encontrado");
      btn.click();
      for (let i = 0; i < 40 && !capturedHref; i++) {
        await new Promise(r => setTimeout(r, 100));
      }
      return {
        download: capturedDownload,
        isPngDataUrl: typeof capturedHref === "string" && capturedHref.startsWith("data:image/png;base64,"),
        length: capturedHref ? capturedHref.length : 0,
      };
    } finally {
      HTMLAnchorElement.prototype.click = origClick;
    }
  })()`);
  assert.equal(pngCheck.isPngDataUrl, true, "PNG com mapa base gerado sem SecurityError");
  assert.ok(pngCheck.length > 5000, "PNG com mapa base não vazio (" + pngCheck.length + " chars)");

  // 3) Sub-aba Combinar Coberturas: Editar combinação (P1) + Atualizar combinação + Baixar PNG (com mapa) + Baixar PDF
  await evalJs(`(() => {
    const btn = [...document.querySelectorAll("button")].find(b => b.textContent?.includes("Combinar"));
    if (!btn) throw new Error("Botão Combinar não encontrado");
    btn.click();
  })()`);
  await new Promise((r) => setTimeout(r, 600));

  await evalJs(`(() => {
    const btn = document.querySelector('button[title="Editar combinação"]');
    if (!btn) throw new Error("Botão Editar combinação não encontrado");
    btn.click();
  })()`);
  await new Promise((r) => setTimeout(r, 600));

  const combEditState = await evalJs(`(() => {
    const txt = document.body.innerText;
    return {
      hasBadge: txt.includes("Editando combinação: Combinação Smoke M6"),
      hasUpdate: txt.includes("Atualizar combinação"),
      hasNew: txt.includes("Salvar como nova combinação"),
      hasPngMap: txt.includes("Baixar PNG (com mapa)"),
      hasPdf: txt.includes("Baixar PDF"),
    };
  })()`);
  assert.deepEqual(combEditState, {
    hasBadge: true, hasUpdate: true, hasNew: true, hasPngMap: true, hasPdf: true,
  }, "CombineCoveragePanel edição + P2/P3");

  // Clicar Atualizar combinação (PUT)
  await evalJs(`(() => {
    const btn = [...document.querySelectorAll("button")].find(b => b.textContent?.includes("Atualizar combinação"));
    if (!btn || btn.disabled) throw new Error("Botão Atualizar combinação desabilitado");
    btn.click();
  })()`);
  await new Promise((r) => setTimeout(r, 1000));

  ws.close();

  assert.deepEqual(consoleErrors, [], "zero console.error");
  assert.deepEqual(pageErrors, [], "zero pageerror");
  assert.deepEqual(apiErrors, [], "zero 4xx/5xx em /api/*");

  console.log("CDP_OK:", {
    editLinkState,
    resOptionsCount: resOptions.length,
    covEditState,
    pngCheck,
    combEditState,
    consoleErrors: consoleErrors.length,
    pageErrors: pageErrors.length,
    apiErrors: apiErrors.length,
  });
}

(async () => {
  const ids = await seedData();
  await verifyPdfs(ids);
  await cdpChecks(ids);
  console.log("MARCO6_SMOKE_ALL_PASS");
})().catch((err) => {
  console.error("SMOKE_FAILED:", err);
  process.exit(1);
});
