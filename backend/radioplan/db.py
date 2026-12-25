"""Persistência SQLite nativa do RadioPlan Local (Marco 2).

Usa sqlite3 da stdlib com WAL, foreign_keys=ON, busy_timeout=5000 e conexões
curtas por operação com fechamento explícito (portável no Windows).
"""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from .auth import BootstrapAlreadyDoneError

LOCAL_PLACEHOLDER_PASSWORD_HASH = "!local-mode-disabled!"

APP_ROOT = Path(__file__).resolve().parents[2]


def resolve_data_dir() -> Path:
    """Resolve diretório de dados respeitando RADIOPLAN_DATA_DIR (R6)."""
    env_dir = (os.environ.get("RADIOPLAN_DATA_DIR") or "").strip()
    if env_dir:
        return Path(env_dir)
    return APP_ROOT / "data"


DEFAULT_DB_PATH = APP_ROOT / "data" / "radioplan.db"
DEFAULT_COVERAGES_DIR = APP_ROOT / "data" / "coverages"

BUILTIN_PRESETS: list[dict[str, Any]] = [
    {
        "name": "LoRa 915 MHz / Meshtastic (BR — 919,875 MHz)",
        "description": "Canal padrão Meshtastic Brasil (AU915/BR) — referência de calibração.",
        "freq_mhz": 919.875,
        "tx_power_w": 0.6,
        "tx_line_loss_db": 0.5,
        "tx_antenna_gain_dbi": 10.0,
        "rx_antenna_gain_dbi": 6.0,
        "rx_line_loss_db": 0.5,
        "rx_sensitivity_dbm": -117.46,
        "reliability_pct": 70.0,
        "use_two_rays": 1,
        "antenna_type": "Omni",
    },
    {
        "name": "LoRa 915 MHz LongFast",
        "description": "Perfil LoRa 915 MHz LongFast típico (sensibilidade -130 dBm).",
        "freq_mhz": 915.0,
        "tx_power_w": 1.0,
        "tx_line_loss_db": 1.0,
        "tx_antenna_gain_dbi": 6.0,
        "rx_antenna_gain_dbi": 3.0,
        "rx_line_loss_db": 0.5,
        "rx_sensitivity_dbm": -130.0,
        "reliability_pct": 70.0,
        "use_two_rays": 0,
        "antenna_type": "Omni",
    },
    {
        "name": "VHF 144 MHz",
        "description": "Rádio amador / voz FM na faixa de 2 m (VHF).",
        "freq_mhz": 145.5,
        "tx_power_w": 25.0,
        "tx_line_loss_db": 1.5,
        "tx_antenna_gain_dbi": 6.0,
        "rx_antenna_gain_dbi": 3.0,
        "rx_line_loss_db": 1.0,
        "rx_sensitivity_dbm": -118.0,
        "reliability_pct": 70.0,
        "use_two_rays": 0,
        "antenna_type": "Omni",
    },
    {
        "name": "UHF 433 MHz",
        "description": "Faixa de 70 cm / telemetria UHF 433 MHz.",
        "freq_mhz": 433.92,
        "tx_power_w": 10.0,
        "tx_line_loss_db": 2.0,
        "tx_antenna_gain_dbi": 6.0,
        "rx_antenna_gain_dbi": 3.0,
        "rx_line_loss_db": 1.5,
        "rx_sensitivity_dbm": -116.0,
        "reliability_pct": 70.0,
        "use_two_rays": 0,
        "antenna_type": "Omni",
    },
    {
        "name": "Wi-Fi 2,4 GHz",
        "description": "Enlace Wi-Fi / ISM 2,4 GHz com antena setorial/elíptica.",
        "freq_mhz": 2437.0,
        "tx_power_w": 0.1,
        "tx_line_loss_db": 1.0,
        "tx_antenna_gain_dbi": 12.0,
        "rx_antenna_gain_dbi": 12.0,
        "rx_line_loss_db": 1.0,
        "rx_sensitivity_dbm": -85.0,
        "reliability_pct": 90.0,
        "use_two_rays": 1,
        "antenna_type": "Ellipse",
    },
    {
        "name": "Wi-Fi 5,8 GHz",
        "description": "Enlace ponto-a-ponto 5,8 GHz com antena direcional.",
        "freq_mhz": 5800.0,
        "tx_power_w": 0.2,
        "tx_line_loss_db": 1.0,
        "tx_antenna_gain_dbi": 18.0,
        "rx_antenna_gain_dbi": 18.0,
        "rx_line_loss_db": 1.0,
        "rx_sensitivity_dbm": -82.0,
        "reliability_pct": 90.0,
        "use_two_rays": 1,
        "antenna_type": "Yagi",
    },
]

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS sites (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    lat REAL NOT NULL,
    lon REAL NOT NULL,
    elevation_m REAL,
    group_name TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    zoom INTEGER NOT NULL DEFAULT 15,
    is_home INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_sites_name_ci ON sites(LOWER(name));
CREATE INDEX IF NOT EXISTS idx_sites_group ON sites(group_name);

CREATE TABLE IF NOT EXISTS presets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    description TEXT NOT NULL DEFAULT '',
    freq_mhz REAL NOT NULL,
    tx_power_w REAL NOT NULL,
    tx_line_loss_db REAL NOT NULL,
    tx_antenna_gain_dbi REAL NOT NULL,
    rx_antenna_gain_dbi REAL NOT NULL,
    rx_line_loss_db REAL NOT NULL,
    rx_sensitivity_dbm REAL NOT NULL,
    reliability_pct REAL NOT NULL DEFAULT 70.0,
    use_two_rays INTEGER NOT NULL DEFAULT 0,
    antenna_type TEXT NOT NULL DEFAULT 'Omni',
    is_builtin INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS links (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    tx_site_id INTEGER REFERENCES sites(id) ON DELETE SET NULL,
    rx_site_id INTEGER REFERENCES sites(id) ON DELETE SET NULL,
    tx_name TEXT NOT NULL DEFAULT '',
    tx_lat REAL NOT NULL,
    tx_lon REAL NOT NULL,
    tx_antenna_height_m REAL NOT NULL DEFAULT 9.0,
    rx_name TEXT NOT NULL DEFAULT '',
    rx_lat REAL NOT NULL,
    rx_lon REAL NOT NULL,
    rx_antenna_height_m REAL NOT NULL DEFAULT 9.0,
    freq_mhz REAL NOT NULL,
    params_json TEXT NOT NULL,
    result_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_links_freq ON links(freq_mhz);

CREATE TABLE IF NOT EXISTS coverages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    site_id INTEGER REFERENCES sites(id) ON DELETE SET NULL,
    site_name TEXT NOT NULL DEFAULT '',
    lat REAL NOT NULL,
    lon REAL NOT NULL,
    antenna_height_m REAL NOT NULL DEFAULT 12.0,
    mobile_height_m REAL NOT NULL DEFAULT 3.0,
    freq_mhz REAL NOT NULL,
    resolution TEXT NOT NULL,
    max_range_km REAL NOT NULL,
    weak_threshold_dbm REAL NOT NULL,
    strong_threshold_dbm REAL NOT NULL,
    params_json TEXT NOT NULL,
    north REAL NOT NULL,
    south REAL NOT NULL,
    east REAL NOT NULL,
    west REAL NOT NULL,
    weak_area_km2 REAL NOT NULL,
    strong_area_km2 REAL NOT NULL,
    total_area_km2 REAL NOT NULL,
    overlay_relpath TEXT NOT NULL,
    grid_relpath TEXT NOT NULL,
    kmz_relpath TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS combined_coverages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    mode TEXT NOT NULL DEFAULT 'best_signal',
    coverage_ids_json TEXT NOT NULL,
    sources_snapshot_json TEXT NOT NULL,
    north REAL NOT NULL,
    south REAL NOT NULL,
    east REAL NOT NULL,
    west REAL NOT NULL,
    area_weak_km2 REAL NOT NULL,
    area_strong_km2 REAL NOT NULL,
    area_total_km2 REAL NOT NULL,
    area_overlap_2plus_km2 REAL NOT NULL,
    individual_max_total_km2 REAL NOT NULL,
    gain_km2 REAL NOT NULL,
    warnings_json TEXT NOT NULL DEFAULT '[]',
    weak_color TEXT NOT NULL DEFAULT '#ffff00',
    strong_color TEXT NOT NULL DEFAULT '#00ff00',
    opacity REAL NOT NULL DEFAULT 0.55,
    grid_relpath TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS antennas (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    source_format TEXT NOT NULL,
    nominal_gain_dbi REAL NOT NULL DEFAULT 0.0,
    h_atten_json TEXT NOT NULL,
    v_atten_json TEXT,
    hpbw_h_deg REAL NOT NULL,
    hpbw_v_deg REAL,
    front_to_back_db REAL NOT NULL,
    max_atten_db REAL NOT NULL,
    warnings_json TEXT NOT NULL DEFAULT '[]',
    original_filename TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS meshmonitor_links (
    source_id TEXT NOT NULL,
    node_id TEXT NOT NULL,
    node_num INTEGER,
    site_id INTEGER REFERENCES sites(id) ON DELETE SET NULL,
    last_synced_name TEXT,
    last_synced_lat REAL,
    last_synced_lon REAL,
    last_synced_elevation REAL,
    last_synced_group TEXT,
    last_synced_description TEXT,
    last_heard INTEGER,
    last_synced_at TEXT,
    raw_role TEXT,
    raw_hw_model TEXT,
    manual_name INTEGER NOT NULL DEFAULT 0,
    manual_position INTEGER NOT NULL DEFAULT 0,
    manual_elevation INTEGER NOT NULL DEFAULT 0,
    manual_group INTEGER NOT NULL DEFAULT 0,
    manual_description INTEGER NOT NULL DEFAULT 0,
    ignored INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    PRIMARY KEY (source_id, node_id)
);

CREATE INDEX IF NOT EXISTS idx_mm_links_site ON meshmonitor_links(site_id);

CREATE TABLE IF NOT EXISTS meshmonitor_config (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    base_url TEXT NOT NULL DEFAULT 'http://127.0.0.1:3001',
    source_id TEXT NOT NULL DEFAULT 'default',
    active_only INTEGER NOT NULL DEFAULT 1,
    since_days INTEGER NOT NULL DEFAULT 7,
    min_precision_bits INTEGER NOT NULL DEFAULT 0,
    skip_mobile INTEGER NOT NULL DEFAULT 0,
    skip_ignored INTEGER NOT NULL DEFAULT 1,
    skip_hidden INTEGER NOT NULL DEFAULT 1,
    skip_meshcore INTEGER NOT NULL DEFAULT 1,
    group_mode TEXT NOT NULL DEFAULT 'single',
    sync_interval_min INTEGER NOT NULL DEFAULT 0,
    timeout_s REAL NOT NULL DEFAULT 10.0,
    publish_public_sites INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS meshmonitor_status (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    last_run_at TEXT,
    last_run_kind TEXT,
    last_result TEXT,
    last_error TEXT,
    last_counts_json TEXT
);

CREATE TABLE IF NOT EXISTS meshmonitor_force_include (
    source_id TEXT NOT NULL,
    node_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (source_id, node_id)
);

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    email TEXT NOT NULL DEFAULT '',
    display_name TEXT NOT NULL DEFAULT '',
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'user' CHECK (role IN ('admin', 'user')),
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'active', 'rejected', 'disabled')),
    home_site_id INTEGER REFERENCES sites(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL,
    approved_at TEXT,
    approved_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    last_login_at TEXT
);

CREATE TABLE IF NOT EXISTS sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token_hash TEXT NOT NULL UNIQUE,
    csrf_token TEXT NOT NULL,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    ip TEXT NOT NULL DEFAULT '',
    user_agent TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id);
CREATE INDEX IF NOT EXISTS idx_sessions_expires ON sessions(expires_at);

CREATE TABLE IF NOT EXISTS password_reset_codes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    code_hash TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    used_at TEXT,
    created_by INTEGER REFERENCES users(id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_reset_codes_user ON password_reset_codes(user_id);

CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    actor_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    action TEXT NOT NULL,
    target_type TEXT NOT NULL DEFAULT '',
    target_id TEXT NOT NULL DEFAULT '',
    detail_json TEXT NOT NULL DEFAULT '{}',
    ip TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_audit_created ON audit_log(created_at DESC);
"""


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Database:
    def __init__(
        self,
        db_path: Path | str = DEFAULT_DB_PATH,
        coverages_dir: Path | str | None = None,
        combined_dir: Path | str | None = None,
    ):
        self.db_path = Path(db_path)
        if coverages_dir is not None:
            self.coverages_dir = Path(coverages_dir)
        else:
            self.coverages_dir = self.db_path.parent / "coverages"
        if combined_dir is not None:
            self.combined_dir = Path(combined_dir)
        else:
            self.combined_dir = self.db_path.parent / "combined"

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("PRAGMA busy_timeout=5000")
            yield conn
        finally:
            conn.close()

    def _backup_pre_f3_if_needed(self) -> Path | None:
        """Backup consistente com WAL via sqlite3.Connection.backup() antes da 1ª migração Fase 3 (A6)."""
        if not self.db_path.is_file() or self.db_path.stat().st_size == 0:
            return None
        bak_path = self.db_path.with_name(self.db_path.name + ".pre-f3.bak")
        if bak_path.exists():
            return None
        src = sqlite3.connect(str(self.db_path), timeout=10.0)
        try:
            src.execute("PRAGMA busy_timeout=5000")
            has_users = src.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='users'"
            ).fetchone()
            if has_users is not None:
                return None
            tmp_bak = self.db_path.with_name(self.db_path.name + ".pre-f3.bak.tmp")
            try:
                if tmp_bak.exists():
                    tmp_bak.unlink()
                dst = sqlite3.connect(str(tmp_bak))
                try:
                    src.backup(dst)
                finally:
                    dst.close()
                os.replace(tmp_bak, bak_path)
            except BaseException:
                try:
                    tmp_bak.unlink(missing_ok=True)
                except OSError:
                    pass
                raise
            return bak_path
        finally:
            src.close()

    @staticmethod
    def _migrate_null_owners_in_conn(conn: sqlite3.Connection, owner_id: int) -> None:
        for tbl in ("sites", "links", "coverages", "combined_coverages", "presets", "antennas"):
            conn.execute(f"UPDATE {tbl} SET owner_id = ? WHERE owner_id IS NULL", (owner_id,))
        row = conn.execute("SELECT home_site_id FROM users WHERE id = ?", (owner_id,)).fetchone()
        if row and row["home_site_id"] is None:
            home = conn.execute("SELECT id FROM sites WHERE is_home = 1 ORDER BY id ASC LIMIT 1").fetchone()
            if home:
                conn.execute("UPDATE users SET home_site_id = ? WHERE id = ?", (int(home["id"]), owner_id))

    def init_db(self, auth_mode: str = "local") -> None:
        """Cria o schema, faz backup pré-F3 (A6) e migra colunas/presets de forma idempotente."""
        self.coverages_dir.mkdir(parents=True, exist_ok=True)
        self.combined_dir.mkdir(parents=True, exist_ok=True)
        self._backup_pre_f3_if_needed()
        now = _now_iso()
        with self._connect() as conn:
            conn.executescript(_SCHEMA_SQL)
            # Migração idempotente de colunas do Marco 5 (preserva bancos legados Fase 1 / Marco 4 — A5)
            cov_cols = {row["name"] for row in conn.execute("PRAGMA table_info(coverages)").fetchall()}
            if "antenna_id" not in cov_cols:
                conn.execute("ALTER TABLE coverages ADD COLUMN antenna_id INTEGER")
            if "tilt_deg" not in cov_cols:
                conn.execute("ALTER TABLE coverages ADD COLUMN tilt_deg REAL NOT NULL DEFAULT 0.0")
            link_cols = {row["name"] for row in conn.execute("PRAGMA table_info(links)").fetchall()}
            if "tx_antenna_id" not in link_cols:
                conn.execute("ALTER TABLE links ADD COLUMN tx_antenna_id INTEGER")
            if "rx_antenna_id" not in link_cols:
                conn.execute("ALTER TABLE links ADD COLUMN rx_antenna_id INTEGER")
            mm_cols = {row["name"] for row in conn.execute("PRAGMA table_info(meshmonitor_links)").fetchall()}
            if mm_cols:
                if "last_synced_elevation" not in mm_cols:
                    conn.execute("ALTER TABLE meshmonitor_links ADD COLUMN last_synced_elevation REAL")
                if "manual_elevation" not in mm_cols:
                    conn.execute("ALTER TABLE meshmonitor_links ADD COLUMN manual_elevation INTEGER NOT NULL DEFAULT 0")
                if "last_synced_description" not in mm_cols:
                    conn.execute("ALTER TABLE meshmonitor_links ADD COLUMN last_synced_description TEXT")
                if "manual_description" not in mm_cols:
                    conn.execute("ALTER TABLE meshmonitor_links ADD COLUMN manual_description INTEGER NOT NULL DEFAULT 0")
            for p in BUILTIN_PRESETS:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO presets (
                        name, description, freq_mhz, tx_power_w, tx_line_loss_db,
                        tx_antenna_gain_dbi, rx_antenna_gain_dbi, rx_line_loss_db,
                        rx_sensitivity_dbm, reliability_pct, use_two_rays, antenna_type,
                        is_builtin, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
                    """,
                    (
                        p["name"], p["description"], p["freq_mhz"], p["tx_power_w"],
                        p["tx_line_loss_db"], p["tx_antenna_gain_dbi"], p["rx_antenna_gain_dbi"],
                        p["rx_line_loss_db"], p["rx_sensitivity_dbm"], p["reliability_pct"],
                        p["use_two_rays"], p["antenna_type"], now, now,
                    ),
                )
            # Migração aditiva Fase 3 (Marco 9): owner_id + is_public em todas as tabelas de recursos
            for tbl in ("sites", "links", "coverages", "combined_coverages", "presets", "antennas"):
                t_cols = {row["name"] for row in conn.execute(f"PRAGMA table_info({tbl})").fetchall()}
                if "owner_id" not in t_cols:
                    conn.execute(f"ALTER TABLE {tbl} ADD COLUMN owner_id INTEGER")
                if "is_public" not in t_cols:
                    conn.execute(f"ALTER TABLE {tbl} ADD COLUMN is_public INTEGER NOT NULL DEFAULT 0")
                conn.execute(f"CREATE INDEX IF NOT EXISTS idx_{tbl}_owner_public ON {tbl}(owner_id, is_public)")
            # Migração aditiva Marco 10 (B3): publish_public_sites em meshmonitor_config
            mm_cols = {row["name"] for row in conn.execute("PRAGMA table_info(meshmonitor_config)").fetchall()}
            if mm_cols and "publish_public_sites" not in mm_cols:
                conn.execute("ALTER TABLE meshmonitor_config ADD COLUMN publish_public_sites INTEGER NOT NULL DEFAULT 0")

            if auth_mode == "local":
                local_row = conn.execute("SELECT id FROM users WHERE username = 'local'").fetchone()
                if local_row is None:
                    any_user = conn.execute("SELECT id FROM users ORDER BY id ASC LIMIT 1").fetchone()
                    if any_user is None:
                        cur = conn.execute(
                            """
                            INSERT INTO users (id, username, email, display_name, password_hash, role, status, created_at, approved_at)
                            VALUES (1, 'local', '', 'Administrador Local', ?, 'admin', 'active', ?, ?)
                            """,
                            (LOCAL_PLACEHOLDER_PASSWORD_HASH, now, now),
                        )
                        local_id = int(cur.lastrowid)
                    else:
                        local_id = int(any_user["id"])
                else:
                    local_id = int(local_row["id"])
                self._migrate_null_owners_in_conn(conn, local_id)
            conn.commit()

    def pragmas(self) -> dict[str, Any]:
        with self._connect() as conn:
            jm = conn.execute("PRAGMA journal_mode").fetchone()[0]
            fk = conn.execute("PRAGMA foreign_keys").fetchone()[0]
            bt = conn.execute("PRAGMA busy_timeout").fetchone()[0]
        return {"journal_mode": str(jm).lower(), "foreign_keys": int(fk), "busy_timeout": int(bt)}

    # ------------------------------------------------------------ sites
    @staticmethod
    def _row_to_site(row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        d["is_home"] = bool(d["is_home"])
        d["is_public"] = bool(d.get("is_public", 0))
        return d

    def list_sites(self, q: str | None = None, group: str | None = None) -> list[dict[str, Any]]:
        sql = "SELECT * FROM sites WHERE 1=1"
        args: list[Any] = []
        if q:
            like = f"%{q.strip()}%"
            sql += " AND (name LIKE ? OR description LIKE ? OR group_name LIKE ?)"
            args.extend([like, like, like])
        if group:
            sql += " AND LOWER(group_name) = LOWER(?)"
            args.append(group.strip())
        sql += " ORDER BY is_home DESC, LOWER(name) ASC, id ASC"
        with self._connect() as conn:
            rows = conn.execute(sql, args).fetchall()
        return [self._row_to_site(r) for r in rows]

    def get_site(self, site_id: int) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM sites WHERE id = ?", (site_id,)).fetchone()
        return self._row_to_site(row) if row else None

    def get_site_by_name_ci(self, name: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM sites WHERE LOWER(name) = LOWER(?) LIMIT 1", (name.strip(),)).fetchone()
        return self._row_to_site(row) if row else None

    def create_site(self, data: dict[str, Any]) -> dict[str, Any]:
        now = _now_iso()
        is_home = 1 if data.get("is_home") else 0
        with self._connect() as conn:
            if is_home:
                conn.execute("UPDATE sites SET is_home = 0")
            cur = conn.execute(
                """
                INSERT INTO sites (
                    name, lat, lon, elevation_m, group_name, description, zoom,
                    is_home, owner_id, is_public, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    data["name"].strip(),
                    float(data["lat"]),
                    float(data["lon"]),
                    None if data.get("elevation_m") is None else float(data["elevation_m"]),
                    (data.get("group_name") or "").strip(),
                    (data.get("description") or "").strip(),
                    int(data.get("zoom", 15)),
                    is_home,
                    data.get("owner_id"),
                    1 if data.get("is_public") else 0,
                    now,
                    now,
                ),
            )
            site_id = int(cur.lastrowid)
            conn.commit()
            row = conn.execute("SELECT * FROM sites WHERE id = ?", (site_id,)).fetchone()
        return self._row_to_site(row)

    def update_site(
        self,
        site_id: int,
        data: dict[str, Any],
        *,
        mark_meshmonitor_manual: bool = True,
    ) -> dict[str, Any] | None:
        existing = self.get_site(site_id)
        if not existing:
            return None
        now = _now_iso()
        fields = {
            "name": data.get("name", existing["name"]).strip(),
            "lat": float(data.get("lat", existing["lat"])),
            "lon": float(data.get("lon", existing["lon"])),
            "elevation_m": (
                existing["elevation_m"]
                if "elevation_m" not in data
                else (None if data["elevation_m"] is None else float(data["elevation_m"]))
            ),
            "group_name": (data.get("group_name", existing["group_name"]) or "").strip(),
            "description": (data.get("description", existing["description"]) or "").strip(),
            "zoom": int(data.get("zoom", existing["zoom"])),
            "is_public": int(bool(existing["is_public"] if "is_public" not in data or data["is_public"] is None else data["is_public"])),
        }
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE sites
                SET name=?, lat=?, lon=?, elevation_m=?, group_name=?, description=?, zoom=?, is_public=?, updated_at=?
                WHERE id=?
                """,
                (
                    fields["name"], fields["lat"], fields["lon"], fields["elevation_m"],
                    fields["group_name"], fields["description"], fields["zoom"], fields["is_public"], now, site_id,
                ),
            )
            if mark_meshmonitor_manual:
                sets: list[str] = []
                if fields["name"] != existing["name"]:
                    sets.append("manual_name = 1")
                if abs(fields["lat"] - float(existing["lat"])) > 1e-7 or abs(fields["lon"] - float(existing["lon"])) > 1e-7:
                    sets.append("manual_position = 1")
                if fields["group_name"] != existing["group_name"]:
                    sets.append("manual_group = 1")
                if fields["description"] != existing["description"]:
                    sets.append("manual_description = 1")
                if "elevation_m" in data:
                    old_el = existing["elevation_m"]
                    new_el = fields["elevation_m"]
                    el_changed = (old_el is None) != (new_el is None) or (
                        old_el is not None and new_el is not None and abs(float(new_el) - float(old_el)) > 1e-4
                    )
                    if el_changed:
                        sets.append("manual_elevation = 1")
                if sets:
                    conn.execute(
                        f"UPDATE meshmonitor_links SET {', '.join(sets)} WHERE site_id = ?",
                        (site_id,),
                    )
            conn.commit()
            row = conn.execute("SELECT * FROM sites WHERE id = ?", (site_id,)).fetchone()
        return self._row_to_site(row) if row else None

    def delete_site(self, site_id: int) -> bool:
        with self._connect() as conn:
            conn.isolation_level = None
            conn.execute("BEGIN IMMEDIATE")
            try:
                conn.execute(
                    "UPDATE meshmonitor_links SET ignored = 1, site_id = NULL WHERE site_id = ?",
                    (site_id,),
                )
                cur = conn.execute("DELETE FROM sites WHERE id = ?", (site_id,))
                conn.execute("COMMIT")
                return cur.rowcount > 0
            except Exception:
                conn.execute("ROLLBACK")
                raise

    def set_home(self, site_id: int) -> dict[str, Any] | None:
        """Define exatamente 1 site como home em transação atômica única."""
        now = _now_iso()
        with self._connect() as conn:
            conn.isolation_level = None
            conn.execute("BEGIN IMMEDIATE")
            try:
                exists = conn.execute("SELECT id FROM sites WHERE id = ?", (site_id,)).fetchone()
                if not exists:
                    conn.execute("ROLLBACK")
                    return None
                conn.execute("UPDATE sites SET is_home = 0 WHERE is_home != 0")
                conn.execute("UPDATE sites SET is_home = 1, updated_at = ? WHERE id = ?", (now, site_id))
                conn.execute("COMMIT")
            except BaseException:
                conn.execute("ROLLBACK")
                raise
            row = conn.execute("SELECT * FROM sites WHERE id = ?", (site_id,)).fetchone()
        return self._row_to_site(row) if row else None

    # ------------------------------------------------------------ presets
    @staticmethod
    def _row_to_preset(row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        d["use_two_rays"] = bool(d["use_two_rays"])
        d["is_builtin"] = bool(d["is_builtin"])
        d["is_public"] = bool(d.get("is_public", 0))
        return d

    def list_presets(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM presets ORDER BY is_builtin DESC, id ASC").fetchall()
        return [self._row_to_preset(r) for r in rows]

    def get_preset(self, preset_id: int) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM presets WHERE id = ?", (preset_id,)).fetchone()
        return self._row_to_preset(row) if row else None

    def create_preset(self, data: dict[str, Any]) -> dict[str, Any]:
        now = _now_iso()
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO presets (
                    name, description, freq_mhz, tx_power_w, tx_line_loss_db,
                    tx_antenna_gain_dbi, rx_antenna_gain_dbi, rx_line_loss_db,
                    rx_sensitivity_dbm, reliability_pct, use_two_rays, antenna_type,
                    is_builtin, owner_id, is_public, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?, ?)
                """,
                (
                    data["name"].strip(),
                    (data.get("description") or "").strip(),
                    float(data["freq_mhz"]),
                    float(data["tx_power_w"]),
                    float(data.get("tx_line_loss_db", 0.5)),
                    float(data.get("tx_antenna_gain_dbi", 0.0)),
                    float(data.get("rx_antenna_gain_dbi", 0.0)),
                    float(data.get("rx_line_loss_db", 0.5)),
                    float(data["rx_sensitivity_dbm"]),
                    float(data.get("reliability_pct", 70.0)),
                    1 if data.get("use_two_rays") else 0,
                    str(data.get("antenna_type", "Omni")),
                    data.get("owner_id"),
                    1 if data.get("is_public") else 0,
                    now,
                    now,
                ),
            )
            pid = int(cur.lastrowid)
            conn.commit()
            row = conn.execute("SELECT * FROM presets WHERE id = ?", (pid,)).fetchone()
        return self._row_to_preset(row)

    def update_preset(self, preset_id: int, data: dict[str, Any]) -> dict[str, Any] | None:
        existing = self.get_preset(preset_id)
        if not existing:
            return None
        now = _now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE presets SET
                    name=?, description=?, freq_mhz=?, tx_power_w=?, tx_line_loss_db=?,
                    tx_antenna_gain_dbi=?, rx_antenna_gain_dbi=?, rx_line_loss_db=?,
                    rx_sensitivity_dbm=?, reliability_pct=?, use_two_rays=?, antenna_type=?,
                    is_public=?, updated_at=?
                WHERE id=?
                """,
                (
                    data.get("name", existing["name"]).strip(),
                    (data.get("description", existing["description"]) or "").strip(),
                    float(data.get("freq_mhz", existing["freq_mhz"])),
                    float(data.get("tx_power_w", existing["tx_power_w"])),
                    float(data.get("tx_line_loss_db", existing["tx_line_loss_db"])),
                    float(data.get("tx_antenna_gain_dbi", existing["tx_antenna_gain_dbi"])),
                    float(data.get("rx_antenna_gain_dbi", existing["rx_antenna_gain_dbi"])),
                    float(data.get("rx_line_loss_db", existing["rx_line_loss_db"])),
                    float(data.get("rx_sensitivity_dbm", existing["rx_sensitivity_dbm"])),
                    float(data.get("reliability_pct", existing["reliability_pct"])),
                    1 if data.get("use_two_rays", existing["use_two_rays"]) else 0,
                    str(data.get("antenna_type", existing["antenna_type"])),
                    int(bool(existing["is_public"] if "is_public" not in data or data["is_public"] is None else data["is_public"])),
                    now,
                    preset_id,
                ),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM presets WHERE id = ?", (preset_id,)).fetchone()
        return self._row_to_preset(row) if row else None

    def delete_preset(self, preset_id: int) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM presets WHERE id = ?", (preset_id,))
            conn.commit()
            return cur.rowcount > 0

    # ------------------------------------------------------------ links
    @staticmethod
    def _row_to_link(row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        d["params"] = json.loads(d.pop("params_json"))
        d["result"] = json.loads(d.pop("result_json"))
        d["is_public"] = bool(d.get("is_public", 0))
        return d

    def list_links(
        self,
        q: str | None = None,
        freq_min: float | None = None,
        freq_max: float | None = None,
    ) -> list[dict[str, Any]]:
        sql = "SELECT * FROM links WHERE 1=1"
        args: list[Any] = []
        if q:
            like = f"%{q.strip()}%"
            sql += " AND (name LIKE ? OR description LIKE ? OR tx_name LIKE ? OR rx_name LIKE ?)"
            args.extend([like, like, like, like])
        if freq_min is not None:
            sql += " AND freq_mhz >= ?"
            args.append(float(freq_min))
        if freq_max is not None:
            sql += " AND freq_mhz <= ?"
            args.append(float(freq_max))
        sql += " ORDER BY id DESC"
        with self._connect() as conn:
            rows = conn.execute(sql, args).fetchall()
        return [self._row_to_link(r) for r in rows]

    def get_link(self, link_id: int) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM links WHERE id = ?", (link_id,)).fetchone()
        return self._row_to_link(row) if row else None

    def create_link(self, data: dict[str, Any]) -> dict[str, Any]:
        now = _now_iso()
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO links (
                    name, description, tx_site_id, rx_site_id, tx_name, tx_lat, tx_lon,
                    tx_antenna_height_m, rx_name, rx_lat, rx_lon, rx_antenna_height_m,
                    freq_mhz, params_json, result_json, tx_antenna_id, rx_antenna_id, owner_id, is_public, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    data["name"].strip(),
                    (data.get("description") or "").strip(),
                    data.get("tx_site_id"),
                    data.get("rx_site_id"),
                    (data.get("tx_name") or "").strip(),
                    float(data["tx_lat"]),
                    float(data["tx_lon"]),
                    float(data.get("tx_antenna_height_m", 9.0)),
                    (data.get("rx_name") or "").strip(),
                    float(data["rx_lat"]),
                    float(data["rx_lon"]),
                    float(data.get("rx_antenna_height_m", 9.0)),
                    float(data["freq_mhz"]),
                    json.dumps(data["params"], ensure_ascii=False),
                    json.dumps(data["result"], ensure_ascii=False),
                    data.get("tx_antenna_id"),
                    data.get("rx_antenna_id"),
                    data.get("owner_id"),
                    1 if data.get("is_public") else 0,
                    now,
                    now,
                ),
            )
            lid = int(cur.lastrowid)
            conn.commit()
            row = conn.execute("SELECT * FROM links WHERE id = ?", (lid,)).fetchone()
        return self._row_to_link(row)

    def update_link(self, link_id: int, data: dict[str, Any]) -> dict[str, Any] | None:
        existing = self.get_link(link_id)
        if not existing:
            return None
        now = _now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE links SET
                    name=?, description=?, tx_site_id=?, rx_site_id=?, tx_name=?,
                    tx_lat=?, tx_lon=?, tx_antenna_height_m=?, rx_name=?, rx_lat=?,
                    rx_lon=?, rx_antenna_height_m=?, freq_mhz=?, params_json=?,
                    result_json=?, tx_antenna_id=?, rx_antenna_id=?, is_public=?, updated_at=?
                WHERE id=?
                """,
                (
                    data.get("name", existing["name"]).strip(),
                    (data.get("description", existing["description"]) or "").strip(),
                    data.get("tx_site_id", existing["tx_site_id"]),
                    data.get("rx_site_id", existing["rx_site_id"]),
                    (data.get("tx_name", existing["tx_name"]) or "").strip(),
                    float(data.get("tx_lat", existing["tx_lat"])),
                    float(data.get("tx_lon", existing["tx_lon"])),
                    float(data.get("tx_antenna_height_m", existing["tx_antenna_height_m"])),
                    (data.get("rx_name", existing["rx_name"]) or "").strip(),
                    float(data.get("rx_lat", existing["rx_lat"])),
                    float(data.get("rx_lon", existing["rx_lon"])),
                    float(data.get("rx_antenna_height_m", existing["rx_antenna_height_m"])),
                    float(data.get("freq_mhz", existing["freq_mhz"])),
                    json.dumps(data.get("params", existing["params"]), ensure_ascii=False),
                    json.dumps(data.get("result", existing["result"]), ensure_ascii=False),
                    data.get("tx_antenna_id", existing.get("tx_antenna_id")),
                    data.get("rx_antenna_id", existing.get("rx_antenna_id")),
                    int(bool(existing["is_public"] if "is_public" not in data or data["is_public"] is None else data["is_public"])),
                    now,
                    link_id,
                ),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM links WHERE id = ?", (link_id,)).fetchone()
        return self._row_to_link(row) if row else None

    def delete_link(self, link_id: int) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM links WHERE id = ?", (link_id,))
            conn.commit()
            return cur.rowcount > 0

    # ------------------------------------------------------------ coverages
    @staticmethod
    def _row_to_coverage(row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        d["params"] = json.loads(d.pop("params_json"))
        d["bounds"] = {
            "north": d["north"],
            "south": d["south"],
            "east": d["east"],
            "west": d["west"],
        }
        d["is_public"] = bool(d.get("is_public", 0))
        return d

    def list_coverages(
        self,
        q: str | None = None,
        min_freq_mhz: float | None = None,
        max_freq_mhz: float | None = None,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if q and q.strip():
            like = f"%{q.strip().lower()}%"
            clauses.append("(LOWER(name) LIKE ? OR LOWER(site_name) LIKE ?)")
            params.extend([like, like])
        if min_freq_mhz is not None:
            clauses.append("freq_mhz >= ?")
            params.append(float(min_freq_mhz))
        if max_freq_mhz is not None:
            clauses.append("freq_mhz <= ?")
            params.append(float(max_freq_mhz))
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._connect() as conn:
            rows = conn.execute(f"SELECT * FROM coverages {where} ORDER BY id DESC", params).fetchall()
        return [self._row_to_coverage(r) for r in rows]

    def get_coverage(self, coverage_id: int) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM coverages WHERE id = ?", (coverage_id,)).fetchone()
        return self._row_to_coverage(row) if row else None

    def create_coverage(self, data: dict[str, Any]) -> dict[str, Any]:
        now = _now_iso()
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO coverages (
                    name, description, site_id, site_name, lat, lon, antenna_height_m,
                    mobile_height_m, freq_mhz, resolution, max_range_km,
                    weak_threshold_dbm, strong_threshold_dbm, params_json,
                    north, south, east, west,
                    weak_area_km2, strong_area_km2, total_area_km2,
                    overlay_relpath, grid_relpath, kmz_relpath,
                    antenna_id, tilt_deg, owner_id, is_public,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    data["name"].strip(),
                    (data.get("description") or "").strip(),
                    data.get("site_id"),
                    (data.get("site_name") or "").strip(),
                    float(data["lat"]),
                    float(data["lon"]),
                    float(data.get("antenna_height_m", 12.0)),
                    float(data.get("mobile_height_m", 3.0)),
                    float(data["freq_mhz"]),
                    str(data["resolution"]),
                    float(data["max_range_km"]),
                    float(data["weak_threshold_dbm"]),
                    float(data["strong_threshold_dbm"]),
                    json.dumps(data["params"], ensure_ascii=False),
                    float(data["north"]),
                    float(data["south"]),
                    float(data["east"]),
                    float(data["west"]),
                    float(data["weak_area_km2"]),
                    float(data["strong_area_km2"]),
                    float(data["total_area_km2"]),
                    str(data["overlay_relpath"]),
                    str(data["grid_relpath"]),
                    str(data["kmz_relpath"]),
                    data.get("antenna_id"),
                    float(data.get("tilt_deg", 0.0)),
                    data.get("owner_id"),
                    1 if data.get("is_public") else 0,
                    now,
                    now,
                ),
            )
            cid = int(cur.lastrowid)
            conn.commit()
            row = conn.execute("SELECT * FROM coverages WHERE id = ?", (cid,)).fetchone()
        return self._row_to_coverage(row)

    def resolve_coverage_file(self, relpath: str) -> Path:
        """Resolve caminho relativo dentro de coverages_dir com guarda contra path traversal."""
        base = self.coverages_dir.resolve()
        candidate = (base / relpath).resolve()
        if not candidate.is_relative_to(base):
            raise ValueError("caminho fora da pasta de coberturas")
        return candidate

    def patch_coverage(
        self,
        coverage_id: int,
        name: str | None = None,
        description: str | None = None,
        is_public: bool | None = None,
    ) -> dict[str, Any] | None:
        existing = self.get_coverage(coverage_id)
        if not existing:
            return None
        new_name = name.strip() if name is not None else existing["name"]
        new_desc = description.strip() if description is not None else existing["description"]
        new_pub = int(existing["is_public"]) if is_public is None else int(bool(is_public))
        now = _now_iso()
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE coverages SET name = ?, description = ?, is_public = ?, updated_at = ? WHERE id = ?",
                (new_name, new_desc, new_pub, now, coverage_id),
            )
            conn.commit()
            if cur.rowcount <= 0:
                return None
            row = conn.execute("SELECT * FROM coverages WHERE id = ?", (coverage_id,)).fetchone()
        return self._row_to_coverage(row) if row else None

    def replace_coverage(self, coverage_id: int, data: dict[str, Any]) -> tuple[dict[str, Any], str] | None:
        """Atualiza cobertura in-place preservando id e created_at; retorna (updated, old_overlay_relpath) (P1)."""
        existing = self.get_coverage(coverage_id)
        if not existing:
            return None
        old_overlay_rel = existing["overlay_relpath"]
        now = _now_iso()
        with self._connect() as conn:
            cur = conn.execute(
                """
                UPDATE coverages SET
                    name = ?, description = ?, site_id = ?, site_name = ?,
                    lat = ?, lon = ?, antenna_height_m = ?, mobile_height_m = ?,
                    freq_mhz = ?, resolution = ?, max_range_km = ?,
                    weak_threshold_dbm = ?, strong_threshold_dbm = ?, params_json = ?,
                    north = ?, south = ?, east = ?, west = ?,
                    weak_area_km2 = ?, strong_area_km2 = ?, total_area_km2 = ?,
                    overlay_relpath = ?, grid_relpath = ?, kmz_relpath = ?,
                    antenna_id = ?, tilt_deg = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    data["name"].strip(),
                    (data.get("description") or "").strip(),
                    data.get("site_id"),
                    (data.get("site_name") or "").strip(),
                    float(data["lat"]),
                    float(data["lon"]),
                    float(data.get("antenna_height_m", 12.0)),
                    float(data.get("mobile_height_m", 3.0)),
                    float(data["freq_mhz"]),
                    str(data["resolution"]),
                    float(data["max_range_km"]),
                    float(data["weak_threshold_dbm"]),
                    float(data["strong_threshold_dbm"]),
                    json.dumps(data["params"], ensure_ascii=False),
                    float(data["north"]),
                    float(data["south"]),
                    float(data["east"]),
                    float(data["west"]),
                    float(data["weak_area_km2"]),
                    float(data["strong_area_km2"]),
                    float(data["total_area_km2"]),
                    str(data["overlay_relpath"]),
                    str(data["grid_relpath"]),
                    str(data["kmz_relpath"]),
                    data.get("antenna_id"),
                    float(data.get("tilt_deg", 0.0)),
                    now,
                    coverage_id,
                ),
            )
            conn.commit()
            if cur.rowcount <= 0:
                return None
            row = conn.execute("SELECT * FROM coverages WHERE id = ?", (coverage_id,)).fetchone()
        if not row:
            return None
        return self._row_to_coverage(row), old_overlay_rel

    def delete_coverage(self, coverage_id: int) -> bool:
        cov = self.get_coverage(coverage_id)
        if not cov:
            return False
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM coverages WHERE id = ?", (coverage_id,))
            conn.commit()
            deleted = cur.rowcount > 0
        if deleted:
            # remove pasta da cobertura com proteção contra path traversal
            base = self.coverages_dir.resolve()
            rel = Path(cov["overlay_relpath"])
            folder = (base / rel.parent).resolve()
            if folder != base and folder.is_relative_to(base) and folder.exists():
                shutil.rmtree(folder, ignore_errors=True)
        return deleted

    # ------------------------------------------------------------ combined_coverages (Marco 4)
    @staticmethod
    def _row_to_combined(row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        d["coverage_ids"] = json.loads(d.pop("coverage_ids_json"))
        d["sources"] = json.loads(d.pop("sources_snapshot_json"))
        d["warnings"] = json.loads(d.pop("warnings_json"))
        d["bounds"] = {
            "north": d["north"],
            "south": d["south"],
            "east": d["east"],
            "west": d["west"],
        }
        d["is_public"] = bool(d.get("is_public", 0))
        return d

    def list_combined_coverages(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM combined_coverages ORDER BY id DESC").fetchall()
        return [self._row_to_combined(r) for r in rows]

    def get_combined_coverage(self, combined_id: int) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM combined_coverages WHERE id = ?", (combined_id,)).fetchone()
        return self._row_to_combined(row) if row else None

    def create_combined_coverage(self, data: dict[str, Any]) -> dict[str, Any]:
        now = _now_iso()
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO combined_coverages (
                    name, mode, coverage_ids_json, sources_snapshot_json,
                    north, south, east, west,
                    area_weak_km2, area_strong_km2, area_total_km2,
                    area_overlap_2plus_km2, individual_max_total_km2, gain_km2,
                    warnings_json, weak_color, strong_color, opacity,
                    grid_relpath, owner_id, is_public, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    data["name"].strip(),
                    str(data.get("mode", "best_signal")),
                    json.dumps(data["coverage_ids"], ensure_ascii=False),
                    json.dumps(data["sources"], ensure_ascii=False),
                    float(data["north"]),
                    float(data["south"]),
                    float(data["east"]),
                    float(data["west"]),
                    float(data["area_weak_km2"]),
                    float(data["area_strong_km2"]),
                    float(data["area_total_km2"]),
                    float(data["area_overlap_2plus_km2"]),
                    float(data["individual_max_total_km2"]),
                    float(data["gain_km2"]),
                    json.dumps(data.get("warnings", []), ensure_ascii=False),
                    str(data.get("weak_color", "#ffff00")),
                    str(data.get("strong_color", "#00ff00")),
                    float(data.get("opacity", 0.55)),
                    str(data["grid_relpath"]),
                    data.get("owner_id"),
                    1 if data.get("is_public") else 0,
                    now,
                ),
            )
            cid = int(cur.lastrowid)
            conn.commit()
            row = conn.execute("SELECT * FROM combined_coverages WHERE id = ?", (cid,)).fetchone()
        return self._row_to_combined(row)

    def resolve_combined_file(self, relpath: str) -> Path:
        """Resolve caminho relativo dentro de combined_dir com guarda contra path traversal (C5)."""
        base = self.combined_dir.resolve()
        candidate = (base / relpath).resolve()
        if not candidate.is_relative_to(base):
            raise ValueError("caminho fora da pasta de coberturas combinadas")
        return candidate

    def patch_combined_coverage(
        self,
        combined_id: int,
        name: str | None = None,
        mode: str | None = None,
        is_public: bool | None = None,
    ) -> dict[str, Any] | None:
        existing = self.get_combined_coverage(combined_id)
        if not existing:
            return None
        new_name = name.strip() if name is not None else existing["name"]
        new_mode = mode if mode is not None else existing["mode"]
        new_pub = int(existing["is_public"]) if is_public is None else int(bool(is_public))
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE combined_coverages SET name = ?, mode = ?, is_public = ? WHERE id = ?",
                (new_name, new_mode, new_pub, combined_id),
            )
            conn.commit()
            if cur.rowcount <= 0:
                return None
            row = conn.execute("SELECT * FROM combined_coverages WHERE id = ?", (combined_id,)).fetchone()
        return self._row_to_combined(row) if row else None

    def replace_combined_coverage(self, combined_id: int, data: dict[str, Any]) -> tuple[dict[str, Any], str] | None:
        """Atualiza combinação in-place preservando id e created_at; retorna (updated, old_grid_relpath) (P1)."""
        existing = self.get_combined_coverage(combined_id)
        if not existing:
            return None
        old_grid_rel = existing["grid_relpath"]
        with self._connect() as conn:
            cur = conn.execute(
                """
                UPDATE combined_coverages SET
                    name = ?, mode = ?, coverage_ids_json = ?, sources_snapshot_json = ?,
                    north = ?, south = ?, east = ?, west = ?,
                    area_weak_km2 = ?, area_strong_km2 = ?, area_total_km2 = ?,
                    area_overlap_2plus_km2 = ?, individual_max_total_km2 = ?, gain_km2 = ?,
                    warnings_json = ?, weak_color = ?, strong_color = ?, opacity = ?,
                    grid_relpath = ?, is_public = ?
                WHERE id = ?
                """,
                (
                    data["name"].strip(),
                    str(data.get("mode", existing["mode"])),
                    json.dumps(data["coverage_ids"], ensure_ascii=False),
                    json.dumps(data["sources"], ensure_ascii=False),
                    float(data["north"]),
                    float(data["south"]),
                    float(data["east"]),
                    float(data["west"]),
                    float(data["area_weak_km2"]),
                    float(data["area_strong_km2"]),
                    float(data["area_total_km2"]),
                    float(data["area_overlap_2plus_km2"]),
                    float(data["individual_max_total_km2"]),
                    float(data["gain_km2"]),
                    json.dumps(data.get("warnings", []), ensure_ascii=False),
                    str(data.get("weak_color", existing["weak_color"])),
                    str(data.get("strong_color", existing["strong_color"])),
                    float(data.get("opacity", existing["opacity"])),
                    str(data["grid_relpath"]),
                    int(bool(existing["is_public"] if "is_public" not in data or data["is_public"] is None else data["is_public"])),
                    combined_id,
                ),
            )
            conn.commit()
            if cur.rowcount <= 0:
                return None
            row = conn.execute("SELECT * FROM combined_coverages WHERE id = ?", (combined_id,)).fetchone()
        if not row:
            return None
        return self._row_to_combined(row), old_grid_rel

    def delete_combined_coverage(self, combined_id: int) -> bool:
        comb = self.get_combined_coverage(combined_id)
        if not comb:
            return False
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM combined_coverages WHERE id = ?", (combined_id,))
            conn.commit()
            deleted = cur.rowcount > 0
        if deleted:
            base = self.combined_dir.resolve()
            rel = Path(comb["grid_relpath"])
            folder = (base / rel.parent).resolve()
            if folder != base and folder.is_relative_to(base) and folder.exists():
                shutil.rmtree(folder, ignore_errors=True)
        return deleted

    # ------------------------------------------------------------ antennas (Marco 5 — A5)
    @staticmethod
    def _row_to_antenna(row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        d["h_atten_db"] = json.loads(d.pop("h_atten_json"))
        v_raw = d.pop("v_atten_json")
        d["v_atten_db"] = json.loads(v_raw) if v_raw is not None else None
        d["warnings"] = json.loads(d.pop("warnings_json"))
        return d

    def list_antennas(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM antennas ORDER BY id DESC").fetchall()
        return [self._row_to_antenna(r) for r in rows]

    def get_antenna(self, antenna_id: int) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM antennas WHERE id = ?", (antenna_id,)).fetchone()
        return self._row_to_antenna(row) if row else None

    def create_antenna(self, data: dict[str, Any]) -> dict[str, Any]:
        now = _now_iso()
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO antennas (
                    name, description, source_format, nominal_gain_dbi,
                    h_atten_json, v_atten_json,
                    hpbw_h_deg, hpbw_v_deg, front_to_back_db, max_atten_db,
                    warnings_json, original_filename, owner_id, is_public, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    data["name"].strip(),
                    (data.get("description") or "").strip(),
                    str(data["source_format"]),
                    float(data.get("nominal_gain_dbi", 0.0)),
                    json.dumps(data["h_atten_db"]),
                    json.dumps(data["v_atten_db"]) if data.get("v_atten_db") is not None else None,
                    float(data["hpbw_h_deg"]),
                    float(data["hpbw_v_deg"]) if data.get("hpbw_v_deg") is not None else None,
                    float(data["front_to_back_db"]),
                    float(data["max_atten_db"]),
                    json.dumps(data.get("warnings", []), ensure_ascii=False),
                    str(data.get("original_filename", "")),
                    data.get("owner_id"),
                    1 if data.get("is_public") else 0,
                    now,
                ),
            )
            aid = int(cur.lastrowid)
            conn.commit()
            row = conn.execute("SELECT * FROM antennas WHERE id = ?", (aid,)).fetchone()
        return self._row_to_antenna(row)

    def update_antenna(self, antenna_id: int, patch: dict[str, Any]) -> dict[str, Any] | None:
        existing = self.get_antenna(antenna_id)
        if not existing:
            return None
        name = (patch["name"].strip() if "name" in patch and patch["name"] is not None else existing["name"])
        description = (
            patch["description"].strip()
            if "description" in patch and patch["description"] is not None
            else existing["description"]
        )
        nominal_gain_dbi = (
            float(patch["nominal_gain_dbi"])
            if "nominal_gain_dbi" in patch and patch["nominal_gain_dbi"] is not None
            else existing["nominal_gain_dbi"]
        )
        is_public = (
            int(bool(patch["is_public"]))
            if "is_public" in patch and patch["is_public"] is not None
            else int(existing["is_public"])
        )
        with self._connect() as conn:
            conn.execute(
                "UPDATE antennas SET name = ?, description = ?, nominal_gain_dbi = ?, is_public = ? WHERE id = ?",
                (name, description, nominal_gain_dbi, is_public, antenna_id),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM antennas WHERE id = ?", (antenna_id,)).fetchone()
        return self._row_to_antenna(row) if row else None

    def delete_antenna(self, antenna_id: int) -> bool:
        """Remove antena de forma transacional, zerando FKs em coverages e links (A5)."""
        with self._connect() as conn:
            conn.execute("UPDATE coverages SET antenna_id = NULL WHERE antenna_id = ?", (antenna_id,))
            conn.execute("UPDATE links SET tx_antenna_id = NULL WHERE tx_antenna_id = ?", (antenna_id,))
            conn.execute("UPDATE links SET rx_antenna_id = NULL WHERE rx_antenna_id = ?", (antenna_id,))
            cur = conn.execute("DELETE FROM antennas WHERE id = ?", (antenna_id,))
            conn.commit()
            return cur.rowcount > 0

    # ------------------------------------------------------------ MeshMonitor (Marco 8)
    @staticmethod
    def _default_meshmonitor_config() -> dict[str, Any]:
        return {
            "base_url": "http://127.0.0.1:3001",
            "source_id": "default",
            "active_only": True,
            "since_days": 7,
            "min_precision_bits": 0,
            "skip_mobile": False,
            "skip_ignored": True,
            "skip_hidden": True,
            "skip_meshcore": True,
            "group_mode": "single",
            "sync_interval_min": 0,
            "timeout_s": 10.0,
            "publish_public_sites": False,
            "updated_at": None,
        }

    def get_meshmonitor_config(self) -> dict[str, Any]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM meshmonitor_config WHERE id = 1").fetchone()
        if not row:
            return self._default_meshmonitor_config()
        return {
            "base_url": row["base_url"],
            "source_id": row["source_id"],
            "active_only": bool(row["active_only"]),
            "since_days": int(row["since_days"]),
            "min_precision_bits": int(row["min_precision_bits"]),
            "skip_mobile": bool(row["skip_mobile"]),
            "skip_ignored": bool(row["skip_ignored"]),
            "skip_hidden": bool(row["skip_hidden"]),
            "skip_meshcore": bool(row["skip_meshcore"]),
            "group_mode": row["group_mode"],
            "sync_interval_min": int(row["sync_interval_min"]),
            "timeout_s": float(row["timeout_s"]),
            "publish_public_sites": bool(row["publish_public_sites"]) if "publish_public_sites" in row.keys() else False,
            "updated_at": row["updated_at"],
        }

    def save_meshmonitor_config(self, cfg: dict[str, Any]) -> dict[str, Any]:
        now = _now_iso()
        cur = self.get_meshmonitor_config()
        merged = {**cur, **cfg}
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO meshmonitor_config (
                    id, base_url, source_id, active_only, since_days, min_precision_bits,
                    skip_mobile, skip_ignored, skip_hidden, skip_meshcore,
                    group_mode, sync_interval_min, timeout_s, publish_public_sites, updated_at
                ) VALUES (1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    base_url=excluded.base_url,
                    source_id=excluded.source_id,
                    active_only=excluded.active_only,
                    since_days=excluded.since_days,
                    min_precision_bits=excluded.min_precision_bits,
                    skip_mobile=excluded.skip_mobile,
                    skip_ignored=excluded.skip_ignored,
                    skip_hidden=excluded.skip_hidden,
                    skip_meshcore=excluded.skip_meshcore,
                    group_mode=excluded.group_mode,
                    sync_interval_min=excluded.sync_interval_min,
                    timeout_s=excluded.timeout_s,
                    publish_public_sites=excluded.publish_public_sites,
                    updated_at=excluded.updated_at
                """,
                (
                    str(merged["base_url"]).rstrip("/"),
                    str(merged["source_id"]),
                    1 if merged["active_only"] else 0,
                    int(merged["since_days"]),
                    int(merged["min_precision_bits"]),
                    1 if merged["skip_mobile"] else 0,
                    1 if merged["skip_ignored"] else 0,
                    1 if merged["skip_hidden"] else 0,
                    1 if merged["skip_meshcore"] else 0,
                    str(merged["group_mode"]),
                    int(merged["sync_interval_min"]),
                    float(merged["timeout_s"]),
                    1 if merged.get("publish_public_sites") else 0,
                    now,
                ),
            )
            conn.commit()
        return self.get_meshmonitor_config()

    def get_meshmonitor_status(self) -> dict[str, Any]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM meshmonitor_status WHERE id = 1").fetchone()
        if not row:
            return {
                "last_run_at": None,
                "last_run_kind": None,
                "last_result": None,
                "last_error": None,
                "last_counts": None,
            }
        return {
            "last_run_at": row["last_run_at"],
            "last_run_kind": row["last_run_kind"],
            "last_result": row["last_result"],
            "last_error": row["last_error"],
            "last_counts": json.loads(row["last_counts_json"]) if row["last_counts_json"] else None,
        }

    def save_meshmonitor_status(
        self,
        *,
        kind: str,
        result: str,
        error: str | None = None,
        counts: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        now = _now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO meshmonitor_status (id, last_run_at, last_run_kind, last_result, last_error, last_counts_json)
                VALUES (1, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    last_run_at=excluded.last_run_at,
                    last_run_kind=excluded.last_run_kind,
                    last_result=excluded.last_result,
                    last_error=excluded.last_error,
                    last_counts_json=excluded.last_counts_json
                """,
                (
                    now,
                    kind,
                    result,
                    error,
                    json.dumps(counts, ensure_ascii=False) if counts is not None else None,
                ),
            )
            conn.commit()
        return self.get_meshmonitor_status()

    @staticmethod
    def _row_to_mm_link(row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        for k in ("manual_name", "manual_position", "manual_elevation", "manual_group", "manual_description", "ignored"):
            d[k] = bool(d[k])
        return d

    def list_meshmonitor_links(self, source_id: str | None = None) -> list[dict[str, Any]]:
        with self._connect() as conn:
            if source_id is not None:
                rows = conn.execute(
                    "SELECT * FROM meshmonitor_links WHERE source_id = ? ORDER BY node_id",
                    (source_id,),
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM meshmonitor_links ORDER BY source_id, node_id").fetchall()
        return [self._row_to_mm_link(r) for r in rows]

    def get_meshmonitor_link(self, source_id: str, node_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM meshmonitor_links WHERE source_id = ? AND node_id = ?",
                (source_id, node_id),
            ).fetchone()
        return self._row_to_mm_link(row) if row else None

    def get_meshmonitor_link_by_site(self, site_id: int) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM meshmonitor_links WHERE site_id = ?",
                (site_id,),
            ).fetchone()
        return self._row_to_mm_link(row) if row else None

    def list_meshmonitor_force_include(self, source_id: str | None = None) -> list[dict[str, Any]]:
        with self._connect() as conn:
            if source_id is not None:
                rows = conn.execute(
                    """
                    SELECT source_id, node_id, created_at
                    FROM meshmonitor_force_include
                    WHERE source_id = ?
                    ORDER BY node_id
                    """,
                    (source_id,),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT source_id, node_id, created_at
                    FROM meshmonitor_force_include
                    ORDER BY source_id, node_id
                    """
                ).fetchall()
        return [dict(r) for r in rows]

    def add_meshmonitor_force_include(self, source_id: str, node_id: str) -> dict[str, Any]:
        now = _now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO meshmonitor_force_include (source_id, node_id, created_at)
                VALUES (?, ?, ?)
                ON CONFLICT(source_id, node_id) DO NOTHING
                """,
                (source_id, node_id, now),
            )
            conn.commit()
            row = conn.execute(
                """
                SELECT source_id, node_id, created_at
                FROM meshmonitor_force_include
                WHERE source_id = ? AND node_id = ?
                """,
                (source_id, node_id),
            ).fetchone()
        return dict(row)

    def remove_meshmonitor_force_include(self, source_id: str, node_id: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute(
                "DELETE FROM meshmonitor_force_include WHERE source_id = ? AND node_id = ?",
                (source_id, node_id),
            )
            conn.commit()
            return cur.rowcount > 0

    def list_meshmonitor_ignored(self, source_id: str | None = None) -> list[dict[str, Any]]:
        with self._connect() as conn:
            if source_id is not None:
                rows = conn.execute(
                    "SELECT * FROM meshmonitor_links WHERE ignored = 1 AND source_id = ? ORDER BY node_id",
                    (source_id,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM meshmonitor_links WHERE ignored = 1 ORDER BY source_id, node_id"
                ).fetchall()
        return [self._row_to_mm_link(r) for r in rows]

    def unignore_meshmonitor_link(self, source_id: str, node_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE meshmonitor_links SET ignored = 0 WHERE source_id = ? AND node_id = ?",
                (source_id, node_id),
            )
            conn.commit()
            if cur.rowcount == 0:
                return None
            row = conn.execute(
                "SELECT * FROM meshmonitor_links WHERE source_id = ? AND node_id = ?",
                (source_id, node_id),
            ).fetchone()
        return self._row_to_mm_link(row) if row else None

    def reset_manual_meshmonitor_link(
        self,
        source_id: str,
        node_id: str,
        fields: list[str] | None = None,
    ) -> dict[str, Any] | None:
        allowed = {
            "name": "manual_name",
            "position": "manual_position",
            "elevation": "manual_elevation",
            "group": "manual_group",
            "description": "manual_description",
        }
        target_cols = (
            list(allowed.values())
            if not fields
            else [allowed[f] for f in fields if f in allowed]
        )
        if not target_cols:
            return self.get_meshmonitor_link(source_id, node_id)
        set_sql = ", ".join(f"{col} = 0" for col in target_cols)
        with self._connect() as conn:
            cur = conn.execute(
                f"UPDATE meshmonitor_links SET {set_sql} WHERE source_id = ? AND node_id = ?",
                (source_id, node_id),
            )
            conn.commit()
            if cur.rowcount == 0:
                return None
            row = conn.execute(
                "SELECT * FROM meshmonitor_links WHERE source_id = ? AND node_id = ?",
                (source_id, node_id),
            ).fetchone()
        return self._row_to_mm_link(row) if row else None

    def apply_meshmonitor_plan(
        self,
        source_id: str,
        operations: list[dict[str, Any]],
        *,
        owner_id: int | None = None,
        publish_public_sites: bool = False,
    ) -> dict[str, int]:
        """Aplica operações planejadas em transação única BEGIN IMMEDIATE sem I/O externo (R3)."""
        now = _now_iso()
        applied = {"created": 0, "updated": 0, "touched_links": 0}
        with self._connect() as conn:
            conn.isolation_level = None
            conn.execute("BEGIN IMMEDIATE")
            try:
                for op in operations:
                    kind = op["op"]
                    if kind == "create":
                        cur = conn.execute(
                            """
                            INSERT INTO sites (
                                name, lat, lon, elevation_m, group_name, description, zoom, is_home, owner_id, is_public, created_at, updated_at
                            ) VALUES (?, ?, ?, ?, ?, ?, 15, 0, ?, ?, ?, ?)
                            """,
                            (
                                op["name"],
                                float(op["lat"]),
                                float(op["lon"]),
                                op["elevation_m"],
                                op["group_name"],
                                op["description"],
                                owner_id,
                                1 if publish_public_sites else 0,
                                now,
                                now,
                            ),
                        )
                        site_id = int(cur.lastrowid)
                        conn.execute(
                            """
                            INSERT INTO meshmonitor_links (
                                source_id, node_id, node_num, site_id,
                                last_synced_name, last_synced_lat, last_synced_lon, last_synced_elevation,
                                last_synced_group, last_synced_description,
                                last_heard, last_synced_at, raw_role, raw_hw_model,
                                manual_name, manual_position, manual_elevation, manual_group, manual_description,
                                ignored, created_at
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 0, 0, 0, 0, 0, ?)
                            ON CONFLICT(source_id, node_id) DO UPDATE SET
                                node_num=excluded.node_num,
                                site_id=excluded.site_id,
                                last_synced_name=excluded.last_synced_name,
                                last_synced_lat=excluded.last_synced_lat,
                                last_synced_lon=excluded.last_synced_lon,
                                last_synced_elevation=excluded.last_synced_elevation,
                                last_synced_group=excluded.last_synced_group,
                                last_synced_description=excluded.last_synced_description,
                                last_heard=excluded.last_heard,
                                last_synced_at=excluded.last_synced_at,
                                raw_role=excluded.raw_role,
                                raw_hw_model=excluded.raw_hw_model,
                                manual_name=0,
                                manual_position=0,
                                manual_elevation=0,
                                manual_group=0,
                                manual_description=0,
                                ignored=0
                            """,
                            (
                                source_id,
                                op["node_id"],
                                op.get("node_num"),
                                site_id,
                                op["name"],
                                float(op["lat"]),
                                float(op["lon"]),
                                op["elevation_m"],
                                op["group_name"],
                                op["description"],
                                op.get("last_heard"),
                                now,
                                op.get("raw_role"),
                                op.get("raw_hw_model"),
                                now,
                            ),
                        )
                        applied["created"] += 1
                    elif kind == "update":
                        site_id = int(op["site_id"])
                        if op.get("site_changed"):
                            conn.execute(
                                """
                                UPDATE sites
                                SET name=?, lat=?, lon=?, elevation_m=?, group_name=?, description=?, updated_at=?
                                WHERE id=?
                                """,
                                (
                                    op["name"],
                                    float(op["lat"]),
                                    float(op["lon"]),
                                    op["elevation_m"],
                                    op["group_name"],
                                    op["description"],
                                    now,
                                    site_id,
                                ),
                            )
                            applied["updated"] += 1
                        conn.execute(
                            """
                            UPDATE meshmonitor_links
                            SET node_num=?,
                                last_synced_name=?,
                                last_synced_lat=?,
                                last_synced_lon=?,
                                last_synced_elevation=?,
                                last_synced_group=?,
                                last_synced_description=?,
                                last_heard=?,
                                last_synced_at=?,
                                raw_role=?,
                                raw_hw_model=?,
                                manual_name=?,
                                manual_position=?,
                                manual_elevation=?,
                                manual_group=?,
                                manual_description=?
                            WHERE source_id=? AND node_id=?
                            """,
                            (
                                op.get("node_num"),
                                op["last_synced_name"],
                                float(op["last_synced_lat"]),
                                float(op["last_synced_lon"]),
                                op["last_synced_elevation"],
                                op["last_synced_group"],
                                op["last_synced_description"],
                                op.get("last_heard"),
                                now,
                                op.get("raw_role"),
                                op.get("raw_hw_model"),
                                1 if op["manual_name"] else 0,
                                1 if op["manual_position"] else 0,
                                1 if op["manual_elevation"] else 0,
                                1 if op["manual_group"] else 0,
                                1 if op["manual_description"] else 0,
                                source_id,
                                op["node_id"],
                            ),
                        )
                        applied["touched_links"] += 1
                conn.execute("COMMIT")
                return applied
            except Exception:
                conn.execute("ROLLBACK")
                raise

    # ------------------------------------------------------------ A3: Invariante is_public
    def find_public_combined_referencing_coverage(self, coverage_id: int) -> list[int]:
        """Retorna IDs ordenados de combined_coverages públicas que referenciam coverage_id (A3)."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, coverage_ids_json FROM combined_coverages WHERE is_public = 1 ORDER BY id ASC"
            ).fetchall()
        out: list[int] = []
        target = int(coverage_id)
        for r in rows:
            try:
                ids = [int(x) for x in json.loads(r["coverage_ids_json"] or "[]")]
            except (ValueError, TypeError):
                ids = []
            if target in ids:
                out.append(int(r["id"]))
        return out

    # ------------------------------------------------------------ Fase 3: Users, Sessions, Reset, Audit
    @staticmethod
    def _row_to_user(row: sqlite3.Row) -> dict[str, Any]:
        return dict(row)

    def needs_bootstrap(self) -> bool:
        """True se não há usuários, ou se o único usuário é o placeholder do modo local."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, username, password_hash, role FROM users ORDER BY id ASC"
            ).fetchall()
        if len(rows) == 0:
            return True
        if len(rows) == 1:
            row = rows[0]
            return (
                int(row["id"]) == 1
                and row["username"] == "local"
                and row["password_hash"] == LOCAL_PLACEHOLDER_PASSWORD_HASH
                and row["role"] == "admin"
            )
        return False

    def count_users(self) -> int:
        with self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS n FROM users").fetchone()
        return int(row["n"]) if row else 0

    def count_user_resources(self, user_id: int, resource: str) -> int:
        table_map = {
            "sites": "sites",
            "links": "links",
            "coverages": "coverages",
            "combined": "combined_coverages",
            "antennas": "antennas",
        }
        table = table_map.get(resource)
        if not table:
            raise ValueError(f"recurso desconhecido para cota: {resource!r}")
        with self._connect() as conn:
            row = conn.execute(
                f"SELECT COUNT(*) AS c FROM {table} WHERE owner_id = ?",
                (int(user_id),),
            ).fetchone()
            return int(row["c"]) if row else 0

    def count_pending_users(self) -> int:
        with self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS n FROM users WHERE status = 'pending'").fetchone()
        return int(row["n"]) if row else 0

    def count_active_admins(self) -> int:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS n FROM users WHERE role = 'admin' AND status = 'active'"
            ).fetchone()
        return int(row["n"]) if row else 0

    def get_user_by_id(self, user_id: int) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM users WHERE id = ?", (int(user_id),)).fetchone()
        return self._row_to_user(row) if row else None

    def get_user_by_username(self, username: str) -> dict[str, Any] | None:
        norm = (username or "").strip().lower()
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM users WHERE username = ? COLLATE NOCASE", (norm,)).fetchone()
        return self._row_to_user(row) if row else None

    def list_users(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM users ORDER BY id ASC").fetchall()
        return [self._row_to_user(r) for r in rows]

    def bootstrap_admin(
        self,
        *,
        username: str,
        password_hash: str,
        display_name: str = "",
        email: str = "",
    ) -> dict[str, Any]:
        """Cria o 1º admin e migra owner_id IS NULL dentro de BEGIN IMMEDIATE (evita race — M9-2)."""
        now = _now_iso()
        norm = username.strip().lower()
        with self._connect() as conn:
            conn.isolation_level = None
            conn.execute("BEGIN IMMEDIATE")
            try:
                rows = conn.execute(
                    "SELECT id, username, password_hash, role FROM users ORDER BY id ASC"
                ).fetchall()
                cnt = len(rows)
                placeholder = (
                    cnt == 1
                    and int(rows[0]["id"]) == 1
                    and rows[0]["username"] == "local"
                    and rows[0]["password_hash"] == LOCAL_PLACEHOLDER_PASSWORD_HASH
                    and rows[0]["role"] == "admin"
                )
                if cnt == 0:
                    cur = conn.execute(
                        """
                        INSERT INTO users (
                            username, email, display_name, password_hash, role, status,
                            created_at, approved_at
                        ) VALUES (?, ?, ?, ?, 'admin', 'active', ?, ?)
                        """,
                        (norm, email.strip(), display_name.strip() or norm, password_hash, now, now),
                    )
                    admin_id = int(cur.lastrowid)
                    self._migrate_null_owners_in_conn(conn, admin_id)
                elif placeholder:
                    # Promove o placeholder local in-place, preservando id=1, home_site_id e owner_id=1.
                    conn.execute(
                        """
                        UPDATE users
                        SET username = ?, email = ?, display_name = ?, password_hash = ?,
                            role = 'admin', status = 'active', approved_at = ?
                        WHERE id = 1
                        """,
                        (norm, email.strip(), display_name.strip() or norm, password_hash, now),
                    )
                    conn.execute("DELETE FROM sessions WHERE user_id = 1")
                    self._migrate_null_owners_in_conn(conn, 1)
                    admin_id = 1
                else:
                    raise BootstrapAlreadyDoneError("Já existe administrador cadastrado.")
                conn.execute("COMMIT")
            except BaseException:
                conn.execute("ROLLBACK")
                raise
            row = conn.execute("SELECT * FROM users WHERE id = ?", (admin_id,)).fetchone()
        return self._row_to_user(row)

    def create_user(
        self,
        *,
        username: str,
        password_hash: str,
        display_name: str = "",
        email: str = "",
        role: str = "user",
        status: str = "pending",
    ) -> dict[str, Any]:
        now = _now_iso()
        norm = username.strip().lower()
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO users (
                    username, email, display_name, password_hash, role, status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (norm, email.strip(), display_name.strip() or norm, password_hash, role, status, now),
            )
            uid = int(cur.lastrowid)
            conn.commit()
            row = conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
        return self._row_to_user(row)

    def update_user_status(
        self,
        user_id: int,
        status: str,
        *,
        approved_by: int | None = None,
    ) -> dict[str, Any] | None:
        now = _now_iso()
        with self._connect() as conn:
            if status == "active" and approved_by is not None:
                cur = conn.execute(
                    "UPDATE users SET status = ?, approved_at = COALESCE(approved_at, ?), approved_by = COALESCE(approved_by, ?) WHERE id = ?",
                    (status, now, approved_by, int(user_id)),
                )
            else:
                cur = conn.execute("UPDATE users SET status = ? WHERE id = ?", (status, int(user_id)))
            conn.commit()
            if cur.rowcount <= 0:
                return None
            row = conn.execute("SELECT * FROM users WHERE id = ?", (int(user_id),)).fetchone()
        return self._row_to_user(row) if row else None

    def update_user_role(self, user_id: int, role: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            cur = conn.execute("UPDATE users SET role = ? WHERE id = ?", (role, int(user_id)))
            conn.commit()
            if cur.rowcount <= 0:
                return None
            row = conn.execute("SELECT * FROM users WHERE id = ?", (int(user_id),)).fetchone()
        return self._row_to_user(row) if row else None

    def update_user_password(self, user_id: int, new_password_hash: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE users SET password_hash = ? WHERE id = ?",
                (new_password_hash, int(user_id)),
            )
            conn.commit()
        return cur.rowcount > 0

    def update_user_last_login(self, user_id: int) -> None:
        with self._connect() as conn:
            conn.execute("UPDATE users SET last_login_at = ? WHERE id = ?", (_now_iso(), int(user_id)))
            conn.commit()

    def set_user_home_site(self, user_id: int, site_id: int | None) -> bool:
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE users SET home_site_id = ? WHERE id = ?",
                (None if site_id is None else int(site_id), int(user_id)),
            )
            conn.commit()
        return cur.rowcount > 0

    def get_admin_home_site_id(self) -> int | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT home_site_id FROM users WHERE role = 'admin' AND status = 'active' AND home_site_id IS NOT NULL ORDER BY id ASC LIMIT 1"
            ).fetchone()
        return int(row["home_site_id"]) if row and row["home_site_id"] is not None else None

    # ---- sessions
    def create_session(
        self,
        *,
        user_id: int,
        token_hash: str,
        csrf_token: str,
        expires_at: str,
        ip: str = "",
        user_agent: str = "",
    ) -> dict[str, Any]:
        now = _now_iso()
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO sessions (user_id, token_hash, csrf_token, created_at, expires_at, last_seen_at, ip, user_agent)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (int(user_id), token_hash, csrf_token, now, expires_at, now, ip[:128], user_agent[:256]),
            )
            sid = int(cur.lastrowid)
            conn.commit()
            row = conn.execute("SELECT * FROM sessions WHERE id = ?", (sid,)).fetchone()
        return dict(row)

    def get_session_with_user(self, token_hash: str) -> tuple[dict[str, Any], dict[str, Any]] | None:
        with self._connect() as conn:
            s_row = conn.execute("SELECT * FROM sessions WHERE token_hash = ?", (token_hash,)).fetchone()
            if s_row is None:
                return None
            u_row = conn.execute("SELECT * FROM users WHERE id = ?", (int(s_row["user_id"]),)).fetchone()
            if u_row is None:
                return None
        return dict(s_row), self._row_to_user(u_row)

    def touch_session(self, session_id: int, now_iso: str | None = None) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE sessions SET last_seen_at = ? WHERE id = ?",
                (now_iso or _now_iso(), int(session_id)),
            )
            conn.commit()

    def delete_session_by_hash(self, token_hash: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash,))
            conn.commit()
        return cur.rowcount > 0

    def delete_user_sessions(self, user_id: int, *, except_session_id: int | None = None) -> int:
        with self._connect() as conn:
            if except_session_id is not None:
                cur = conn.execute(
                    "DELETE FROM sessions WHERE user_id = ? AND id != ?",
                    (int(user_id), int(except_session_id)),
                )
            else:
                cur = conn.execute("DELETE FROM sessions WHERE user_id = ?", (int(user_id),))
            conn.commit()
        return int(cur.rowcount)

    # ---- password_reset_codes
    def create_reset_code(
        self,
        *,
        user_id: int,
        code_hash: str,
        expires_at: str,
        created_by: int | None,
    ) -> dict[str, Any]:
        now = _now_iso()
        with self._connect() as conn:
            conn.execute(
                "UPDATE password_reset_codes SET used_at = ? WHERE user_id = ? AND used_at IS NULL",
                (now, int(user_id)),
            )
            cur = conn.execute(
                """
                INSERT INTO password_reset_codes (user_id, code_hash, created_at, expires_at, used_at, created_by)
                VALUES (?, ?, ?, ?, NULL, ?)
                """,
                (int(user_id), code_hash, now, expires_at, created_by),
            )
            rid = int(cur.lastrowid)
            conn.commit()
            row = conn.execute("SELECT * FROM password_reset_codes WHERE id = ?", (rid,)).fetchone()
        return dict(row)

    def consume_reset_code_and_set_password(
        self,
        *,
        user_id: int,
        code_hash: str,
        new_password_hash: str,
        now_iso: str | None = None,
    ) -> bool:
        """Consumo único atômico do código de reset + troca de senha + revogação de sessões (M9-2)."""
        now = now_iso or _now_iso()
        with self._connect() as conn:
            conn.isolation_level = None
            conn.execute("BEGIN IMMEDIATE")
            try:
                row = conn.execute(
                    "SELECT id FROM password_reset_codes WHERE user_id = ? AND code_hash = ? AND used_at IS NULL AND expires_at > ?",
                    (int(user_id), code_hash, now),
                ).fetchone()
                if row is None:
                    conn.execute("ROLLBACK")
                    return False
                cur = conn.execute(
                    "UPDATE password_reset_codes SET used_at = ? WHERE id = ? AND used_at IS NULL",
                    (now, int(row["id"])),
                )
                if cur.rowcount != 1:
                    conn.execute("ROLLBACK")
                    return False
                conn.execute(
                    "UPDATE users SET password_hash = ? WHERE id = ?",
                    (new_password_hash, int(user_id)),
                )
                conn.execute("DELETE FROM sessions WHERE user_id = ?", (int(user_id),))
                conn.execute("COMMIT")
                return True
            except BaseException:
                conn.execute("ROLLBACK")
                raise

    # ---- audit_log
    def add_audit(
        self,
        *,
        actor_user_id: int | None,
        action: str,
        target_type: str = "",
        target_id: str | int = "",
        detail: dict[str, Any] | None = None,
        ip: str = "",
    ) -> int:
        now = _now_iso()
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO audit_log (created_at, actor_user_id, action, target_type, target_id, detail_json, ip)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    now,
                    actor_user_id,
                    action,
                    target_type,
                    str(target_id),
                    json.dumps(detail or {}, ensure_ascii=False),
                    ip[:128],
                ),
            )
            aid = int(cur.lastrowid)
            conn.commit()
        return aid

    def list_audit(self, *, limit: int = 100, offset: int = 0) -> list[dict[str, Any]]:
        lim = max(1, min(500, int(limit)))
        off = max(0, int(offset))
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT a.*, u.username AS actor_username
                FROM audit_log a
                LEFT JOIN users u ON u.id = a.actor_user_id
                ORDER BY a.id DESC
                LIMIT ? OFFSET ?
                """,
                (lim, off),
            ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["detail"] = json.loads(d.pop("detail_json") or "{}")
            out.append(d)
        return out
