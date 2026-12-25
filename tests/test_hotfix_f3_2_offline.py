"""Hotfix Fase 3.2: migração local -> multiuser in-place e cli reset-password."""

from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
from pathlib import Path

from fastapi.testclient import TestClient

from radioplan.api import create_app
from radioplan.auth import BootstrapAlreadyDoneError, hash_password
from radioplan.db import LOCAL_PLACEHOLDER_PASSWORD_HASH, Database


def _seed_local_db(db_path: Path) -> tuple[int, int]:
    db = Database(db_path=db_path)
    db.init_db(auth_mode="local")
    site = db.create_site({
        "name": "Home Local",
        "lat": -23.55,
        "lon": -46.63,
        "owner_id": 1,
        "is_home": True,
    })
    site_id = int(site["id"])
    with sqlite3.connect(db_path) as conn:
        conn.execute("UPDATE users SET home_site_id = ? WHERE id = 1", (site_id,))
        conn.execute(
            """
            INSERT INTO sessions (user_id, token_hash, csrf_token, created_at, last_seen_at, expires_at, ip, user_agent)
            VALUES (1, 'residual-token-hash', 'residual-csrf', '2026-01-01T00:00:00+00:00', '2026-01-01T00:00:00+00:00', '2099-01-01T00:00:00+00:00', '', '')
            """
        )
        conn.commit()
    return site_id, 1


def _user_row(db_path: Path) -> sqlite3.Row:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        return conn.execute("SELECT * FROM users WHERE id = 1").fetchone()
    finally:
        conn.close()


def _count(db_path: Path, sql: str, params: tuple = ()) -> int:
    conn = sqlite3.connect(db_path)
    try:
        return int(conn.execute(sql, params).fetchone()[0])
    finally:
        conn.close()


def _run_cli(args: list[str], db_path: Path) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1] / "backend")
    return subprocess.run(
        [sys.executable, "-m", "radioplan.cli", *args, "--db-path", str(db_path)],
        cwd=str(Path(__file__).resolve().parents[1]),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        stdin=subprocess.DEVNULL,
    )


def test_hotfix_f3_2_local_placeholder_promoted_via_api(tmp_path: Path):
    db_path = tmp_path / "local_to_multi.db"
    site_id, _ = _seed_local_db(db_path)
    assert _user_row(db_path)["password_hash"] == LOCAL_PLACEHOLDER_PASSWORD_HASH

    app = create_app(db_path=db_path, auth_mode="multiuser", offline=True)
    with TestClient(app) as c:
        me = c.get("/api/auth/me").json()
        assert me["needs_bootstrap"] is True
        r_reg = c.post("/api/auth/register", json={"username": "intruso", "password": "Password123!"})
        assert r_reg.status_code == 409
        r_boot = c.post(
            "/api/auth/bootstrap",
            json={"username": "george", "password": "GeorgePassword123!", "display_name": "George"},
        )
        assert r_boot.status_code == 201, r_boot.text
        assert r_boot.json()["user"]["id"] == 1
        assert r_boot.json()["user"]["username"] == "george"
        r2 = c.post("/api/auth/bootstrap", json={"username": "outro", "password": "OutroPassword123!"})
        assert r2.status_code == 409
        assert c.get("/api/auth/me").json()["needs_bootstrap"] is False

    row = _user_row(db_path)
    assert row["username"] == "george"
    assert row["role"] == "admin"
    assert row["status"] == "active"
    assert int(row["home_site_id"]) == site_id
    assert row["password_hash"] != LOCAL_PLACEHOLDER_PASSWORD_HASH
    assert _count(db_path, "SELECT COUNT(*) FROM sites WHERE owner_id = 1") == 1
    assert _count(db_path, "SELECT COUNT(*) FROM sessions WHERE user_id = 1 AND token_hash = 'residual-token-hash'") == 0

    # Reabrir em local não recria nem sobrescreve o admin promovido.
    db = Database(db_path=db_path)
    db.init_db(auth_mode="local")
    row2 = _user_row(db_path)
    assert row2["username"] == "george"
    assert row2["password_hash"] == row["password_hash"]
    assert _count(db_path, "SELECT COUNT(*) FROM users") == 1
    assert _count(db_path, "SELECT COUNT(*) FROM users WHERE username = 'local'") == 0


def test_hotfix_f3_2_cli_create_admin_promotes_placeholder(tmp_path: Path):
    db_path = tmp_path / "cli_promote.db"
    site_id, _ = _seed_local_db(db_path)
    proc = _run_cli(["create-admin", "--username", "admincli", "--password", "CliAdminPassword123!"], db_path)
    assert proc.returncode == 0, proc.stderr
    row = _user_row(db_path)
    assert int(row["id"]) == 1
    assert row["username"] == "admincli"
    assert int(row["home_site_id"]) == site_id
    assert _count(db_path, "SELECT COUNT(*) FROM sites WHERE owner_id = 1") == 1
    assert _count(db_path, "SELECT COUNT(*) FROM sessions WHERE user_id = 1") == 0

    again = _run_cli(["create-admin", "--username", "admin2", "--password", "CliAdminPassword123!"], db_path)
    assert again.returncode == 1

    db = Database(db_path=db_path)
    try:
        db.bootstrap_admin(username="admin3", password_hash=hash_password("CliAdminPassword123!"))
        raise AssertionError("segundo bootstrap deveria falhar")
    except BootstrapAlreadyDoneError:
        pass


def test_hotfix_f3_2_cli_reset_password(tmp_path: Path):
    db_path = tmp_path / "reset.db"
    _seed_local_db(db_path)

    refused = _run_cli(["reset-password", "--username", "local", "--password", "NovaSenhaLocal123!"], db_path)
    assert refused.returncode == 1
    assert "create-admin" in refused.stderr
    assert _user_row(db_path)["password_hash"] == LOCAL_PLACEHOLDER_PASSWORD_HASH

    created = _run_cli(["create-admin", "--username", "admincli", "--password", "CliAdminPassword123!"], db_path)
    assert created.returncode == 0, created.stderr

    app = create_app(db_path=db_path, auth_mode="multiuser", offline=True)
    with TestClient(app) as c:
        login = c.post("/api/auth/login", json={"username": "admincli", "password": "CliAdminPassword123!"})
        assert login.status_code == 200, login.text
    assert _count(db_path, "SELECT COUNT(*) FROM sessions WHERE user_id = 1") >= 1

    missing = _run_cli(["reset-password", "--username", "ninguem", "--password", "QualquerSenha123!"], db_path)
    assert missing.returncode == 1

    no_tty = _run_cli(["reset-password", "--username", "admincli"], db_path)
    assert no_tty.returncode == 2

    new_pw = "SenhaNovaReset456!"
    reset = _run_cli(["reset-password", "--username", "admincli", "--password", new_pw], db_path)
    assert reset.returncode == 0, reset.stderr
    combined = reset.stdout + reset.stderr
    assert new_pw not in combined
    assert "CliAdminPassword123!" not in combined
    stored = _user_row(db_path)["password_hash"]
    assert stored not in combined
    assert _count(db_path, "SELECT COUNT(*) FROM sessions WHERE user_id = 1") == 0

    conn = sqlite3.connect(db_path)
    try:
        audits = conn.execute(
            "SELECT action, detail_json FROM audit_log WHERE action = 'cli_reset_password'"
        ).fetchall()
    finally:
        conn.close()
    assert len(audits) == 1
    blob = audits[0][1] or ""
    assert new_pw not in blob
    assert stored not in blob

    app2 = create_app(db_path=db_path, auth_mode="multiuser", offline=True)
    with TestClient(app2) as c:
        old = c.post("/api/auth/login", json={"username": "admincli", "password": "CliAdminPassword123!"})
        assert old.status_code == 401
        ok = c.post("/api/auth/login", json={"username": "admincli", "password": new_pw})
        assert ok.status_code == 200, ok.text
