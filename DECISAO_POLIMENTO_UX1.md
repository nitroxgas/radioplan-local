# DECISAO_POLIMENTO_UX1 — Polimento UX 1 + Paridade Windows (`RadioPlan Local`)

- **Data:** 2026-12-24
- **Status:** APROVADA (EngDir + Eng QA com ajustes U1–U4)
- **Pasta / Repo:** `/workspace/radio-mobile-clone/app` · `https://github.com/nitroxgas/radioplan-local` (branch `main`, base `b8bdc42`)
- **Escopo:** pacote curto de polimento pós-Fase 2 pedido por George via Groku CEO (sem atualizar `GDeskTRT` até novo OK).

## O que fazer

### 1. UX-1 — Ordem alfabética `pt-BR` nos seletores de nós/sites (U2)
- Criar helper puro e imutável no frontend `sortSitesAlpha(sites)`:
  - `[...sites].sort((a, b) => a.name.localeCompare(b.name, "pt-BR", { sensitivity: "base", numeric: true }) || (a.id - b.id))` (nunca mutar prop/state).
- Aplicar `sortSitesAlpha` nos seletores TX e RX em `LinksTab.tsx` e, por consistência de UX, no seletor de site em `CoverageTab.tsx`.
- Garantir ordem alfabética reativa após criar, editar, excluir ou sincronizar sites (incluindo MeshMonitor), preservando seleção/IDs.
- Teste unitário (`npm run test:units`) cobrindo acentos (`Água` < `Bairro`, `Érico` < `Faro`), números naturais (`Nó 2` < `Nó 10`), case-insensitive e homônimos desempatados por `id`.

### 2. UX-2 — Veredito objetivo de viabilidade em campo na análise do enlace + PDF do enlace (U1)
- Implementar função pura única no backend (em `rf.py` ou módulo dedicado `link_verdict.py`) exposta como `field_verdict` — **fonte única de verdade** para API, frontend e `pdf_export.py`.
- Limiares objetivos:
  - **`ruim`** (`"Ruim / Inviável para campo"`): `rx_margin_db < 0` **ou** (`rx_margin_db < 3` e `worst_fresnel_clearance_ratio is not None` e `worst_fresnel_clearance_ratio < 0.0`).
  - **`marginal`** (`"Margem apertada / Marginal para campo"`): não é `ruim`, e (`rx_margin_db < 10` **ou** `worst_fresnel_clearance_ratio is None` **ou** `worst_fresnel_clearance_ratio < 0.6`). Quando `worst_fresnel_clearance_ratio is None`, incluir fator explícito `"Folga da 1ª zona de Fresnel não avaliada (sem perfil de terreno)"` (nunca assumir `>= 0.6` nem lançar `TypeError`).
  - **`bom`** (`"Bom para campo"`): `rx_margin_db >= 10` **e** `worst_fresnel_clearance_ratio is not None` **e** `worst_fresnel_clearance_ratio >= 0.6`.
- Estrutura de `field_verdict`:
  - `status`: `"bom" | "marginal" | "ruim"`
  - `label`: rótulo curto em PT-BR
  - `summary`: 1 frase objetiva em PT-BR com os números reais (margem dB, sinal RX dBm vs sensibilidade dBm e folga mínima da 1ª zona de Fresnel %)
  - `factors`: lista estruturada de critérios avaliados (`fade_margin_db`, `rx_power_dbm`, `rx_threshold_dbm`, `fresnel_clearance_pct`, `los_clear`, etc.)
- Expor `field_verdict` em **todas** as rotas de enlace: `POST /api/links/calculate`, `GET /api/links`, `GET /api/links/{id}` (calculado dinamicamente para enlaces legados sem o campo no `result_json` do SQLite, sem migração destrutiva) e `POST`/`GET .../export.pdf`.
- UI (`LinksTab.tsx`): cartão/badge visual claro (verde/âmbar/vermelho) exibindo rótulo, resumo objetivo em PT-BR e fatores (margem de desvanecimento, RX vs sensibilidade, folga 1ª zona de Fresnel / LOS).
- PDF (`pdf_export.py`): bloco dedicado **"Veredito de Viabilidade em Campo"** no PDF do enlace (`POST /api/links/export.pdf` e `GET /api/links/{id}/export.pdf`) com exatamente o mesmo rótulo e justificativa em UTF-8 PT-BR (zero `?`).

### 3. WIN-1 — Paridade de testes no Windows (U3)
- `tests/test_marco8_offline.py:223`: envolver `assert stat.S_IMODE(tok_file.stat().st_mode) == 0o600` com `if os.name != "nt":`.
- `tests/test_marco7_offline.py` (e `test_marco6_offline.py`, se usar o mesmo helper `_extract_pdf_text`): garantir `encoding="utf-8"` explícito no `subprocess.run(..., text=True)` do `pdftotext` e verificar a causa real da falha na linha 259 no Windows (`cp1252` / quebra de colunas / `pdftotext` ausente) sem enfraquecer a validação de conteúdo nem a checagem de UTF-8 (`"?" not in txt`).

## O que NÃO fazer
- Não alterar fórmulas de propagação ITM / Two-Ray / Fresnel.
- Não adicionar novas dependências em `requirements.txt` ou `package.json`.
- Não alterar `GDeskTRT`, não fazer `git push` nem atualizar servidor de produção.
- Não deixar diretório `dist/` (build do Vite sempre em `backend/radioplan/static_app/`).
- Não chamar Awtrix (segue MUTE).

## Como provar (Gate U4)
1. `pytest -v -m "not network"` (`rc=0`): todos os 71 testes existentes + novos testes cobrindo:
   - As 9 bordas exatas de `field_verdict`: `(-0.1, 1.0)` → `ruim`; `(0.0, -0.01)` → `ruim`; `(2.99, -0.01)` → `ruim`; `(3.0, -0.01)` → `marginal`; `(9.99, 0.8)` → `marginal`; `(10.0, 0.59)` → `marginal`; `(10.0, 0.60)` → `bom`; `(15.0, None)` → `marginal`; `(-1.0, None)` → `ruim`.
   - Retrocompatibilidade de enlace legado sem `field_verdict` persistido no DB.
   - PDF do enlace (`POST /api/links/export.pdf` e `GET /api/links/{id}/export.pdf`) contendo `"Veredito de Viabilidade em Campo"` e rótulo/justificativa em UTF-8 PT-BR sem `?`.
2. `npm run test:units` (`rc=0`, incluindo `sortSitesAlpha`), `npm ci && npx tsc --noEmit && npm run build` (`rc=0`, `static_app/` atualizado, zero `dist/`, `requirements.txt` inalterado, `start.bat` 100% CRLF).
3. Smoke `uvicorn 127.0.0.1:8765` + Chrome headless CDP provando:
   - Ordem alfabética real dos `<option>` em TX/RX (`LinksTab`) e site (`CoverageTab`) com acentos + números.
   - Cartão de veredito na UI batendo com o texto do PDF baixado (`pdftotext`, `0 ?`).
   - Zero `console.error`, zero `pageerror`, zero HTTP 4xx/5xx, zero processos órfãos ao encerrar.
