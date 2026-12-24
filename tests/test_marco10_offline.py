"""Testes offline do Marco 10 (NB1, can_write, max_user_resolution, pending_users_count e B3 publish_public_sites)."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import tifffile
from fastapi.testclient import TestClient

from radioplan.api import create_app
from radioplan.meshmonitor import plan_sync


def _make_dem(dem_dir: Path) -> None:
    dem_dir.mkdir(parents=True, exist_ok=True)
    tifffile.imwrite(
        str(dem_dir / "Copernicus_DSM_COG_10_S24_00_W047_00_DEM.tif"),
        np.full((100, 100), 750.0, dtype=np.float32),
    )


def _wait_job(client: TestClient, job_id: str, timeout: float = 20.0) -> dict[str, Any]:
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        r = client.get(f"/api/coverages/jobs/{job_id}")
        assert r.status_code == 200, r.text
        d = r.json()
        if d["status"] in ("completed", "error", "cancelled"):
            return d
        time.sleep(0.05)
    raise AssertionError(f"job {job_id} timeout")


def test_m10_0_nb1_register_blocked_until_bootstrap(tmp_path: Path):
    app = create_app(db_path=tmp_path / "nb1.db", auth_mode="multiuser", offline=True)
    with TestClient(app) as c:
        me = c.get("/api/auth/me").json()
        assert me["needs_bootstrap"] is True
        # NB1: register retorna 409 antes do bootstrap
        r_reg = c.post("/api/auth/register", json={"username": "intruso", "password": "Password123!"})
        assert r_reg.status_code == 409
        # Bootstrap continua funcionando normalmente
        r_boot = c.post("/api/auth/bootstrap", json={"username": "admin", "password": "AdminPassword123!"})
        assert r_boot.status_code == 201
        # Depois do bootstrap, register volta a aceitar (201 pending)
        r_reg2 = c.post("/api/auth/register", json={"username": "maria", "password": "MariaPassword123!"})
        assert r_reg2.status_code == 201


def test_m10_1_auth_me_fields_and_can_write_across_all_resources(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    # 1. Modo local: max_user_resolution is None, pending_users_count == 0
    app_local = create_app(db_path=tmp_path / "local.db", auth_mode="local", offline=True)
    with TestClient(app_local) as cl:
        me_l = cl.get("/api/auth/me").json()
        assert me_l["auth_mode"] == "local"
        assert me_l["max_user_resolution"] is None
        assert me_l["pending_users_count"] == 0

    # 2. Modo multiuser com RADIOPLAN_USER_MAX_RESOLUTION=media
    monkeypatch.setenv("RADIOPLAN_USER_MAX_RESOLUTION", "media")
    dem_dir = tmp_path / "dem"
    _make_dem(dem_dir)
    app = create_app(
        db_path=tmp_path / "m10.db",
        cache_dir=dem_dir,
        clutter_cache_dir=tmp_path / "clutter",
        population_cache_dir=tmp_path / "pop",
        auth_mode="multiuser",
        offline=True,
    )
    with TestClient(app) as anon, TestClient(app) as admin, TestClient(app) as user_a:
        _r_b1 = admin.post("/api/auth/bootstrap", json={"username": "admin", "password": "AdminPassword123!"})
        assert _r_b1.status_code == 201
        admin.headers["X-CSRF-Token"] = _r_b1.json()["user"]["csrf_token"]

        # Anônimo: max_user_resolution == 'media', pending_users_count == 0
        me_anon = anon.get("/api/auth/me").json()
        assert me_anon["max_user_resolution"] == "media"
        assert me_anon["pending_users_count"] == 0

        # Admin sem pendentes
        me_adm0 = admin.get("/api/auth/me").json()
        assert me_adm0["max_user_resolution"] is None
        assert me_adm0["pending_users_count"] == 0

        # Dois cadastros pendentes -> admin vê 2
        r_a = user_a.post("/api/auth/register", json={"username": "alice", "password": "AlicePassword123!"})
        r_p = anon.post("/api/auth/register", json={"username": "pedro", "password": "PedroPassword123!"})
        assert r_a.status_code == 201 and r_p.status_code == 201
        assert admin.get("/api/auth/me").json()["pending_users_count"] == 2

        # Aprova Alice -> admin vê 1; Alice vê pending_users_count == 0 e max_user_resolution == 'media'
        alice_id = r_a.json()["user"]["id"]
        assert admin.post(f"/api/admin/users/{alice_id}/approve").status_code == 200
        assert admin.get("/api/auth/me").json()["pending_users_count"] == 1
        _r_ua = user_a.post("/api/auth/login", json={"username": "alice", "password": "AlicePassword123!"})
        assert _r_ua.status_code == 200
        user_a.headers["X-CSRF-Token"] = _r_ua.json()["user"]["csrf_token"]
        me_a = user_a.get("/api/auth/me").json()
        assert me_a["max_user_resolution"] == "media"
        assert me_a["pending_users_count"] == 0

        # Cria 1 recurso público (admin) e 1 privado (alice) em cada um dos 6 tipos
        s_pub = admin.post("/api/sites", json={"name": "SPub", "lat": -23.55, "lon": -46.63, "is_public": True}).json()
        s_pub2 = admin.post("/api/sites", json={"name": "SPub2", "lat": -23.54, "lon": -46.62, "is_public": True}).json()
        s_a = user_a.post("/api/sites", json={"name": "SAlice", "lat": -23.56, "lon": -46.64}).json()
        assert s_pub["can_write"] is True and s_a["can_write"] is True

        p_pub = admin.post("/api/presets", json={"name": "PPub", "freq_mhz": 915.0, "tx_power_w": 0.1, "rx_sensitivity_dbm": -120.0, "is_public": True}).json()
        p_a = user_a.post("/api/presets", json={"name": "PAlice", "freq_mhz": 915.0, "tx_power_w": 0.1, "rx_sensitivity_dbm": -120.0}).json()
        assert p_pub["can_write"] is True and p_a["can_write"] is True

        ant_bytes = ("0.0\n" * 541).encode("utf-8")
        a_pub = admin.post("/api/antennas/upload", files={"file": ("p.ant", ant_bytes, "text/plain")}, data={"name": "APub", "is_public": "true"}).json()
        a_a = user_a.post("/api/antennas/upload", files={"file": ("a.ant", ant_bytes, "text/plain")}, data={"name": "AAlice"}).json()
        assert a_pub["can_write"] is True and a_a["can_write"] is True

        l_pub = admin.post("/api/links", json={"name": "LPub", "tx_site_id": s_pub["id"], "rx_site_id": s_pub2["id"], "freq_mhz": 915.0, "is_public": True}).json()
        l_a = user_a.post("/api/links", json={"name": "LAlice", "tx_site_id": s_pub["id"], "rx_site_id": s_a["id"], "freq_mhz": 915.0}).json()
        assert l_pub["can_write"] is True and l_a["can_write"] is True

        jp1 = admin.post("/api/coverages/jobs", json={"name": "CPub1", "site_id": s_pub["id"], "max_range_km": 2.0, "resolution": "rapida", "is_public": True}).json()["job_id"]
        c_pub1 = _wait_job(admin, jp1)["coverage_id"]
        jp2 = admin.post("/api/coverages/jobs", json={"name": "CPub2", "site_id": s_pub["id"], "max_range_km": 2.0, "resolution": "rapida", "is_public": True}).json()["job_id"]
        c_pub2 = _wait_job(admin, jp2)["coverage_id"]
        ja = user_a.post("/api/coverages/jobs", json={"name": "CAlice", "site_id": s_a["id"], "max_range_km": 2.0, "resolution": "rapida"}).json()["job_id"]
        c_a = _wait_job(user_a, ja)["coverage_id"]

        comb_pub = admin.post("/api/coverages/combine", json={"name": "CombPub", "coverage_ids": [c_pub1, c_pub2], "mode": "best_signal", "is_public": True}).json()
        comb_a = user_a.post("/api/coverages/combine", json={"name": "CombAlice", "coverage_ids": [c_pub1, c_a], "mode": "best_signal"}).json()
        assert comb_pub["can_write"] is True and comb_a["can_write"] is True

        # Verifica can_write para ANÔNIMO (False em todos os públicos)
        for url in ("/api/sites", "/api/presets", "/api/antennas", "/api/links", "/api/coverages", "/api/coverages/combined"):
            items = anon.get(url).json()
            assert len(items) >= 1, url
            assert all(it["can_write"] is False for it in items), f"anon can_write falhou em {url}"

        # Verifica can_write para ALICE (False nos públicos do admin, True nos dela)
        checks = [
            ("/api/sites", s_pub["id"], s_a["id"]),
            ("/api/presets", p_pub["id"], p_a["id"]),
            ("/api/antennas", a_pub["id"], a_a["id"]),
            ("/api/links", l_pub["id"], l_a["id"]),
            ("/api/coverages", c_pub1, c_a),
            ("/api/coverages/combined", comb_pub["id"], comb_a["id"]),
        ]
        for url, pub_id, own_id in checks:
            by_id = {it["id"]: it["can_write"] for it in user_a.get(url).json()}
            assert by_id[pub_id] is False, f"{url} pub_id deveria ser can_write=False"
            assert by_id[own_id] is True, f"{url} own_id deveria ser can_write=True"


def test_m10_1_b3_meshmonitor_publish_public_sites_preserves_manual_private(tmp_path: Path):
    dem_dir = tmp_path / "dem"
    _make_dem(dem_dir)
    app = create_app(db_path=tmp_path / "mm_b3.db", cache_dir=dem_dir, auth_mode="multiuser", offline=True)
    with TestClient(app) as admin:
        _r_b2 = admin.post("/api/auth/bootstrap", json={"username": "admin", "password": "AdminPassword123!"})
        assert _r_b2.status_code == 201
        admin.headers["X-CSRF-Token"] = _r_b2.json()["user"]["csrf_token"]
        admin_id = admin.get("/api/auth/me").json()["user"]["id"]

        # Habilita publish_public_sites=True via API
        r_cfg = admin.put("/api/integrations/meshmonitor/config", json={"publish_public_sites": True})
        assert r_cfg.status_code == 200
        assert r_cfg.json()["publish_public_sites"] is True

        # Simula 1º sync com nó !aaaa1111 via plan_sync + apply_meshmonitor_plan
        from radioplan.db import Database
        from radioplan.dem import DemClient

        db = Database(tmp_path / "mm_b3.db")
        dem = DemClient(cache_dir=dem_dir, offline=True)
        cfg = db.get_meshmonitor_config()
        assert cfg["publish_public_sites"] is True

        raw_nodes_1 = [
            {
                "nodeNum": 1, "nodeId": "!aaaa1111", "longName": "No Alpha", "shortName": "ALP",
                "role": "ROUTER", "hwModel": "TBEAM",
                "latitude": -23.55, "longitude": -46.63, "altitude": 760,
                "lastHeard": int(time.time()), "positionPrecisionBits": 32, "mobile": 0,
            }
        ]
        plan1 = plan_sync(db, dem, cfg, raw_nodes_1, fetch_dem=True)
        db.apply_meshmonitor_plan(
            plan1["source_id"],
            plan1["operations"],
            owner_id=admin_id,
            publish_public_sites=cfg["publish_public_sites"],
        )
        sites1 = admin.get("/api/sites").json()
        assert len(sites1) == 1
        assert sites1[0]["is_public"] is True
        alpha_id = sites1[0]["id"]

        # Admin marca No Alpha como PRIVADO manualmente
        r_priv = admin.put(f"/api/sites/{alpha_id}", json={"is_public": False})
        assert r_priv.status_code == 200
        assert r_priv.json()["is_public"] is False

        # 2º sync atualiza posição/nome do No Alpha e cria No Beta (com publish_public_sites=True)
        raw_nodes_2 = [
            {
                "nodeNum": 1, "nodeId": "!aaaa1111", "longName": "No Alpha Atualizado", "shortName": "ALP",
                "role": "ROUTER", "hwModel": "TBEAM",
                "latitude": -23.551, "longitude": -46.631, "altitude": 765,
                "lastHeard": int(time.time()), "positionPrecisionBits": 32, "mobile": 0,
            },
            {
                "nodeNum": 2, "nodeId": "!bbbb2222", "longName": "No Beta", "shortName": "BET",
                "role": "ROUTER", "hwModel": "TBEAM",
                "latitude": -23.56, "longitude": -46.64, "altitude": 770,
                "lastHeard": int(time.time()), "positionPrecisionBits": 32, "mobile": 0,
            },
        ]
        plan2 = plan_sync(db, dem, cfg, raw_nodes_2, fetch_dem=True)
        db.apply_meshmonitor_plan(
            plan2["source_id"],
            plan2["operations"],
            owner_id=admin_id,
            publish_public_sites=cfg["publish_public_sites"],
        )
        sites2 = {s["id"]: s for s in admin.get("/api/sites").json()}
        # B3: UPDATE preservou is_public=False no No Alpha; INSERT criou No Beta com is_public=True!
        assert sites2[alpha_id]["is_public"] is False
        beta = [s for s in sites2.values() if s["id"] != alpha_id][0]
        assert beta["is_public"] is True
