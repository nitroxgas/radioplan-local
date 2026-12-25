"""Testes offline do Marco 11 (C1–C6: CSRF, Origin/Referer, Trusted Proxies, Headers/CSP/HSTS, Rate Limit/Lockout, Job Concurrency e Cotas)."""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import tifffile
from fastapi.testclient import TestClient

from radioplan.api import create_app
from radioplan.coverage import CoverageJob, JobConcurrencyLimitError, JobManager
from radioplan.db import Database
from radioplan.security import (
    BoundedRateLimiter,
    UsernameLockoutTracker,
    extract_client_ip,
    is_https_request,
    parse_trusted_proxies,
)


def _make_dem(dem_dir: Path) -> None:
    dem_dir.mkdir(parents=True, exist_ok=True)
    tifffile.imwrite(
        str(dem_dir / "Copernicus_DSM_COG_10_S24_00_W047_00_DEM.tif"),
        np.full((100, 100), 750.0, dtype=np.float32),
    )


def _bootstrap_admin(client: TestClient, username: str = "admin", password: str = "AdminPassword123!") -> str:
    r = client.post("/api/auth/bootstrap", json={"username": username, "password": password})
    assert r.status_code == 201, r.text
    csrf = r.json()["user"]["csrf_token"]
    client.headers["X-CSRF-Token"] = csrf
    return csrf


def _register_approve_login(admin: TestClient, client: TestClient, username: str, password: str) -> str:
    r_reg = client.post("/api/auth/register", json={"username": username, "password": password})
    assert r_reg.status_code == 201, r_reg.text
    uid = r_reg.json()["user"]["id"]
    assert admin.post(f"/api/admin/users/{uid}/approve").status_code == 200
    r_l = client.post("/api/auth/login", json={"username": username, "password": password})
    assert r_l.status_code == 200, r_l.text
    csrf = r_l.json()["user"]["csrf_token"]
    client.headers["X-CSRF-Token"] = csrf
    return csrf


def test_m11_csrf_required_on_all_authenticated_mutations(tmp_path: Path):
    dem_dir = tmp_path / "dem"
    _make_dem(dem_dir)
    app = create_app(db_path=tmp_path / "csrf.db", cache_dir=dem_dir, auth_mode="multiuser", offline=True)
    with TestClient(app) as admin:
        csrf = _bootstrap_admin(admin)

        # Remove CSRF -> todas as mutações autenticadas devem retornar 403
        admin.headers.pop("X-CSRF-Token", None)

        # 1. POST /api/sites
        assert admin.post("/api/sites", json={"name": "S1", "lat": -23.55, "lon": -46.63}).status_code == 403
        # 2. Token inválido -> 403
        assert admin.post(
            "/api/sites",
            json={"name": "S1", "lat": -23.55, "lon": -46.63},
            headers={"X-CSRF-Token": "invalido"},
        ).status_code == 403
        # 3. POST /api/sites/import-csv (multipart) sem CSRF -> 403
        csv_bytes = b"name,lat,lon\nCSV1,-23.55,-46.63\n"
        assert admin.post(
            "/api/sites/import-csv",
            files={"file": ("sites.csv", csv_bytes, "text/csv")},
        ).status_code == 403
        # 4. POST /api/links/export.pdf sem CSRF -> 403
        link_payload = {
            "tx_lat": -23.55,
            "tx_lon": -46.63,
            "rx_lat": -23.54,
            "rx_lon": -46.62,
            "freq_mhz": 915.0,
        }
        assert admin.post("/api/links/export.pdf", json=link_payload).status_code == 403
        # 5. POST /api/auth/logout sem CSRF -> 403
        assert admin.post("/api/auth/logout").status_code == 403

        # Com CSRF válido, todas funcionam
        admin.headers["X-CSRF-Token"] = csrf
        assert admin.post("/api/sites", json={"name": "S1", "lat": -23.55, "lon": -46.63}).status_code == 201
        assert admin.post(
            "/api/sites/import-csv",
            files={"file": ("sites.csv", csv_bytes, "text/csv")},
        ).status_code == 200
        r_pdf = admin.post("/api/links/export.pdf", json=link_payload)
        assert r_pdf.status_code == 200 and r_pdf.content.startswith(b"%PDF")
        assert admin.post("/api/auth/logout").status_code == 200

    # Em modo local: CSRF desligado
    app_local = create_app(db_path=tmp_path / "local_csrf.db", cache_dir=dem_dir, auth_mode="local", offline=True)
    with TestClient(app_local) as cl:
        assert cl.post("/api/sites", json={"name": "LocalS1", "lat": -23.55, "lon": -46.63}).status_code == 201


def test_m11_origin_referer_validation_including_auth(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("RADIOPLAN_ALLOWED_ORIGINS", "https://radioplan.exemplo.com.br")
    app = create_app(db_path=tmp_path / "origin.db", auth_mode="multiuser", offline=True)
    with TestClient(app) as c:
        # Bootstrap sem Origin/Referer -> 403
        assert c.post("/api/auth/bootstrap", json={"username": "admin", "password": "AdminPassword123!"}).status_code == 403
        # Bootstrap com Origin malicioso -> 403
        assert c.post(
            "/api/auth/bootstrap",
            json={"username": "admin", "password": "AdminPassword123!"},
            headers={"Origin": "https://evil.example.com"},
        ).status_code == 403
        # Origin inválido + Referer válido -> 403 (Origin tem precedência)
        assert c.post(
            "/api/auth/bootstrap",
            json={"username": "admin", "password": "AdminPassword123!"},
            headers={
                "Origin": "https://evil.example.com",
                "Referer": "https://radioplan.exemplo.com.br/",
            },
        ).status_code == 403
        # Origin válido -> 201
        r_b = c.post(
            "/api/auth/bootstrap",
            json={"username": "admin", "password": "AdminPassword123!"},
            headers={"Origin": "https://radioplan.exemplo.com.br"},
        )
        assert r_b.status_code == 201
        csrf = r_b.json()["user"]["csrf_token"]

        # Register/login/reset-password com Origin fora -> 403
        for path, body in (
            ("/api/auth/register", {"username": "bob", "password": "BobPassword123!"}),
            ("/api/auth/login", {"username": "admin", "password": "AdminPassword123!"}),
            ("/api/auth/reset-password", {"username": "admin", "code": "abc", "new_password": "NewPassword123!"}),
        ):
            assert c.post(path, json=body, headers={"Origin": "https://evil.example.com"}).status_code == 403

        # Fallback por Referer quando Origin ausente -> permitido
        r_site = c.post(
            "/api/sites",
            json={"name": "RefOK", "lat": -23.55, "lon": -46.63},
            headers={
                "Referer": "https://radioplan.exemplo.com.br/app",
                "X-CSRF-Token": csrf,
            },
        )
        assert r_site.status_code == 201


def test_m11_trusted_proxies_xff_right_to_left_and_security_headers(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    proxies = parse_trusted_proxies("127.0.0.1,::1,192.168.1.11,10.0.0.0/8")

    # Right-to-left: ignora spoofing à esquerda e para no 1º IP não-confiável à direita
    assert extract_client_ip("192.168.1.11", "1.2.3.4, 203.0.113.50, 10.0.0.5", proxies) == "203.0.113.50"
    # Proxy NÃO confiável: ignora XFF e X-Forwarded-Proto
    assert extract_client_ip("198.51.100.9", "203.0.113.50", proxies) == "198.51.100.9"
    assert is_https_request("http", "198.51.100.9", "https", proxies, cookie_secure=False) is False
    # Proxy confiável com X-Forwarded-Proto=https -> True
    assert is_https_request("http", "192.168.1.11", "https", proxies, cookie_secure=False) is True

    # Headers em modo local HTTP: sem HSTS, com CSP MapLibre + nosniff + DENY
    monkeypatch.delenv("RADIOPLAN_COOKIE_SECURE", raising=False)
    app_local = create_app(db_path=tmp_path / "hdr_local.db", auth_mode="local", offline=True)
    with TestClient(app_local) as cl:
        r = cl.get("/api/auth/me")
        assert r.status_code == 200
        assert r.headers["x-content-type-options"] == "nosniff"
        assert r.headers["x-frame-options"] == "DENY"
        assert r.headers["referrer-policy"] == "strict-origin-when-cross-origin"
        assert "geolocation=()" in r.headers["permissions-policy"]
        csp = r.headers["content-security-policy"]
        assert "worker-src 'self' blob:" in csp
        assert "child-src 'self' blob:" in csp
        assert "script-src 'self';" in csp
        assert "https://*.tile.openstreetmap.org" in csp
        assert "https://server.arcgisonline.com" in csp
        directives = {}
        for part in csp.split(";"):
            toks = part.strip().split()
            if toks:
                directives[toks[0]] = toks[1:]
        basemap_hosts = (
            "https://tile.openstreetmap.org",
            "https://*.tile.openstreetmap.org",
            "https://*.tile.opentopomap.org",
            "https://server.arcgisonline.com",
            "https://*.basemaps.cartocdn.com",
        )
        for directive in ("img-src", "connect-src"):
            for host in basemap_hosts:
                assert host in directives[directive], f"{host} ausente em {directive}"
        assert directives["script-src"] == ["'self'"]
        assert "strict-transport-security" not in {k.lower() for k in r.headers.keys()}

    # HSTS quando RADIOPLAN_COOKIE_SECURE=1
    monkeypatch.setenv("RADIOPLAN_COOKIE_SECURE", "1")
    app_https = create_app(db_path=tmp_path / "hdr_https.db", auth_mode="multiuser", offline=True)
    with TestClient(app_https) as ch:
        r_h = ch.get("/api/auth/me")
        assert "max-age=31536000" in r_h.headers.get("strict-transport-security", "")


def test_m11_rate_limit_lockout_reset_and_bounded_keys(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    # 1. Bounded keys eviction
    rl = BoundedRateLimiter(max_keys=5)
    for i in range(20):
        ok, _ = rl.check(f"k:{i}", limit=2, window_s=60.0)
        assert ok is True
    assert rl.key_count() <= 5

    # 2. Auth rate limit por IP -> 429 + Retry-After
    monkeypatch.setenv("RADIOPLAN_AUTH_RATE_LIMIT_MAX", "3")
    monkeypatch.setenv("RADIOPLAN_AUTH_RATE_LIMIT_WINDOW_S", "60")
    monkeypatch.setenv("RADIOPLAN_HEAVY_RATE_LIMIT_MAX", "2")
    monkeypatch.setenv("RADIOPLAN_HEAVY_RATE_LIMIT_WINDOW_S", "60")
    dem_dir = tmp_path / "dem"
    _make_dem(dem_dir)
    app = create_app(db_path=tmp_path / "rl.db", cache_dir=dem_dir, auth_mode="multiuser", offline=True)
    with TestClient(app) as c:
        _bootstrap_admin(c)
        for _ in range(3):
            r = c.post("/api/auth/login", json={"username": "admin", "password": "WrongPassword123!"})
            assert r.status_code == 401
        r4 = c.post("/api/auth/login", json={"username": "admin", "password": "WrongPassword123!"})
        assert r4.status_code == 429
        assert int(r4.headers.get("retry-after", "0")) >= 1

        # Heavy rate limit por usuário (2 OK, 3º -> 429 + Retry-After)
        calc_body = {"tx_lat": -23.55, "tx_lon": -46.63, "rx_lat": -23.54, "rx_lon": -46.62, "freq_mhz": 915.0}
        assert c.post("/api/links/calculate", json=calc_body).status_code == 200
        assert c.post("/api/links/calculate", json=calc_body).status_code == 200
        r_heavy = c.post("/api/links/calculate", json=calc_body)
        assert r_heavy.status_code == 429
        assert int(r_heavy.headers.get("retry-after", "0")) >= 1

    # 3. Lockout progressivo por username + reset ao logar com sucesso
    monkeypatch.setenv("RADIOPLAN_AUTH_RATE_LIMIT_MAX", "50")
    app_lo = create_app(db_path=tmp_path / "lockout.db", auth_mode="multiuser", offline=True)
    with TestClient(app_lo) as c:
        _bootstrap_admin(c)
        # 4 falhas -> ainda não travou; login OK reseta contador
        for _ in range(4):
            assert c.post("/api/auth/login", json={"username": "admin", "password": "WrongPassword123!"}).status_code == 401
        assert c.post("/api/auth/login", json={"username": "admin", "password": "AdminPassword123!"}).status_code == 200
        # Agora 5 falhas consecutivas disparam lockout -> 6ª retorna 429 + Retry-After
        for _ in range(5):
            assert c.post("/api/auth/login", json={"username": "admin", "password": "WrongPassword123!"}).status_code == 401
        r_locked = c.post("/api/auth/login", json={"username": "admin", "password": "AdminPassword123!"})
        assert r_locked.status_code == 429
        assert int(r_locked.headers.get("retry-after", "0")) >= 1

    # Unitário do tracker: record_success limpa lockout
    tr = UsernameLockoutTracker(max_keys=10)
    for _ in range(5):
        tr.record_failure("alice")
    assert tr.check_locked("alice") > 0
    tr.record_success("alice")
    assert tr.check_locked("alice") == 0


def test_m11_job_concurrency_atomic_and_user_quotas_including_csv(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    # 1. Concorrência atômica direta no JobManager
    db_jm = Database(tmp_path / "jm.db")
    jm = JobManager(db_jm, cache_dir=tmp_path / "dem_jm", offline=True)
    try:
        # Injeta 1 job ativo do user 10 sob o lock para testar reserva atômica sem corrida
        with jm._lock:
            jm._jobs["fake1"] = CoverageJob(job_id="fake1", request={}, status="running", owner_id=10)
        # User 10 já tem 1 ativo (max_active_per_user=1) -> 429/JobConcurrencyLimitError
        with pytest.raises(JobConcurrencyLimitError):
            jm.submit({}, owner_id=10, is_admin=False, max_active_per_user=1, max_global_active=2)
        # User 20 pode submeter o 2º global (global=1 < 2), mas 3º global (mesmo admin) bloqueia
        with jm._lock:
            jm._jobs["fake2"] = CoverageJob(job_id="fake2", request={}, status="running", owner_id=20)
        with pytest.raises(JobConcurrencyLimitError):
            jm.submit({}, owner_id=1, is_admin=True, max_active_per_user=1, max_global_active=2)
    finally:
        jm.shutdown()

    # 2. Cotas via API (incluindo import-csv e /api/auth/me)
    monkeypatch.setenv("RADIOPLAN_USER_MAX_SITES", "3")
    monkeypatch.setenv("RADIOPLAN_USER_MAX_LINKS", "2")
    monkeypatch.setenv("RADIOPLAN_USER_MAX_ANTENNAS", "1")
    monkeypatch.setenv("RADIOPLAN_USER_MAX_COVERAGES", "1")
    monkeypatch.setenv("RADIOPLAN_USER_MAX_COMBINED", "1")
    monkeypatch.setenv("RADIOPLAN_HEAVY_RATE_LIMIT_MAX", "100")

    dem_dir = tmp_path / "dem"
    _make_dem(dem_dir)
    app = create_app(db_path=tmp_path / "quotas.db", cache_dir=dem_dir, auth_mode="multiuser", offline=True)
    with TestClient(app) as admin, TestClient(app) as user_a:
        _bootstrap_admin(admin)
        _register_approve_login(admin, user_a, "alice", "AlicePassword123!")

        # /api/auth/me expõe quotas só para usuário comum (None para admin)
        assert admin.get("/api/auth/me").json()["quotas"] is None
        me_a = user_a.get("/api/auth/me").json()
        assert me_a["quotas"] == {"sites": 3, "links": 2, "coverages": 1, "combined": 1, "antennas": 1}

        # Alice cria 2 sites -> OK
        s1 = user_a.post("/api/sites", json={"name": "A1", "lat": -23.55, "lon": -46.63})
        s2 = user_a.post("/api/sites", json={"name": "A2", "lat": -23.54, "lon": -46.62})
        assert s1.status_code == 201 and s2.status_code == 201

        # CSV tentando adicionar 2 novos sites (2 + 2 = 4 > 3) -> 403 e zero inseridos
        csv_over = b"name,lat,lon\nA3,-23.53,-46.61\nA4,-23.52,-46.60\n"
        r_over = user_a.post("/api/sites/import-csv", files={"file": ("over.csv", csv_over, "text/csv")})
        assert r_over.status_code == 403
        assert len(user_a.get("/api/sites").json()) == 2

        # CSV adicionando 1 novo site (2 + 1 = 3 <= 3) -> 200
        csv_ok = b"name,lat,lon\nA3,-23.53,-46.61\n"
        assert user_a.post("/api/sites/import-csv", files={"file": ("ok.csv", csv_ok, "text/csv")}).status_code == 200
        # 4º site via POST -> 403
        assert user_a.post("/api/sites", json={"name": "A4", "lat": -23.51, "lon": -46.59}).status_code == 403

        # Cota de antenas (max 1): 1ª OK, 2ª -> 403
        ant_bytes = ("0.0\n" * 541).encode("utf-8")
        assert user_a.post("/api/antennas/upload", files={"file": ("a1.ant", ant_bytes, "text/plain")}, data={"name": "Ant1"}).status_code == 201
        assert user_a.post("/api/antennas/upload", files={"file": ("a2.ant", ant_bytes, "text/plain")}, data={"name": "Ant2"}).status_code == 403

        # Cota de links (max 2): 2 OK, 3º -> 403
        s1_id, s2_id = s1.json()["id"], s2.json()["id"]
        assert user_a.post("/api/links", json={"name": "L1", "tx_site_id": s1_id, "rx_site_id": s2_id, "freq_mhz": 915.0}).status_code == 201
        assert user_a.post("/api/links", json={"name": "L2", "tx_site_id": s1_id, "rx_site_id": s2_id, "freq_mhz": 915.0}).status_code == 201
        assert user_a.post("/api/links", json={"name": "L3", "tx_site_id": s1_id, "rx_site_id": s2_id, "freq_mhz": 915.0}).status_code == 403

        # Admin é ilimitado (cria 5 sites mesmo com cota=3)
        for i in range(5):
            assert admin.post("/api/sites", json={"name": f"Adm{i}", "lat": -23.50 - i * 0.01, "lon": -46.60}).status_code == 201

def test_hotfix_f3_1_service_environmentfile_after_environment_defaults():
    from pathlib import Path as _P
    unit = (_P(__file__).resolve().parents[1] / "deploy" / "radioplan-local.service").read_text(encoding="utf-8")
    lines = [ln.strip() for ln in unit.splitlines()]
    env_idxs = [i for i, ln in enumerate(lines) if ln.startswith("Environment=")]
    file_idxs = [i for i, ln in enumerate(lines) if ln.startswith("EnvironmentFile=")]
    assert env_idxs, "nenhuma diretiva Environment= encontrada"
    assert file_idxs, "nenhuma diretiva EnvironmentFile= encontrada"
    assert min(file_idxs) > max(env_idxs), (
        f"EnvironmentFile= deve vir depois da última Environment= (env={env_idxs}, file={file_idxs})"
    )
    assert "EnvironmentFile=-/etc/radioplan-local.env" in lines
