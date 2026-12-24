"""Testes offline do Marco 8 — Integração MeshMonitor REST v1 + LXC/RADIOPLAN_DATA_DIR."""
from __future__ import annotations

import json
import logging
import os
import sqlite3
import stat
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import tifffile
from fastapi.testclient import TestClient

from radioplan.api import create_app
from radioplan.meshmonitor import (
    MeshMonitorClient,
    normalize_hw_model,
    normalize_role,
    validate_source_id,
    validate_token,
)


def _make_flat_dem_tile(cache_dir: Path, lat_deg: int = -28, lon_deg: int = -49, elev_m: float = 123.4) -> None:
    cache_dir.mkdir(parents=True, exist_ok=True)
    ns = "N" if lat_deg >= 0 else "S"
    ew = "E" if lon_deg >= 0 else "W"
    fname = f"Copernicus_DSM_COG_10_{ns}{abs(lat_deg):02d}_00_{ew}{abs(lon_deg):03d}_00_DEM.tif"
    arr = np.full((100, 100), float(elev_m), dtype=np.float32)
    tifffile.imwrite(str(cache_dir / fname), arr)


class MockMeshMonitorServer:
    """Servidor HTTP mock local simulando Yeraze/meshmonitor REST API v1."""

    def __init__(self, expected_token: str):
        self.expected_token = expected_token
        self.nodes: list[dict[str, Any]] = []
        self.envelope_mode: str = "data"  # "data" | "nodes" | "list" | "error_false"
        self.force_status: int | None = None
        self.delay_s: float = 0.0
        self.requests_seen: list[dict[str, Any]] = []
        self.redirect_target: str | None = None

        parent = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                pass

            def do_GET(self) -> None:  # noqa: N802
                parent.requests_seen.append({
                    "path": self.path,
                    "auth": self.headers.get("Authorization"),
                })
                if parent.delay_s > 0:
                    time.sleep(parent.delay_s)
                if parent.redirect_target:
                    self.send_response(302)
                    self.send_header("Location", parent.redirect_target)
                    self.end_headers()
                    return
                if parent.force_status is not None:
                    self.send_response(parent.force_status)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(json.dumps({"success": False, "message": "forced"}).encode("utf-8"))
                    return
                auth = self.headers.get("Authorization") or ""
                if auth != f"Bearer {parent.expected_token}":
                    self.send_response(401)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(json.dumps({"success": False, "error": "Unauthorized"}).encode("utf-8"))
                    return
                if self.path.startswith("/api/v1/sources") and "/nodes" not in self.path:
                    payload = {"success": True, "data": [{"id": "default", "name": "Default"}]}
                else:
                    if parent.envelope_mode == "data":
                        payload = {"success": True, "count": len(parent.nodes), "data": parent.nodes}
                    elif parent.envelope_mode == "nodes":
                        payload = {"success": True, "nodes": parent.nodes}
                    elif parent.envelope_mode == "list":
                        payload = parent.nodes
                    else:
                        payload = {"success": False, "message": "source desabilitada"}
                raw = json.dumps(payload).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self._httpd.server_address[1]
        self.base_url = f"http://127.0.0.1:{self.port}"
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()

    def close(self) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()
        self._thread.join(timeout=2.0)


def test_normalizacao_roles_hw_e_validacoes_r2() -> None:
    assert normalize_role(2) == "ROUTER"
    assert normalize_role("2") == "ROUTER"
    assert normalize_role("router_late") == "ROUTER_LATE"
    assert normalize_role("Client Base") == "CLIENT_BASE"
    assert normalize_role(99) == "ROLE_99"
    assert normalize_role(None) == "UNKNOWN"

    assert normalize_hw_model(43) == "HELTEC_V3"
    assert normalize_hw_model("43") == "HELTEC_V3"
    assert normalize_hw_model("tbeam") == "TBEAM"
    assert normalize_hw_model(255) == "PRIVATE_HW"
    assert normalize_hw_model(999) == "HW_999"
    assert normalize_hw_model(None) == "—"

    assert validate_source_id("default") == "default"
    assert validate_source_id("src_01.prod-br") == "src_01.prod-br"
    for bad in ("../etc", "a/b", "a b", "", "src?x=1"):
        with pytest.raises(ValueError):
            validate_source_id(bad)

    assert validate_token("  mm_v1_abcdef1234  ") == "mm_v1_abcdef1234"
    for bad_tok in ("mm_v1_abc\nX-Inject: 1", "mm_v1_abc\rdef", "mm_v1_a b", "wrong_prefix_1234", "mm_v1_"):
        with pytest.raises(ValueError):
            validate_token(bad_tok)


def test_marco8_fluxo_completo_filtros_protecao_d4_r1_r2_r5_e_zero_vazamento(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("RADIOPLAN_MESHMONITOR_TOKEN", raising=False)
    sentinel = "mm_v1_SENTINELA_SECRETA_99887766"
    mock = MockMeshMonitorServer(expected_token=sentinel)
    dem_dir = tmp_path / "dem_cache"
    _make_flat_dem_tile(dem_dir, -28, -49, elev_m=150.0)
    db_file = tmp_path / "radioplan.db"

    now_s = int(time.time())
    mock.nodes = [
        # 1) Nó válido com role int + hwModel int + override habilitado
        {
            "nodeNum": 1001, "nodeId": "!000003e9", "longName": "Morro da Cruz", "shortName": "MDC",
            "role": 2, "hwModel": 43,
            "latitude": -27.5000, "longitude": -48.5000, "altitude": 290,
            "positionOverrideEnabled": True, "latitudeOverride": -27.5850, "longitudeOverride": -48.5320,
            "lastHeard": now_s - 60, "positionPrecisionBits": 32, "mobile": 0,
        },
        # 2) Nó válido com role string + hwModel string + positionPrecisionBits=0 (D-3 não filtra)
        {
            "nodeNum": 1002, "nodeId": "!000003ea", "longName": "Torre Manual", "shortName": "TM",
            "role": "CLIENT_BASE", "hwModel": "RAK4631",
            "latitude": -27.5900, "longitude": -48.5400, "altitude": 80,
            "lastHeard": now_s - 120, "positionPrecisionBits": 0, "mobile": 0,
        },
        # 3) Ignorado: sem GPS
        {"nodeId": "!000003eb", "longName": "Sem GPS", "role": 0, "latitude": None, "longitude": None, "lastHeard": now_s},
        # 4) Ignorado: (0,0)
        {"nodeId": "!000003ec", "longName": "Null Island", "role": 0, "latitude": 0.0, "longitude": 0.0, "lastHeard": now_s},
        # 5) Ignorado: fora de faixa
        {"nodeId": "!000003ed", "longName": "Fora Faixa", "role": 0, "latitude": 95.0, "longitude": -48.5, "lastHeard": now_s},
        # 6) Ignorado: inativo > 7 dias
        {"nodeId": "!000003ee", "longName": "Antigo", "role": 0, "latitude": -27.58, "longitude": -48.53, "lastHeard": now_s - 20 * 86400},
        # 7) Ignorado: isIgnored
        {"nodeId": "!000003ef", "longName": "Ignorado MM", "role": 0, "latitude": -27.58, "longitude": -48.53, "isIgnored": True, "lastHeard": now_s},
        # 8) Ignorado: hideFromMap
        {"nodeId": "!000003f0", "longName": "Oculto MM", "role": 0, "latitude": -27.58, "longitude": -48.53, "hideFromMap": 1, "lastHeard": now_s},
        # 9) Ignorado: MeshCore (D-6)
        {"nodeId": "mc:abcdef", "longName": "MeshCore X", "protocol": "meshcore", "latitude": -27.58, "longitude": -48.53, "lastHeard": now_s},
        # 10) Ignorado por precisão baixa quando min_precision_bits=14
        {"nodeId": "!000003f1", "longName": "Baixa Prec", "role": 0, "latitude": -27.58, "longitude": -48.53, "positionPrecisionBits": 10, "lastHeard": now_s},
        # 11) Móvel (D-2: skip_mobile=False por padrão -> entra; depois ligamos skip_mobile)
        {"nodeId": "!000003f2", "longName": "Carro 1", "role": 5, "latitude": -27.595, "longitude": -48.545, "mobile": 1, "lastHeard": now_s},
    ]

    try:
        app = create_app(db_path=db_file, cache_dir=dem_dir, offline=True)
        with caplog.at_level(logging.DEBUG), TestClient(app) as client:
            # Site manual homônimo "Torre Manual" para testar D-5
            s_manual = client.post("/api/sites", json={
                "name": "Torre Manual", "lat": -27.600, "lon": -48.550, "elevation_m": 10.0,
            }).json()
            assert s_manual["id"]

            # R2: source_id traversal e token com newline -> 422
            assert client.put("/api/integrations/meshmonitor/config", json={"source_id": "../etc"}).status_code == 422
            assert client.put("/api/integrations/meshmonitor/token", json={"token": sentinel + "\nX: 1"}).status_code == 422
            assert client.put("/api/integrations/meshmonitor/token", json={"token": "invalido"}).status_code == 422

            # Salvar config e token
            r_cfg = client.put("/api/integrations/meshmonitor/config", json={
                "base_url": mock.base_url,
                "source_id": "default",
                "since_days": 7,
                "min_precision_bits": 14,
                "skip_mobile": True,
                "group_mode": "by_role",
            })
            assert r_cfg.status_code == 200
            assert r_cfg.json()["has_token"] is False

            r_tok = client.put("/api/integrations/meshmonitor/token", json={"token": sentinel})
            assert r_tok.status_code == 200
            tok_json = r_tok.json()
            assert tok_json["has_token"] is True
            assert tok_json["token_source"] == "file"
            assert tok_json["token_mask"] == "••••7766"
            assert sentinel not in json.dumps(tok_json)

            # Verificar permissão 0600 do arquivo de token
            tok_file = tmp_path / "secrets" / "meshmonitor.token"
            assert tok_file.is_file()
            if os.name != "nt":
                assert stat.S_IMODE(tok_file.stat().st_mode) == 0o600

            # Testar conexão
            r_test = client.post("/api/integrations/meshmonitor/test")
            assert r_test.status_code == 200
            assert r_test.json()["ok"] is True
            assert r_test.json()["node_count"] == len(mock.nodes)

            # Preview (dry-run) não cria nenhum site
            r_prev = client.post("/api/integrations/meshmonitor/preview")
            assert r_prev.status_code == 200
            prev = r_prev.json()
            assert prev["counts"]["new"] == 2
            assert prev["counts"]["ignored"] == 9
            assert len(client.get("/api/sites").json()) == 1  # só o site manual!

            # Verificar D-5: colisão determinística + possível correspondência
            tm_item = next(it for it in prev["items"] if it["node_id"] == "!000003ea")
            assert tm_item["name"] == "Torre Manual (!000003ea)"
            assert tm_item["possible_match"] == "Torre Manual"

            # Verificar override aplicado no nó 1
            mdc_item = next(it for it in prev["items"] if it["node_id"] == "!000003e9")
            assert mdc_item["lat"] == pytest.approx(-27.5850, abs=1e-5)
            assert mdc_item["lon"] == pytest.approx(-48.5320, abs=1e-5)
            assert mdc_item["elevation_m"] == pytest.approx(150.0, abs=0.1)
            assert mdc_item["group_name"] == "MeshMonitor/ROUTER"

            # Verificar motivos de filtro PT-BR
            reasons = {it["node_id"]: it["reason"] for it in prev["items"] if it["action"] == "ignored"}
            assert "GPS" in reasons["!000003eb"]
            assert "(0,0)" in reasons["!000003ec"]
            assert "faixa" in reasons["!000003ed"]
            assert "7 dias" in reasons["!000003ee"]
            assert "ignorado" in reasons["!000003ef"]
            assert "oculto" in reasons["!000003f0"]
            assert "MeshCore" in reasons["mc:abcdef"]
            assert "10 bits" in reasons["!000003f1"]
            assert "móvel" in reasons["!000003f2"]

            # Aplicar sync
            r_sync = client.post("/api/integrations/meshmonitor/sync")
            assert r_sync.status_code == 200
            assert r_sync.json()["applied"]["created"] == 2
            all_sites = client.get("/api/sites").json()
            assert len(all_sites) == 3

            # R5: segundo sync apenas com lastHeard mais recente -> updated == 0!
            mock.nodes[0]["lastHeard"] = now_s + 300
            r_sync2 = client.post("/api/integrations/meshmonitor/sync")
            assert r_sync2.status_code == 200
            assert r_sync2.json()["counts"]["updated"] == 0
            assert r_sync2.json()["counts"]["unchanged"] == 2
            assert r_sync2.json()["applied"]["updated"] == 0

            # D-4 + Proteção manual: editar nome, elevação (D-4) e posição via PUT /api/sites/{id}
            mdc_site = next(s for s in all_sites if s["name"] == "Morro da Cruz")
            r_upd = client.put(f"/api/sites/{mdc_site['id']}", json={
                "name": "Morro da Cruz (Editado)",
                "elevation_m": 412.5,
                "lat": -27.5860,
                "lon": -48.5330,
            })
            assert r_upd.status_code == 200

            # Alteração direta no SQLite em Torre Manual (!000003ea) para testar detecção dupla
            tm_site = next(s for s in all_sites if s["name"] == "Torre Manual (!000003ea)")
            conn = sqlite3.connect(str(db_file))
            conn.execute("UPDATE sites SET group_name = 'MeuGrupo' WHERE id = ?", (tm_site["id"],))
            conn.commit()
            conn.close()

            # MeshMonitor muda posição e nome de ambos
            mock.nodes[0]["longName"] = "Morro Remoto Novo"
            mock.nodes[0]["latitudeOverride"] = -27.5800
            mock.nodes[0]["longitudeOverride"] = -48.5250
            mock.nodes[1]["role"] = 2  # mudaria grupo para MeshMonitor/ROUTER

            r_sync3 = client.post("/api/integrations/meshmonitor/sync")
            assert r_sync3.status_code == 200
            mdc_after = client.get(f"/api/sites/{mdc_site['id']}").json()
            assert mdc_after["name"] == "Morro da Cruz (Editado)"
            assert mdc_after["elevation_m"] == pytest.approx(412.5, abs=1e-3)
            assert mdc_after["lat"] == pytest.approx(-27.5860, abs=1e-5)
            tm_after = client.get(f"/api/sites/{tm_site['id']}").json()
            assert tm_after["group_name"] == "MeuGrupo"

            # R1: reset-manual com source_id explícito
            r_rst = client.post(
                "/api/integrations/meshmonitor/links/!000003e9/reset-manual",
                json={"source_id": "default", "fields": ["name"]},
            )
            assert r_rst.status_code == 200
            assert r_rst.json()["manual_name"] is False
            assert r_rst.json()["manual_elevation"] is True

            # delete_site -> ignored=1, site_id=NULL, não recria; unignore -> volta como novo (R1)
            assert client.delete(f"/api/sites/{tm_site['id']}").status_code == 200
            ig = client.get("/api/integrations/meshmonitor/ignored").json()
            assert any(x["node_id"] == "!000003ea" and x["source_id"] == "default" for x in ig)
            r_prev_ig = client.post("/api/integrations/meshmonitor/preview").json()
            tm_ig = next(it for it in r_prev_ig["items"] if it["node_id"] == "!000003ea")
            assert tm_ig["action"] == "ignored"
            assert client.post("/api/integrations/meshmonitor/links/!000003ea/unignore?source_id=default").status_code == 200
            r_prev_un = client.post("/api/integrations/meshmonitor/preview").json()
            tm_un = next(it for it in r_prev_un["items"] if it["node_id"] == "!000003ea")
            assert tm_un["action"] == "new"

            # Envelopes alternativos: nodes e lista direta
            for mode in ("nodes", "list"):
                mock.envelope_mode = mode
                assert client.post("/api/integrations/meshmonitor/preview").status_code == 200
            mock.envelope_mode = "data"

            # Vazamento ZERO do token: API, logs, radioplan.db bytes e CSV
            cfg_res = client.get("/api/integrations/meshmonitor/config").text
            st_res = client.get("/api/integrations/meshmonitor/status").text
            csv_res = client.get("/api/sites/export-csv?format=extended").text
            db_bytes = db_file.read_bytes()
            assert sentinel not in cfg_res
            assert sentinel not in st_res
            assert sentinel not in csv_res
            assert sentinel.encode("utf-8") not in db_bytes
            assert sentinel not in caplog.text

            # Precedência env > arquivo (D-9)
            monkeypatch.setenv("RADIOPLAN_MESHMONITOR_TOKEN", "mm_v1_ENV_OVERRIDE_1234")
            cfg_env = client.get("/api/integrations/meshmonitor/config").json()
            assert cfg_env["token_source"] == "env"
            assert cfg_env["token_mask"] == "••••1234"
            monkeypatch.delenv("RADIOPLAN_MESHMONITOR_TOKEN")

            # Erros 401 / 403 / 404 / 302 (follow_redirects=False) / timeout sem mutar dados
            sites_before = client.get("/api/sites").json()
            for code in (401, 403, 404):
                mock.force_status = code
                r_err = client.post("/api/integrations/meshmonitor/sync")
                assert r_err.status_code == 502
                assert sentinel not in r_err.text
            mock.force_status = None

            mock.redirect_target = "http://example.invalid/steal"
            assert client.post("/api/integrations/meshmonitor/sync").status_code == 502
            mock.redirect_target = None

            client.put("/api/integrations/meshmonitor/config", json={"timeout_s": 1.0})
            mock.delay_s = 1.5
            r_to = client.post("/api/integrations/meshmonitor/sync")
            assert r_to.status_code == 504
            mock.delay_s = 0.0
            assert client.get("/api/sites").json() == sites_before

            # Lock 409 concorrente
            mm_mgr = app.state.meshmonitor
            assert mm_mgr._lock.acquire(blocking=False)
            try:
                assert client.post("/api/integrations/meshmonitor/sync").status_code == 409
            finally:
                mm_mgr._lock.release()
    finally:
        mock.close()


def test_r4_sync_periodico_e_shutdown_rapido_e_r6_data_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    token = "mm_v1_PERIODIC_TOKEN_4321"
    mock = MockMeshMonitorServer(expected_token=token)
    data_dir = tmp_path / "custom_data"
    _make_flat_dem_tile(data_dir / "dem_cache", -28, -49, elev_m=88.0)
    mock.nodes = [
        {
            "nodeId": "!aabbccdd", "longName": "Nó Periódico", "role": 2, "hwModel": 43,
            "latitude": -27.585, "longitude": -48.532, "lastHeard": int(time.time()),
        }
    ]

    monkeypatch.setenv("RADIOPLAN_DATA_DIR", str(data_dir))
    monkeypatch.setenv("RADIOPLAN_MESHMONITOR_TOKEN", token)
    try:
        # R6: create_app() sem argumentos usa RADIOPLAN_DATA_DIR ponta a ponta
        app = create_app(offline=True, meshmonitor_poll_tick_s=0.05)
        with TestClient(app) as client:
            assert (data_dir / "radioplan.db").is_file()
            assert client.put("/api/integrations/meshmonitor/config", json={
                "base_url": mock.base_url,
                "source_id": "default",
                "sync_interval_min": 1,
            }).status_code == 200

            # Aguarda o loop periódico rodar (intervalo inicial dispara imediatamente quando > 0)
            deadline = time.time() + 5.0
            while time.time() < deadline:
                sites = client.get("/api/sites").json()
                if any(s["name"] == "Nó Periódico" for s in sites):
                    break
                time.sleep(0.05)
            assert any(s["name"] == "Nó Periódico" for s in client.get("/api/sites").json())
            t0 = time.perf_counter()
        # R4: shutdown do TestClient (lifespan finally -> mm_manager.stop()) < 0,2 s
        shutdown_s = time.perf_counter() - t0
        assert shutdown_s < 0.2, f"Shutdown lento: {shutdown_s:.3f}s"
    finally:
        mock.close()
