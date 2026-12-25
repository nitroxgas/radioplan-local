"""Testes offline do Marco 9 (Fase 3 — Multi-usuário, Auth, Guard Central A1–A6 e PDF A7)."""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np
import tifffile
import pytest
from fastapi.testclient import TestClient

from radioplan.api import create_app
from radioplan.db import Database
from radioplan.pdf_export import build_combined_coverage_pdf
from radioplan.population import save_population_json


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _wait_job(client: TestClient, job_id: str, timeout: float = 20.0) -> dict[str, Any]:
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        r = client.get(f"/api/coverages/jobs/{job_id}")
        assert r.status_code == 200, r.text
        data = r.json()
        if data["status"] in ("completed", "done", "error", "cancelled"):
            return data
        time.sleep(0.05)
    raise AssertionError(f"job {job_id} não terminou em {timeout}s")


def _sample_ant_bytes() -> bytes:
    lines = ["0.0"] * 360 + ["0.0"] * 181
    return ("\n".join(lines) + "\n").encode("utf-8")


def _make_site_payload(name: str, lat: float = -23.55, lon: float = -46.63, is_public: bool = False) -> dict[str, Any]:
    return {
        "name": name,
        "lat": lat,
        "lon": lon,
        "height_m": 25.0,
        "notes": "teste m9",
        "is_public": is_public,
    }


def _make_coverage_job_payload(site_id: int, resolution: str = "rapida", is_public: bool = False, **extra: Any) -> dict[str, Any]:
    payload = {
        "site_id": site_id,
        "name": f"Cov {site_id}",
        "max_range_km": 2.0,
        "resolution": resolution,
        "freq_mhz": 915.0,
        "tx_power_w": 0.1,
        "tx_antenna_gain_dbi": 6.0,
        "rx_antenna_gain_dbi": 3.0,
        "tx_line_loss_db": 1.0,
        "rx_line_loss_db": 1.0,
        "weak_threshold_dbm": -120.0,
        "strong_threshold_dbm": -95.0,
        "is_public": is_public,
    }
    payload.update(extra)
    return payload


def _new_client(app, stack: list[TestClient]) -> TestClient:
    c = TestClient(app)
    c.__enter__()
    stack.append(c)
    return c


def _setup_multiuser(tmp_path: Path, **app_kwargs: Any):
    dem_dir = tmp_path / "dem"
    dem_dir.mkdir(parents=True, exist_ok=True)
    tifffile.imwrite(
        str(dem_dir / "Copernicus_DSM_COG_10_S24_00_W047_00_DEM.tif"),
        np.full((100, 100), 750.0, dtype=np.float32),
    )
    db_path = tmp_path / "radioplan.db"
    app = create_app(
        db_path=db_path,
        cache_dir=tmp_path / "dem",
        clutter_cache_dir=tmp_path / "clutter",
        population_cache_dir=tmp_path / "pop",
        offline=True,
        auth_mode="multiuser",
        **app_kwargs,
    )
    stack: list[TestClient] = []
    anon = _new_client(app, stack)
    admin = _new_client(app, stack)
    user_a = _new_client(app, stack)
    user_b = _new_client(app, stack)

    # Bootstrap admin
    r = admin.post(
        "/api/auth/bootstrap",
        json={"username": "admin", "password": "AdminPassword123!", "display_name": "Admin"},
    )
    assert r.status_code == 201, r.text
    admin.headers["X-CSRF-Token"] = r.json()["user"]["csrf_token"]

    # Register and approve user_a and user_b
    for uname, client in (("alice", user_a), ("bob", user_b)):
        rr = client.post(
            "/api/auth/register",
            json={"username": uname, "password": f"{uname}Password123!", "display_name": uname.title()},
        )
        assert rr.status_code == 201, rr.text
        uid = rr.json()["user"]["id"]
        ra = admin.post(f"/api/admin/users/{uid}/approve")
        assert ra.status_code == 200, ra.text
        rl = client.post("/api/auth/login", json={"username": uname, "password": f"{uname}Password123!"})
        assert rl.status_code == 200, rl.text
        client.headers["X-CSRF-Token"] = rl.json()["user"]["csrf_token"]

    return app, db_path, anon, admin, user_a, user_b, stack


# ---------------------------------------------------------------------------
# M9-1 + A6: Migração segura e backup via sqlite3.Connection.backup()
# ---------------------------------------------------------------------------

def test_m9_1_migration_and_wal_safe_backup(tmp_path: Path):
    db_path = tmp_path / "legacy.db"
    # Simula banco legado Fase 2 em WAL com dado recente (sem tabela users)
    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute(
        """
        CREATE TABLE sites (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            lat REAL NOT NULL,
            lon REAL NOT NULL,
            height_m REAL NOT NULL DEFAULT 15.0,
            notes TEXT NOT NULL DEFAULT '',
            group_name TEXT NOT NULL DEFAULT '',
            is_home INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        );
        """
    )
    conn.execute(
        "INSERT INTO sites (name, lat, lon, height_m, notes, is_home, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        ("Torre Legada WAL", -23.5, -46.6, 30.0, "wal test", 1, "2026-01-01T00:00:00Z"),
    )
    conn.commit()
    # Mantém conexão aberta sem checkpoint forçado enquanto init_db roda o backup WAL-safe
    try:
        db = Database(db_path)
        db.init_db(auth_mode="local")
    finally:
        conn.close()

    bak_path = Path(f"{db_path}.pre-f3.bak")
    tmp_bak = Path(f"{db_path}.pre-f3.bak.tmp")
    assert bak_path.exists(), "backup pré-F3 não foi criado"
    assert not tmp_bak.exists(), "arquivo .tmp de backup não deveria sobrar"

    # Backup deve ser íntegro, sem tabela users, e conter o site que estava no WAL
    bconn = sqlite3.connect(str(bak_path))
    try:
        assert bconn.execute("PRAGMA integrity_check;").fetchone()[0] == "ok"
        tables = {r[0] for r in bconn.execute("SELECT name FROM sqlite_master WHERE type='table';").fetchall()}
        assert "users" not in tables
        names = [r[0] for r in bconn.execute("SELECT name FROM sites;").fetchall()]
        assert "Torre Legada WAL" in names
    finally:
        bconn.close()

    # Banco migrado tem novas tabelas, usuário local, owner_id=1 e home_site_id migrado
    local_u = db.get_user_by_id(1)
    assert local_u is not None
    assert local_u["username"] == "local"
    assert local_u["role"] == "admin"
    assert local_u["status"] == "active"
    sites = db.list_sites()
    assert len(sites) == 1
    assert sites[0]["owner_id"] == 1
    assert local_u["home_site_id"] == sites[0]["id"]

    # Re-executar init_db não sobrescreve o backup existente
    mtime_before = bak_path.stat().st_mtime_ns
    db.init_db(auth_mode="local")
    assert bak_path.stat().st_mtime_ns == mtime_before


# ---------------------------------------------------------------------------
# M9-2 + A4: Auth API, Bootstrap (HTTP, env, CLI), Anti-enumeração, Reset 1x, Admin
# ---------------------------------------------------------------------------

def test_m9_2_auth_lifecycle_anti_enumeration_admin_and_reset(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    app, db_path, anon, admin, user_a, _user_b, _stack = _setup_multiuser(tmp_path)

    # 1. Bootstrap só funciona 1x -> 409 na segunda tentativa
    r2 = anon.post("/api/auth/bootstrap", json={"username": "admin2", "password": "Password123!"})
    assert r2.status_code == 409

    # 2. Validação de username / senha + register pending
    assert anon.post("/api/auth/register", json={"username": "ab", "password": "Password123!"}).status_code == 422
    assert anon.post("/api/auth/register", json={"username": "bad user!", "password": "Password123!"}).status_code == 422
    assert anon.post("/api/auth/register", json={"username": "validuser", "password": "short"}).status_code == 422

    r_reg = anon.post("/api/auth/register", json={"username": "  CaRlOs.1 ", "password": "CarlosPassword123!"})
    assert r_reg.status_code == 201
    carlos = r_reg.json()["user"]
    assert carlos["username"] == "carlos.1"
    assert carlos["status"] == "pending"
    assert "password_hash" not in carlos and "password_salt" not in carlos

    # Duplicado case-insensitive -> 409
    assert anon.post("/api/auth/register", json={"username": "CARLOS.1", "password": "OtherPassword123!"}).status_code == 409

    # 3. Login anti-enumeração:
    # usuário inexistente -> 401
    r_miss = anon.post("/api/auth/login", json={"username": "naoexiste", "password": "AnyPassword123!"})
    assert r_miss.status_code == 401
    # usuário pending com senha ERRADA -> 401 (NÃO 403!)
    r_pend_wrong = anon.post("/api/auth/login", json={"username": "carlos.1", "password": "WrongPassword123!"})
    assert r_pend_wrong.status_code == 401
    # usuário pending com senha CERTA -> 403
    r_pend_ok = anon.post("/api/auth/login", json={"username": "carlos.1", "password": "CarlosPassword123!"})
    assert r_pend_ok.status_code == 403

    # 4. Cookie Secure + HttpOnly + SameSite=lax
    monkeypatch.setenv("RADIOPLAN_COOKIE_SECURE", "1")
    c_tmp = _new_client(app, _stack)
    r_login = c_tmp.post("/api/auth/login", json={"username": "alice", "password": "alicePassword123!"})
    monkeypatch.delenv("RADIOPLAN_COOKIE_SECURE", raising=False)
    assert r_login.status_code == 200
    sc = r_login.headers.get("set-cookie", "").lower()
    assert "radioplan_session=" in sc
    assert "httponly" in sc
    assert "samesite=lax" in sc
    assert "secure" in sc

    # 5. Último admin ativo protegido -> 409
    admin_id = admin.get("/api/auth/me").json()["user"]["id"]
    assert admin.post(f"/api/admin/users/{admin_id}/disable").status_code == 409
    assert admin.post(f"/api/admin/users/{admin_id}/reject").status_code == 409
    assert admin.post(f"/api/admin/users/{admin_id}/role", json={"role": "user"}).status_code == 409

    # 6. Disable revoga sessões imediatamente
    alice_id = user_a.get("/api/auth/me").json()["user"]["id"]
    assert admin.post(f"/api/admin/users/{alice_id}/disable").status_code == 200
    assert user_a.get("/api/auth/me").json()["authenticated"] is False
    # Reabilitar e logar novamente
    assert admin.post(f"/api/admin/users/{alice_id}/enable").status_code == 200
    _r_l1 = user_a.post("/api/auth/login", json={"username": "alice", "password": "alicePassword123!"})
    assert _r_l1.status_code == 200
    user_a.headers["X-CSRF-Token"] = _r_l1.json()["user"]["csrf_token"]

    # 7. Change-password revoga outras sessões
    alice_sess2 = _new_client(app, _stack)
    assert alice_sess2.post("/api/auth/login", json={"username": "alice", "password": "alicePassword123!"}).status_code == 200
    assert user_a.post(
        "/api/auth/change-password",
        json={"current_password": "alicePassword123!", "new_password": "NewAlicePassword123!"},
    ).status_code == 200
    assert alice_sess2.get("/api/auth/me").json()["authenticated"] is False

    # 8. Reset-code (1x atômico + sem vazar em /users ou /audit + expirado)
    r_rc = admin.post(f"/api/admin/users/{alice_id}/reset-code")
    assert r_rc.status_code == 200
    code = r_rc.json()["code"]
    assert len(code) >= 12

    # Não vaza em /admin/users nem /admin/audit
    users_dump = json.dumps(admin.get("/api/admin/users").json())
    audit_dump = json.dumps(admin.get("/api/admin/audit").json())
    assert code not in users_dump and "password_hash" not in users_dump
    assert code not in audit_dump and "password_hash" not in audit_dump

    # 1º uso funciona
    r_rst1 = anon.post("/api/auth/reset-password", json={"username": "alice", "code": code, "new_password": "ResetAlicePassword99!"})
    assert r_rst1.status_code == 200
    # 2º uso falha (uso único atômico)
    r_rst2 = anon.post("/api/auth/reset-password", json={"username": "alice", "code": code, "new_password": "ResetAlicePassword98!"})
    assert r_rst2.status_code == 400
    # Login com nova senha funciona
    _r_l2 = user_a.post("/api/auth/login", json={"username": "alice", "password": "ResetAlicePassword99!"})
    assert _r_l2.status_code == 200
    user_a.headers["X-CSRF-Token"] = _r_l2.json()["user"]["csrf_token"]

    # Código expirado -> 400
    r_rc2 = admin.post(f"/api/admin/users/{alice_id}/reset-code")
    code2 = r_rc2.json()["code"]
    conn = sqlite3.connect(str(db_path))
    conn.execute("UPDATE password_reset_codes SET expires_at = '2000-01-01T00:00:00Z';")
    conn.commit()
    conn.close()
    assert anon.post("/api/auth/reset-password", json={"username": "alice", "code": code2, "new_password": "ExpiredTryPassword1!"}).status_code == 400

    # Logout limpa sessão
    assert user_a.post("/api/auth/logout").status_code == 200
    assert user_a.get("/api/auth/me").json()["authenticated"] is False


def test_m9_2_bootstrap_env_and_cli(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    # Env bootstrap 1x
    db1 = tmp_path / "env.db"
    monkeypatch.setenv("RADIOPLAN_BOOTSTRAP_ADMIN_USER", "envadmin")
    monkeypatch.setenv("RADIOPLAN_BOOTSTRAP_ADMIN_PASS", "EnvAdminPass123!")
    app1 = create_app(db_path=db1, auth_mode="multiuser", offline=True)
    with TestClient(app1) as c1:
        assert c1.get("/api/auth/me").json()["needs_bootstrap"] is False
        assert c1.post("/api/auth/login", json={"username": "envadmin", "password": "EnvAdminPass123!"}).status_code == 200
    # Restart com env ainda setado não falha nem duplica
    app1b = create_app(db_path=db1, auth_mode="multiuser", offline=True)
    with TestClient(app1b) as c1b:
        assert c1b.get("/api/auth/me").json()["needs_bootstrap"] is False

    # CLI create-admin
    monkeypatch.delenv("RADIOPLAN_BOOTSTRAP_ADMIN_USER", raising=False)
    monkeypatch.delenv("RADIOPLAN_BOOTSTRAP_ADMIN_PASS", raising=False)
    db2 = tmp_path / "cli.db"
    env = dict(os.environ)
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1] / "backend")
    p1 = subprocess.run(
        [
            sys.executable, "-m", "radioplan.cli", "create-admin",
            "--db-path", str(db2),
            "--username", "cliadmin",
            "--password", "CliAdminPass123!",
            "--display-name", "CLI Admin",
        ],
        capture_output=True,
        text=True,
        env=env,
    )
    assert p1.returncode == 0, p1.stderr
    # 2ª execução falha (já existe admin)
    p2 = subprocess.run(
        [
            sys.executable, "-m", "radioplan.cli", "create-admin",
            "--db-path", str(db2),
            "--username", "cliadmin2",
            "--password", "CliAdminPass123!",
        ],
        capture_output=True,
        text=True,
        env=env,
    )
    assert p2.returncode != 0


# ---------------------------------------------------------------------------
# M9-3: Introspecção 100% de app.routes (zero rota órfã)
# ---------------------------------------------------------------------------

ROUTE_PERMISSION_MATRIX: dict[tuple[str, str], str] = {
    # Health & public utilities
    ("GET", "/api/health"): "public_safe",
    ("GET", "/api/coords/parse"): "public_safe",
    ("GET", "/api/antennas/builtins"): "public_safe",
    # Auth
    ("GET", "/api/auth/me"): "public_auth",
    ("POST", "/api/auth/bootstrap"): "public_auth_bootstrap",
    ("POST", "/api/auth/register"): "public_auth",
    ("POST", "/api/auth/login"): "public_auth",
    ("POST", "/api/auth/logout"): "public_auth",
    ("POST", "/api/auth/reset-password"): "public_auth",
    ("POST", "/api/auth/change-password"): "user",
    # Admin
    ("GET", "/api/admin/users"): "admin",
    ("POST", "/api/admin/users/{user_id}/approve"): "admin",
    ("POST", "/api/admin/users/{user_id}/reject"): "admin",
    ("POST", "/api/admin/users/{user_id}/disable"): "admin",
    ("POST", "/api/admin/users/{user_id}/enable"): "admin",
    ("POST", "/api/admin/users/{user_id}/role"): "admin",
    ("POST", "/api/admin/users/{user_id}/reset-code"): "admin",
    ("GET", "/api/admin/audit"): "admin",
    # DEM
    ("GET", "/api/dem/elevation"): "user",
    # Sites
    ("GET", "/api/sites"): "can_read_list",
    ("POST", "/api/sites"): "user",
    ("GET", "/api/sites/export-csv"): "can_read_list",
    ("POST", "/api/sites/import-csv"): "user",
    ("GET", "/api/sites/{site_id}"): "can_read",
    ("PUT", "/api/sites/{site_id}"): "can_write",
    ("DELETE", "/api/sites/{site_id}"): "can_write",
    ("POST", "/api/sites/{site_id}/set-home"): "user_can_read_site",
    # Presets
    ("GET", "/api/presets"): "can_read_list",
    ("POST", "/api/presets"): "user",
    ("PUT", "/api/presets/{preset_id}"): "can_write",
    ("DELETE", "/api/presets/{preset_id}"): "can_write",
    # Links
    ("POST", "/api/links/calculate"): "user_fk_can_read",
    ("POST", "/api/links/export.pdf"): "user_fk_can_read",
    ("GET", "/api/links"): "can_read_list",
    ("POST", "/api/links"): "user_fk_can_read",
    ("GET", "/api/links/{link_id}"): "can_read",
    ("PUT", "/api/links/{link_id}"): "can_write_fk_can_read",
    ("DELETE", "/api/links/{link_id}"): "can_write",
    ("GET", "/api/links/{link_id}/export.pdf"): "can_read",
    ("POST", "/api/links/{link_id}/export.pdf"): "user_can_read",
    # Coverages & Jobs
    ("POST", "/api/coverages/jobs"): "user_fk_can_read_res_cap",
    ("GET", "/api/coverages/jobs/{job_id}"): "user_job_owner",
    ("POST", "/api/coverages/jobs/{job_id}/cancel"): "user_job_owner",
    ("GET", "/api/coverages"): "can_read_list",
    ("GET", "/api/coverages/{coverage_id}"): "can_read",
    ("PATCH", "/api/coverages/{coverage_id}"): "can_write_a3",
    ("DELETE", "/api/coverages/{coverage_id}"): "can_write_a3",
    ("GET", "/api/coverages/{coverage_id}/overlay.png"): "can_read_private_hdr",
    ("GET", "/api/coverages/{coverage_id}/export.kmz"): "can_read_private_hdr",
    ("GET", "/api/coverages/{coverage_id}/export.pdf"): "can_read_private_hdr",
    ("POST", "/api/coverages/{coverage_id}/export.pdf"): "user_can_read",
    ("GET", "/api/coverages/{coverage_id}/population"): "can_read_private_hdr",
    ("POST", "/api/coverages/{coverage_id}/population"): "can_write",
    ("GET", "/api/coverages/{coverage_id}/sample"): "can_read",
    # Combined Coverages
    ("POST", "/api/coverages/combine"): "user_fk_can_read_a3",
    ("GET", "/api/coverages/combined"): "can_read_list",
    ("GET", "/api/coverages/combined/{combined_id}"): "can_read",
    ("PATCH", "/api/coverages/combined/{combined_id}"): "can_write_a3",
    ("PUT", "/api/coverages/combined/{combined_id}"): "can_write_fk_a3",
    ("DELETE", "/api/coverages/combined/{combined_id}"): "can_write",
    ("GET", "/api/coverages/combined/{combined_id}/overlay.png"): "can_read_private_hdr",
    ("GET", "/api/coverages/combined/{combined_id}/export.kmz"): "can_read_private_hdr",
    ("GET", "/api/coverages/combined/{combined_id}/export.pdf"): "can_read_private_hdr",
    ("POST", "/api/coverages/combined/{combined_id}/export.pdf"): "user_can_read",
    ("GET", "/api/coverages/combined/{combined_id}/population"): "can_read_private_hdr",
    ("POST", "/api/coverages/combined/{combined_id}/population"): "can_write",
    # Cache regional
    ("GET", "/api/cache/regional/status"): "user",
    ("DELETE", "/api/cache/regional/{kind}"): "admin",
    # Antennas
    ("GET", "/api/antennas"): "can_read_list",
    ("POST", "/api/antennas/upload"): "user",
    ("GET", "/api/antennas/{antenna_id:int}"): "can_read",
    ("PATCH", "/api/antennas/{antenna_id:int}"): "can_write",
    ("DELETE", "/api/antennas/{antenna_id:int}"): "can_write",
    ("GET", "/api/antennas/{antenna_id:int}/download.ant"): "can_read_private_hdr",
    # MeshMonitor (15 rotas -> admin)
    ("GET", "/api/integrations/meshmonitor/config"): "admin",
    ("PUT", "/api/integrations/meshmonitor/config"): "admin",
    ("PUT", "/api/integrations/meshmonitor/token"): "admin",
    ("DELETE", "/api/integrations/meshmonitor/token"): "admin",
    ("POST", "/api/integrations/meshmonitor/test"): "admin",
    ("POST", "/api/integrations/meshmonitor/preview"): "admin",
    ("POST", "/api/integrations/meshmonitor/sync"): "admin",
    ("GET", "/api/integrations/meshmonitor/status"): "admin",
    ("GET", "/api/integrations/meshmonitor/links"): "admin",
    ("GET", "/api/integrations/meshmonitor/ignored"): "admin",
    ("GET", "/api/integrations/meshmonitor/force-include"): "admin",
    ("POST", "/api/integrations/meshmonitor/force-include"): "admin",
    ("DELETE", "/api/integrations/meshmonitor/force-include/{node_id}"): "admin",
    ("POST", "/api/integrations/meshmonitor/links/{node_id}/unignore"): "admin",
    ("POST", "/api/integrations/meshmonitor/links/{node_id}/reset-manual"): "admin",
}


def test_m9_3_route_introspection_zero_orphan_routes(tmp_path: Path):
    app = create_app(db_path=tmp_path / "r.db", auth_mode="multiuser", offline=True)
    actual: set[tuple[str, str]] = set()
    for rt in app.routes:
        path = getattr(rt, "path", "")
        if not path.startswith("/api"):
            continue
        for method in (getattr(rt, "methods", None) or set()):
            if method in {"HEAD", "OPTIONS"}:
                continue
            actual.add((method, path))
    expected = set(ROUTE_PERMISSION_MATRIX.keys())
    assert actual == expected, f"Divergência de rotas! Faltando na matriz: {actual - expected}; Sobrando: {expected - actual}"


# ---------------------------------------------------------------------------
# M9-3 + A1, A2, A3, A5: Matriz de permissões, isolamento, downloads e invariantes
# ---------------------------------------------------------------------------

def test_m9_3_permissions_isolation_a1_a2_a3_a5(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    _app, _db_path, anon, admin, user_a, user_b, _stack = _setup_multiuser(tmp_path)

    # A5: /api/health não vaza path interno em multiuser
    h = anon.get("/api/health").json()
    assert h["auth_mode"] == "multiuser"
    assert "path" not in h["db"]

    # Anônimo bloqueado (401) em escrita, cálculos, cache, admin e MeshMonitor
    assert anon.post("/api/sites", json=_make_site_payload("Anon")).status_code == 401
    assert anon.get("/api/dem/elevation", params={"lat": -23.5, "lon": -46.6}).status_code == 401
    assert anon.get("/api/cache/regional/status").status_code == 401
    assert anon.delete("/api/cache/regional/all").status_code == 401
    assert anon.get("/api/admin/users").status_code == 401
    assert anon.get("/api/integrations/meshmonitor/config").status_code == 401

    # User comum bloqueado (403) em Admin, Cache DELETE e MeshMonitor
    assert user_a.get("/api/admin/users").status_code == 403
    assert user_a.delete("/api/cache/regional/all").status_code == 403
    assert user_a.get("/api/integrations/meshmonitor/config").status_code == 403
    assert user_a.post("/api/integrations/meshmonitor/sync").status_code == 403
    assert user_a.get("/api/integrations/meshmonitor/force-include").status_code == 403
    assert user_a.post("/api/integrations/meshmonitor/force-include", json={"node_id": "!14ab1639"}).status_code == 403
    assert user_a.get("/api/cache/regional/status").status_code == 200

    # User comum não pode criar recurso is_public=True -> 403
    assert user_a.post("/api/sites", json=_make_site_payload("PubByA", is_public=True)).status_code == 403
    assert user_a.post("/api/presets", json={"name": "P", "freq_mhz": 915.0, "tx_power_w": 0.1, "rx_sensitivity_dbm": -120.0, "is_public": True}).status_code == 403

    # Admin cria site público + antena pública; Alice cria site privado + antena privada
    s_pub = admin.post("/api/sites", json=_make_site_payload("Torre Publica", -23.55, -46.63, is_public=True)).json()
    s_a = user_a.post("/api/sites", json=_make_site_payload("Torre Alice", -23.56, -46.64)).json()
    s_b = user_b.post("/api/sites", json=_make_site_payload("Torre Bob", -23.57, -46.65)).json()
    assert s_pub["is_public"] is True and s_a["is_public"] is False

    ant_pub = admin.post(
        "/api/antennas/upload",
        files={"file": ("pub.ant", _sample_ant_bytes(), "text/plain")},
        data={"name": "Ant Pub", "is_public": "true"},
    ).json()
    ant_a = user_a.post(
        "/api/antennas/upload",
        files={"file": ("a.ant", _sample_ant_bytes(), "text/plain")},
        data={"name": "Ant Alice"},
    ).json()
    assert user_a.post(
        "/api/antennas/upload",
        files={"file": ("x.ant", _sample_ant_bytes(), "text/plain")},
        data={"name": "Ant Pub Fail", "is_public": "true"},
    ).status_code == 403

    # Isolamento de leitura + export-csv (A5)
    assert [s["id"] for s in anon.get("/api/sites").json()] == [s_pub["id"]]
    assert set(s["id"] for s in user_a.get("/api/sites").json()) == {s_pub["id"], s_a["id"]}
    assert set(s["id"] for s in user_b.get("/api/sites").json()) == {s_pub["id"], s_b["id"]}
    assert anon.get(f"/api/sites/{s_a['id']}").status_code == 404
    assert user_b.get(f"/api/sites/{s_a['id']}").status_code == 404
    assert user_b.delete(f"/api/sites/{s_pub['id']}").status_code == 404
    csv_anon = anon.get("/api/sites/export-csv").text
    assert "Torre Publica" in csv_anon and "Torre Alice" not in csv_anon
    csv_b = user_b.get("/api/sites/export-csv").text
    assert "Torre Bob" in csv_b and "Torre Publica" in csv_b and "Torre Alice" not in csv_b

    # Downloads .ant: 404 para privado de terceiro + Cache-Control: private, no-store (A5)
    assert anon.get(f"/api/antennas/{ant_a['id']}/download.ant").status_code == 404
    assert user_b.get(f"/api/antennas/{ant_a['id']}/download.ant").status_code == 404
    r_ant_a = user_a.get(f"/api/antennas/{ant_a['id']}/download.ant")
    assert r_ant_a.status_code == 200
    assert r_ant_a.headers.get("cache-control") == "private, no-store"
    r_ant_pub = anon.get(f"/api/antennas/{ant_pub['id']}/download.ant")
    assert r_ant_pub.status_code == 200
    assert "no-store" not in r_ant_pub.headers.get("cache-control", "")

    # home_site_id isolado por usuário
    assert user_a.post(f"/api/sites/{s_a['id']}/set-home").status_code == 200
    assert user_b.post(f"/api/sites/{s_pub['id']}/set-home").status_code == 200
    assert user_b.post(f"/api/sites/{s_a['id']}/set-home").status_code == 404
    a_sites = {s["id"]: s["is_home"] for s in user_a.get("/api/sites").json()}
    b_sites = {s["id"]: s["is_home"] for s in user_b.get("/api/sites").json()}
    assert a_sites[s_a["id"]] is True and a_sites[s_pub["id"]] is False
    assert b_sites[s_pub["id"]] is True and b_sites[s_b["id"]] is False

    # A2: FK anti-IDOR em Links (Bob não pode referenciar site/antena privado de Alice, mas pode usar público)
    link_bad = {
        "name": "IDOR",
        "tx_site_id": s_a["id"],
        "rx_site_id": s_b["id"],
        "freq_mhz": 915.0,
    }
    assert user_b.post("/api/links", json=link_bad).status_code == 404
    assert user_b.post("/api/links/calculate", json=link_bad).status_code == 404
    assert user_b.post("/api/links/export.pdf", json=link_bad).status_code == 404
    assert user_b.post(
        "/api/links",
        json={"name": "IDOR Ant", "tx_site_id": s_pub["id"], "rx_site_id": s_b["id"], "freq_mhz": 915.0, "tx_antenna_id": ant_a["id"]},
    ).status_code == 404

    # Bob usa site público + site próprio + antena pública -> 201
    r_link_b = user_b.post(
        "/api/links",
        json={"name": "Link Bob", "tx_site_id": s_pub["id"], "rx_site_id": s_b["id"], "freq_mhz": 915.0, "tx_antenna_id": ant_pub["id"]},
    )
    assert r_link_b.status_code == 201, r_link_b.text
    link_b_id = r_link_b.json()["id"]
    assert user_a.get(f"/api/links/{link_b_id}/export.pdf").status_code == 404
    r_lpdf = user_b.get(f"/api/links/{link_b_id}/export.pdf")
    assert r_lpdf.status_code == 200 and r_lpdf.headers.get("cache-control") == "private, no-store"

    # Teto de resolução: user comum bloqueado em ultra/maxima (403); admin liberado
    assert user_a.post("/api/coverages/jobs", json=_make_coverage_job_payload(s_a["id"], resolution="ultra")).status_code == 403
    assert user_a.post("/api/coverages/jobs", json=_make_coverage_job_payload(s_a["id"], resolution="maxima")).status_code == 403
    monkeypatch.setenv("RADIOPLAN_USER_MAX_RESOLUTION", "media")
    assert user_a.post("/api/coverages/jobs", json=_make_coverage_job_payload(s_a["id"], resolution="alta")).status_code == 403
    monkeypatch.delenv("RADIOPLAN_USER_MAX_RESOLUTION", raising=False)

    # A2 em coverage job: Bob não pode usar site privado de Alice
    assert user_b.post("/api/coverages/jobs", json=_make_coverage_job_payload(s_a["id"])).status_code == 404

    # A1: JobManager isolation (Alice cria cobertura; Bob recebe 404 no job; Admin vê)
    r_ja = user_a.post("/api/coverages/jobs", json=_make_coverage_job_payload(s_a["id"]))
    assert r_ja.status_code == 202, r_ja.text
    ja_id = r_ja.json()["job_id"]
    assert user_b.get(f"/api/coverages/jobs/{ja_id}").status_code == 404
    assert user_b.post(f"/api/coverages/jobs/{ja_id}/cancel").status_code == 404
    assert admin.get(f"/api/coverages/jobs/{ja_id}").status_code == 200
    ja_done = _wait_job(user_a, ja_id)
    assert ja_done["status"] == "completed", ja_done
    cov_a_id = ja_done["coverage_id"]

    # A1: replace_coverage_id de terceiro -> 404
    assert user_b.post(
        "/api/coverages/jobs",
        json=_make_coverage_job_payload(s_b["id"], replace_coverage_id=cov_a_id),
    ).status_code == 404

    # A5 downloads privados de cobertura: 404 para anônimo/Bob, private no-store para Alice
    for suffix in ("overlay.png", "export.kmz", "export.pdf", "population", "sample?lat=-23.56&lon=-46.64"):
        assert anon.get(f"/api/coverages/{cov_a_id}/{suffix}").status_code == 404
        assert user_b.get(f"/api/coverages/{cov_a_id}/{suffix}").status_code == 404
    assert user_a.get(f"/api/coverages/{cov_a_id}/overlay.png").headers.get("cache-control") == "private, no-store"
    assert user_a.get(f"/api/coverages/{cov_a_id}/export.kmz").headers.get("cache-control") == "private, no-store"
    assert user_a.get(f"/api/coverages/{cov_a_id}/export.pdf").headers.get("cache-control") == "private, no-store"

    # Admin cria 2 coberturas públicas para testar A2 (POST /population) e A3 (invariante bidirecional)
    r_jp1 = admin.post("/api/coverages/jobs", json=_make_coverage_job_payload(s_pub["id"], is_public=True))
    r_jp2 = admin.post("/api/coverages/jobs", json=_make_coverage_job_payload(s_pub["id"], is_public=True))
    cov_p1 = _wait_job(admin, r_jp1.json()["job_id"])["coverage_id"]
    cov_p2 = _wait_job(admin, r_jp2.json()["job_id"])["coverage_id"]

    # A2: POST /population exige can_write (Bob lê cobertura pública, mas não pode disparar POST /population)
    assert user_b.get(f"/api/coverages/{cov_p1}/population").status_code == 200
    assert user_b.post(f"/api/coverages/{cov_p1}/population").status_code == 404

    # A3 direção 1: combinação pública contendo cobertura privada -> 400
    r_comb_bad = admin.post(
        "/api/coverages/combine",
        json={"name": "Comb Bad", "coverage_ids": [cov_p1, cov_a_id], "mode": "best_signal", "is_public": True},
    )
    assert r_comb_bad.status_code == 400

    # Admin cria combinação pública válida com 2 coberturas públicas
    r_comb_pub = admin.post(
        "/api/coverages/combine",
        json={"name": "Comb Pub", "coverage_ids": [cov_p1, cov_p2], "mode": "best_signal", "is_public": True},
    )
    assert r_comb_pub.status_code == 201, r_comb_pub.text
    comb_pub_id = r_comb_pub.json()["id"]

    # A2 em combined: Bob lê combinação pública, mas POST /population exige can_write -> 404
    assert anon.get(f"/api/coverages/combined/{comb_pub_id}/overlay.png").status_code == 200
    assert user_b.post(f"/api/coverages/combined/{comb_pub_id}/population").status_code == 404

    # A3 direção 2: despublicar ou deletar cobertura referenciada por combinação pública -> 409 listando ID
    r_unpub = admin.patch(f"/api/coverages/{cov_p1}", json={"is_public": False})
    assert r_unpub.status_code == 409
    assert str(comb_pub_id) in r_unpub.json()["detail"]

    r_del = admin.delete(f"/api/coverages/{cov_p1}")
    assert r_del.status_code == 409
    assert str(comb_pub_id) in r_del.json()["detail"]

    # Após despublicar a combinação, despublicar cov_p1 funciona
    assert admin.patch(f"/api/coverages/combined/{comb_pub_id}", json={"is_public": False}).status_code == 200
    assert admin.patch(f"/api/coverages/{cov_p1}", json={"is_public": False}).status_code == 200


# ---------------------------------------------------------------------------
# M9-4 + A7: PDF combinado com _draw_kv_table sincronizado (sem sobreposição)
# ---------------------------------------------------------------------------

def test_m9_4_combined_pdf_kv_table_no_overlap(tmp_path: Path):
    # Gera um PNG dummy e chama build_combined_coverage_pdf com população preenchida
    from PIL import Image
    import io

    img = Image.new("RGBA", (64, 64), (34, 197, 94, 180))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    overlay_png = buf.getvalue()

    comb = {
        "id": 99,
        "name": "Rede Metropolitana Combinada Teste M9",
        "mode": "best_signal",
        "bounds": {"south": -23.6, "west": -46.7, "north": -23.5, "east": -46.6},
        "area_total_km2": 24.6,
        "area_strong_km2": 6.2,
        "area_weak_km2": 18.4,
        "area_overlap_2plus_km2": 3.1,
        "gain_km2": 8.5,
        "sources": [
            {"coverage_id": 1, "name": "Torre Norte", "site_name": "Morro Norte", "lat": -23.52, "lon": -46.65, "freq_mhz": 915.0, "radius_km": 5.0, "area_km2": 14.0},
            {"coverage_id": 2, "name": "Torre Sul", "site_name": "Morro Sul", "lat": -23.58, "lon": -46.62, "freq_mhz": 915.0, "radius_km": 5.0, "area_km2": 13.7},
        ],
    }
    pop = {
        "population_strong": 12345,
        "population_weak": 45678,
        "population_total": 58023,
        "population_redundant": 4321,
        "source": "WorldPop 2020 constrained (UNadj), ~100 m",
    }

    pdf_bytes = build_combined_coverage_pdf(
        comb=comb,
        mode="best_signal",
        overlay_png_bytes=overlay_png,
        map_img=None,
        population=pop,
    )
    assert pdf_bytes.startswith(b"%PDF-")

    pdf_file = tmp_path / "combined_m9.pdf"
    pdf_file.write_bytes(pdf_bytes)
    txt = subprocess.check_output(["pdftotext", "-enc", "UTF-8", str(pdf_file), "-"], text=True, encoding="utf-8")
    assert "População Coberta (sem dupla contagem)" in txt
    assert "Forte:" in txt
    assert "?" not in txt
