"""Persistência SQLite nativa do RadioPlan Local (Marco 2).

Usa sqlite3 da stdlib com WAL, foreign_keys=ON, busy_timeout=5000 e conexões
curtas por operação com fechamento explícito (portável no Windows).
"""
from __future__ import annotations

import json
import shutil
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

APP_ROOT = Path(__file__).resolve().parents[2]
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

    def init_db(self) -> None:
        """Cria o schema e faz seed dos 6 presets em PT-BR de forma idempotente."""
        self.coverages_dir.mkdir(parents=True, exist_ok=True)
        self.combined_dir.mkdir(parents=True, exist_ok=True)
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
                    is_home, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                    now,
                    now,
                ),
            )
            site_id = int(cur.lastrowid)
            conn.commit()
            row = conn.execute("SELECT * FROM sites WHERE id = ?", (site_id,)).fetchone()
        return self._row_to_site(row)

    def update_site(self, site_id: int, data: dict[str, Any]) -> dict[str, Any] | None:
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
        }
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE sites
                SET name=?, lat=?, lon=?, elevation_m=?, group_name=?, description=?, zoom=?, updated_at=?
                WHERE id=?
                """,
                (
                    fields["name"], fields["lat"], fields["lon"], fields["elevation_m"],
                    fields["group_name"], fields["description"], fields["zoom"], now, site_id,
                ),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM sites WHERE id = ?", (site_id,)).fetchone()
        return self._row_to_site(row) if row else None

    def delete_site(self, site_id: int) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM sites WHERE id = ?", (site_id,))
            conn.commit()
            return cur.rowcount > 0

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
                    is_builtin, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)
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
                    updated_at=?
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
                    freq_mhz, params_json, result_json, tx_antenna_id, rx_antenna_id, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                    result_json=?, tx_antenna_id=?, rx_antenna_id=?, updated_at=?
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
                    antenna_id, tilt_deg,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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

    def patch_coverage(self, coverage_id: int, name: str | None = None, description: str | None = None) -> dict[str, Any] | None:
        existing = self.get_coverage(coverage_id)
        if not existing:
            return None
        new_name = name.strip() if name is not None else existing["name"]
        new_desc = description.strip() if description is not None else existing["description"]
        now = _now_iso()
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE coverages SET name = ?, description = ?, updated_at = ? WHERE id = ?",
                (new_name, new_desc, now, coverage_id),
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
                    grid_relpath, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
    ) -> dict[str, Any] | None:
        existing = self.get_combined_coverage(combined_id)
        if not existing:
            return None
        new_name = name.strip() if name is not None else existing["name"]
        new_mode = mode if mode is not None else existing["mode"]
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE combined_coverages SET name = ?, mode = ? WHERE id = ?",
                (new_name, new_mode, combined_id),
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
                    grid_relpath = ?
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
                    warnings_json, original_filename, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
        with self._connect() as conn:
            conn.execute(
                "UPDATE antennas SET name = ?, description = ?, nominal_gain_dbi = ? WHERE id = ?",
                (name, description, nominal_gain_dbi, antenna_id),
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
