"""API REST FastAPI do RadioPlan Local (Marco 2)."""
from __future__ import annotations

import os
import shutil
import sqlite3
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal

import numpy as np

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, Response as FastApiResponse, UploadFile
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response
from pydantic import BaseModel, Field, field_validator, model_validator

from .auth import (
    BootstrapAlreadyDoneError,
    SESSION_ABS_TTL_S,
    SESSION_COOKIE_NAME,
    SESSION_TOUCH_INTERVAL_S,
    can_read,
    can_write,
    dt_from_iso,
    generate_csrf_token,
    generate_reset_code,
    generate_session_token,
    hash_password,
    is_admin,
    is_session_valid,
    iso_from_dt,
    normalize_username,
    reset_code_expiry_iso,
    resolution_allowed,
    resolve_auth_mode,
    resolve_cookie_secure,
    resolve_user_max_resolution,
    sanitize_user,
    session_expiry_iso,
    sha256_hex,
    utc_now,
    validate_password,
    verify_password,
    verify_password_dummy,
)
from .antennas import MAX_ANT_BYTES, builtin_antennas_payload, parse_ant_bytes, serialize_ant_text
from .coords import azimuth_tn, parse_coordinate
from .coverage import (
    RESOLUTION_PRESETS,
    JobConcurrencyLimitError,
    JobManager,
    field_strength_dbuvm,
    render_overlay_from_grid,
    sample_coverage,
)
from .security import (
    CSRF_EXEMPT_AUTH_PATHS,
    MUTATION_METHODS,
    BoundedRateLimiter,
    UsernameLockoutTracker,
    build_security_headers,
    check_origin_or_referer,
    extract_client_ip,
    is_https_request,
    parse_allowed_origins,
    parse_trusted_proxies,
    resolve_auth_rate_limit,
    resolve_heavy_rate_limit,
    resolve_job_limits,
    resolve_rate_limit_enabled,
    resolve_user_quotas,
    verify_csrf_token,
)
from .coverage_combine import (
    MAX_COMBINED_SOURCES,
    build_combined_kmz_bytes,
    combine_coverage_grids,
    render_combined_overlay_from_npz,
)
from .csv_io import CsvFormat, decode_csv_bytes, export_sites_csv, parse_sites_csv
from .db import DEFAULT_COVERAGES_DIR, DEFAULT_DB_PATH, Database, resolve_data_dir
from .clutter import (
    CLUTTER_CLASS_LABELS,
    CLUTTER_SOURCE_LABEL,
    DEFAULT_CLUTTER_CACHE_DIR,
    ClutterClient,
    clutter_terminal_loss_db,
)
from .dem import DEFAULT_CACHE_DIR, DemClient, DemError
from .link_verdict import attach_field_verdict
from .meshmonitor import (
    MeshMonitorBusyError,
    MeshMonitorClient,
    MeshMonitorError,
    MeshMonitorSyncManager,
    TokenStore,
    validate_base_url,
    validate_node_id,
    validate_source_id,
    validate_token,
)
from .rf import dbm_to_uv
from .population import (
    DEFAULT_POP_CACHE_DIR,
    PopulationError,
    PopulationNoCountryError,
    PopulationOfflineCacheMissError,
    clear_regional_cache,
    compute_population_for_combined,
    compute_population_for_coverage,
    get_regional_cache_status,
    load_population_json,
    save_population_json,
)
from .pdf_export import (
    build_combined_coverage_pdf,
    build_coverage_pdf,
    build_link_pdf,
    decode_and_validate_map_image,
)
from .rf import CustomAntPattern, ItmPropagationEngine, LinkParams, Site, make_antenna, uv_to_dbm


# ------------------------------------------------------------ Schemas Pydantic
class SiteIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    lat: float = Field(..., ge=-90.0, le=90.0)
    lon: float = Field(..., ge=-180.0, le=180.0)
    elevation_m: float | None = None
    group_name: str = ""
    description: str = ""
    zoom: int = Field(default=15, ge=1, le=22)
    is_home: bool = False
    is_public: bool = False
    auto_elevation: bool = False


class SiteUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    lat: float | None = Field(default=None, ge=-90.0, le=90.0)
    lon: float | None = Field(default=None, ge=-180.0, le=180.0)
    elevation_m: float | None = None
    group_name: str | None = None
    description: str | None = None
    zoom: int | None = Field(default=None, ge=1, le=22)
    is_public: bool | None = None


class PresetIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    description: str = ""
    freq_mhz: float = Field(..., gt=0)
    tx_power_w: float = Field(..., gt=0)
    tx_line_loss_db: float = Field(default=0.5, ge=0)
    tx_antenna_gain_dbi: float = 0.0
    rx_antenna_gain_dbi: float = 0.0
    rx_line_loss_db: float = Field(default=0.5, ge=0)
    rx_sensitivity_dbm: float
    reliability_pct: float = Field(default=70.0, gt=0, lt=100)
    use_two_rays: bool = False
    antenna_type: Literal["Omni", "Ellipse", "Cardio", "Yagi"] = "Omni"
    is_public: bool = False


class PresetUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = None
    freq_mhz: float | None = Field(default=None, gt=0)
    tx_power_w: float | None = Field(default=None, gt=0)
    tx_line_loss_db: float | None = Field(default=None, ge=0)
    tx_antenna_gain_dbi: float | None = None
    rx_antenna_gain_dbi: float | None = None
    rx_line_loss_db: float | None = Field(default=None, ge=0)
    rx_sensitivity_dbm: float | None = None
    reliability_pct: float | None = Field(default=None, gt=0, lt=100)
    use_two_rays: bool | None = None
    antenna_type: Literal["Omni", "Ellipse", "Cardio", "Yagi"] | None = None
    is_public: bool | None = None


class LinkCalcIn(BaseModel):
    tx_site_id: int | None = None
    rx_site_id: int | None = None
    tx_name: str = ""
    tx_lat: float | None = Field(default=None, ge=-90.0, le=90.0)
    tx_lon: float | None = Field(default=None, ge=-180.0, le=180.0)
    tx_antenna_height_m: float = Field(default=9.0, gt=0)
    rx_name: str = ""
    rx_lat: float | None = Field(default=None, ge=-90.0, le=90.0)
    rx_lon: float | None = Field(default=None, ge=-180.0, le=180.0)
    rx_antenna_height_m: float = Field(default=9.0, gt=0)
    freq_mhz: float = Field(default=919.875, gt=0)
    tx_power_w: float = Field(default=0.6, gt=0)
    tx_line_loss_db: float = Field(default=0.5, ge=0)
    tx_antenna_gain_dbi: float = 10.0
    rx_antenna_gain_dbi: float = 6.0
    rx_line_loss_db: float = Field(default=0.5, ge=0)
    rx_sensitivity_dbm: float | None = None
    rx_sensitivity_uv: float | None = Field(default=0.30, gt=0)
    reliability_pct: float = Field(default=70.0, gt=0, lt=100)
    use_two_rays: bool = False
    step_m: float = Field(default=10.0, gt=0)
    clutter_enabled: bool = False
    clutter_loss_table: dict[int, float] | None = None
    clutter_h_ref_table: dict[int, float] | None = None

    @field_validator("clutter_loss_table")
    @classmethod
    def _val_clutter_loss(cls, v: dict[int, float] | None) -> dict[int, float] | None:
        if v is None:
            return None
        for k, val in v.items():
            if not (0.0 <= float(val) <= 40.0):
                raise ValueError(f"perda de clutter para classe {k} deve estar entre 0 e 40 dB")
        return {int(k): float(val) for k, val in v.items()}

    @field_validator("clutter_h_ref_table")
    @classmethod
    def _val_clutter_href(cls, v: dict[int, float] | None) -> dict[int, float] | None:
        if v is None:
            return None
        for k, val in v.items():
            if float(val) <= 0.0:
                raise ValueError(f"altura de referência para classe {k} deve ser > 0 m")
        return {int(k): float(val) for k, val in v.items()}
    tx_antenna_type: Literal["Omni", "Ellipse", "Cardio", "Yagi"] | None = None
    tx_antenna_id: int | None = None
    tx_auto_align: bool = True
    tx_antenna_azimuth_deg: float = 0.0
    tx_antenna_tilt_deg: float = 0.0
    tx_tilt_deg: float | None = None
    rx_antenna_type: Literal["Omni", "Ellipse", "Cardio", "Yagi"] | None = None
    rx_antenna_id: int | None = None
    rx_auto_align: bool = True
    rx_antenna_azimuth_deg: float = 0.0
    rx_antenna_tilt_deg: float = 0.0
    rx_tilt_deg: float | None = None


class LinkSaveIn(LinkCalcIn):
    name: str = Field(..., min_length=1, max_length=200)
    description: str = ""
    is_public: bool | None = None


class CoverageJobIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    description: str = ""
    site_id: int | None = None
    site_name: str = ""
    lat: float | None = Field(default=None, ge=-90.0, le=90.0)
    lon: float | None = Field(default=None, ge=-180.0, le=180.0)
    antenna_height_m: float = Field(default=12.0, gt=0)
    mobile_height_m: float = Field(default=3.0, gt=0)
    freq_mhz: float = Field(default=919.875, gt=0)
    tx_power_w: float = Field(default=1.0, gt=0)
    tx_line_loss_db: float = Field(default=1.0, ge=0)
    tx_antenna_gain_dbi: float = 12.0
    rx_antenna_gain_dbi: float = 3.0
    rx_line_loss_db: float = Field(default=0.5, ge=0)
    weak_threshold_dbm: float = -117.46
    strong_threshold_dbm: float = -107.46
    reliability_pct: float = Field(default=70.0, gt=0, lt=100)
    use_two_rays: bool = False
    antenna_type: Literal["Omni", "Ellipse", "Cardio", "Yagi"] = "Omni"
    antenna_id: int | None = None
    antenna_azimuth_deg: float = 0.0
    antenna_tilt_deg: float = 0.0
    tilt_deg: float | None = None
    h_beamwidth_deg: float | None = Field(default=None, gt=0, le=360)
    v_beamwidth_deg: float | None = Field(default=None, gt=0, le=360)
    front_to_back_db: float | None = Field(default=None, ge=0, le=60)
    max_range_km: float = Field(default=25.0, gt=0, le=300.0)
    resolution: Literal["rapida", "media", "alta", "ultra", "maxima"] = "rapida"
    replace_coverage_id: int | None = None
    clutter_enabled: bool = False
    clutter_loss_table: dict[int, float] | None = None
    clutter_h_ref_table: dict[int, float] | None = None

    @field_validator("clutter_loss_table")
    @classmethod
    def _val_clutter_loss(cls, v: dict[int, float] | None) -> dict[int, float] | None:
        if v is None:
            return None
        for k, val in v.items():
            if not (0.0 <= float(val) <= 40.0):
                raise ValueError(f"perda de clutter para classe {k} deve estar entre 0 e 40 dB")
        return {int(k): float(val) for k, val in v.items()}

    @field_validator("clutter_h_ref_table")
    @classmethod
    def _val_clutter_href(cls, v: dict[int, float] | None) -> dict[int, float] | None:
        if v is None:
            return None
        for k, val in v.items():
            if float(val) <= 0.0:
                raise ValueError(f"altura de referência para classe {k} deve ser > 0 m")
        return {int(k): float(val) for k, val in v.items()}
    profile_step_m: float = Field(default=60.0, gt=0)
    weak_color: str = "#ffff00"
    strong_color: str = "#00ff00"
    opacity: float = Field(default=0.55, ge=0.0, le=1.0)
    is_public: bool = False

    @model_validator(mode="after")
    def _check_thresholds(self) -> "CoverageJobIn":
        if self.strong_threshold_dbm <= self.weak_threshold_dbm:
            raise ValueError("strong_threshold_dbm deve ser estritamente maior que weak_threshold_dbm")
        return self


# ------------------------------------------------------------ Helpers
def _ensure_link_verdict(link: dict[str, Any]) -> dict[str, Any]:
    """Enlace salvo/legado: calcula field_verdict dinamicamente (sem migração do SQLite)."""
    res = link.get("result")
    if isinstance(res, dict) and "fade_margin_db" in res:
        attach_field_verdict(res)
    return link


def _serialize_link_result(
    res,
    tx_lat: float | None = None,
    tx_lon: float | None = None,
    rx_lat: float | None = None,
    rx_lon: float | None = None,
) -> dict[str, Any]:
    e_dbuvm = field_strength_dbuvm(res.eirp_dbm, res.total_path_loss_db, res.freq_mhz)
    profile_points = []
    if res.fresnel is not None:
        n_pts = max(1, len(res.fresnel.points) - 1)
        for idx, p in enumerate(res.fresnel.points):
            frac = idx / n_pts
            pt_dict: dict[str, Any] = {
                "distance_m": round(p.distance_m, 2),
                "terrain_m": round(p.terrain_m, 2),
                "bulge_m": round(p.bulge_m, 3),
                "los_height_m": round(p.los_height_m, 2),
                "fresnel_radius_m": round(p.fresnel_radius_m, 2),
                "clearance_m": round(p.clearance_m, 2),
                "clearance_pct": None if not (p.clearance_pct == p.clearance_pct and abs(p.clearance_pct) < 1e9) else round(p.clearance_pct, 2),
            }
            if tx_lat is not None and tx_lon is not None and rx_lat is not None and rx_lon is not None:
                pt_dict["lat"] = round(tx_lat + (rx_lat - tx_lat) * frac, 7)
                pt_dict["lon"] = round(tx_lon + (rx_lon - tx_lon) * frac, 7)
            profile_points.append(pt_dict)
    return {
        "distance_km": round(res.distance_km, 4),
        "precision_m": round(res.precision_m, 2),
        "freq_mhz": res.freq_mhz,
        "azimuth_tx_tn": round(res.azimuth_tx_tn, 2),
        "azimuth_rx_tn": round(res.azimuth_rx_tn, 2),
        "tilt_tx_deg": round(res.tilt_tx_deg, 3),
        "tilt_rx_deg": round(res.tilt_rx_deg, 3),
        "ground_tx_m": round(res.ground_tx_m, 2),
        "ground_rx_m": round(res.ground_rx_m, 2),
        "tx_power_dbm": round(res.tx_power_dbm, 3),
        "eirp_dbm": round(res.eirp_dbm, 3),
        "eirp_w": round(res.eirp_w, 4),
        "system_gain_db": round(res.system_gain_db, 3),
        "fspl_db": round(res.fspl_db, 3),
        "terrain_loss_db": round(res.terrain_loss_db, 3),
        "statistical_loss_db": round(res.statistical_loss_db, 3),
        "total_path_loss_db": round(res.total_path_loss_db, 3),
        "received_dbm": round(res.received_dbm, 3),
        "received_uv": round(res.received_uv, 6),
        "field_strength_dbuvm": round(e_dbuvm, 3),
        "rx_sensitivity_dbm": round(res.rx_sensitivity_dbm, 3),
        "fade_margin_db": round(res.fade_margin_db, 3),
        "reliability_pct": res.reliability_pct,
        "use_two_rays": res.use_two_rays,
        "two_ray_applied": res.two_ray_applied,
        "los_clear": res.los_clear,
        "fresnel60_clear": res.fresnel60_clear,
        "fresnel100_clear": res.fresnel100_clear,
        "min_clearance_m": round(res.min_clearance_m, 2),
        "min_clearance_pct": round(res.min_clearance_pct, 2),
        "worst_obstruction_distance_m": round(res.worst_obstruction_distance_m, 2),
        "tx_antenna_atten_db": round(res.tx_antenna_atten_db, 3),
        "rx_antenna_atten_db": round(res.rx_antenna_atten_db, 3),
        "kwx": res.kwx,
        "warnings": res.warnings,
        "profile": profile_points,
    }


class AntennaPatchIn(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = None
    nominal_gain_dbi: float | None = None
    is_public: bool | None = None


class CoveragePatchIn(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = None
    is_public: bool | None = None


class CombinedPatchIn(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    mode: Literal["best_signal", "overlap"] | None = None
    is_public: bool | None = None


class AuthBootstrapIn(BaseModel):
    username: str = Field(..., min_length=1, max_length=64)
    password: str = Field(..., min_length=1, max_length=256)
    display_name: str = Field(default="", max_length=120)
    email: str = Field(default="", max_length=200)


class AuthRegisterIn(BaseModel):
    username: str = Field(..., min_length=1, max_length=64)
    password: str = Field(..., min_length=1, max_length=256)
    display_name: str = Field(default="", max_length=120)
    email: str = Field(default="", max_length=200)


class AuthLoginIn(BaseModel):
    username: str = Field(..., min_length=1, max_length=64)
    password: str = Field(..., min_length=1, max_length=256)


class AuthChangePasswordIn(BaseModel):
    current_password: str = Field(..., min_length=1, max_length=256)
    new_password: str = Field(..., min_length=1, max_length=256)


class AuthResetPasswordIn(BaseModel):
    username: str = Field(..., min_length=1, max_length=64)
    code: str = Field(..., min_length=1, max_length=128)
    new_password: str = Field(..., min_length=1, max_length=256)


class AdminRoleIn(BaseModel):
    role: Literal["admin", "user"]


class PdfMapIn(BaseModel):
    map_image_base64: str | None = None
    mode: Literal["best_signal", "overlap"] | None = None


class LinkPdfIn(LinkCalcIn):
    name: str = "Enlace Ponto-a-Ponto"
    map_image_base64: str | None = None


class CoverageCombineIn(BaseModel):
    coverage_ids: list[int] = Field(..., min_length=2)
    name: str | None = Field(default=None, max_length=200)
    mode: Literal["best_signal", "overlap"] = "best_signal"
    weak_color: str = "#ffff00"
    strong_color: str = "#00ff00"
    opacity: float = Field(default=0.55, ge=0.0, le=1.0)
    is_public: bool | None = None



class MeshMonitorConfigIn(BaseModel):
    base_url: str | None = None
    source_id: str | None = None
    active_only: bool | None = None
    since_days: int | None = Field(default=None, ge=1, le=3650)
    min_precision_bits: int | None = Field(default=None, ge=0, le=32)
    skip_mobile: bool | None = None
    skip_ignored: bool | None = None
    skip_hidden: bool | None = None
    skip_meshcore: bool | None = None
    group_mode: Literal["single", "by_role"] | None = None
    sync_interval_min: int | None = Field(default=None, ge=0, le=10080)
    timeout_s: float | None = Field(default=None, ge=1.0, le=60.0)
    publish_public_sites: bool | None = None

    @field_validator("base_url")
    @classmethod
    def _check_base_url(cls, v: str | None) -> str | None:
        if v is None:
            return None
        return validate_base_url(v)

    @field_validator("source_id")
    @classmethod
    def _check_source_id(cls, v: str | None) -> str | None:
        if v is None:
            return None
        return validate_source_id(v)


class MeshMonitorTokenIn(BaseModel):
    token: str

    @field_validator("token")
    @classmethod
    def _check_token(cls, v: str) -> str:
        return validate_token(v)


class MeshMonitorUnignoreIn(BaseModel):
    source_id: str | None = None


class MeshMonitorForceIncludeIn(BaseModel):
    node_id: str
    source_id: str | None = None

    @field_validator("node_id")
    @classmethod
    def _check_node_id(cls, v: str) -> str:
        return validate_node_id(v)

    @field_validator("source_id")
    @classmethod
    def _check_source_id(cls, v: str | None) -> str | None:
        if v is None:
            return None
        return validate_source_id(v)


class MeshMonitorResetManualIn(BaseModel):
    source_id: str | None = None
    fields: list[Literal["name", "position", "elevation", "group", "description"]] | None = None


def create_app(
    db_path: Path | str | None = None,
    cache_dir: Path | str | None = None,
    coverages_dir: Path | str | None = None,
    clutter_cache_dir: Path | str | None = None,
    population_cache_dir: Path | str | None = None,
    secrets_dir: Path | str | None = None,
    offline: bool = False,
    max_workers: int | None = None,
    batch_delay_s: float = 0.0,
    static_dir: Path | str | None = None,
    meshmonitor_poll_tick_s: float = 30.0,
    auth_mode: str | None = None,
) -> FastAPI:
    # R6: resolve todos os caminhos a partir de RADIOPLAN_DATA_DIR quando omitidos
    data_root = resolve_data_dir()
    eff_db_path = Path(db_path) if db_path is not None else (data_root / "radioplan.db")
    eff_cache_dir = Path(cache_dir) if cache_dir is not None else (data_root / "dem_cache")
    eff_coverages_dir = (
        Path(coverages_dir)
        if coverages_dir is not None
        else (eff_db_path.parent / "coverages")
    )
    eff_clutter_dir = (
        Path(clutter_cache_dir)
        if clutter_cache_dir is not None
        else (eff_db_path.parent / "cache" / "clutter")
    )
    eff_pop_dir = (
        Path(population_cache_dir)
        if population_cache_dir is not None
        else (eff_db_path.parent / "cache" / "population")
    )
    eff_secrets_dir = (
        Path(secrets_dir)
        if secrets_dir is not None
        else (eff_db_path.parent / "secrets")
    )

    eff_auth_mode = resolve_auth_mode(auth_mode)
    db = Database(db_path=eff_db_path, coverages_dir=eff_coverages_dir)
    dem = DemClient(cache_dir=eff_cache_dir, offline=offline)
    engine = ItmPropagationEngine(dem)
    token_store = TokenStore(secrets_dir=eff_secrets_dir)
    mm_manager = MeshMonitorSyncManager(
        db=db,
        dem=dem,
        token_store=token_store,
        client=MeshMonitorClient(),
        poll_tick_s=meshmonitor_poll_tick_s,
    )
    jobs: JobManager | None = None

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        nonlocal jobs
        db.init_db(auth_mode=eff_auth_mode)
        if eff_auth_mode == "multiuser" and db.needs_bootstrap():
            env_u = (os.environ.get("RADIOPLAN_BOOTSTRAP_ADMIN_USER") or "").strip()
            env_p = os.environ.get("RADIOPLAN_BOOTSTRAP_ADMIN_PASS") or ""
            if env_u and env_p:
                try:
                    norm_u = normalize_username(env_u)
                    validate_password(env_p)
                    db.bootstrap_admin(
                        username=norm_u,
                        password_hash=hash_password(env_p),
                        display_name=norm_u,
                    )
                except (ValueError, BootstrapAlreadyDoneError):
                    pass
        jobs = JobManager(
            db=db,
            cache_dir=eff_cache_dir,
            clutter_cache_dir=eff_clutter_dir,
            offline=offline,
            max_workers=max_workers,
            batch_delay_s=batch_delay_s,
        )
        mm_manager.start()
        _app.state.db = db
        _app.state.dem = dem
        _app.state.jobs = jobs
        _app.state.meshmonitor = mm_manager
        _app.state.data_dir = eff_db_path.parent
        _app.state.auth_mode = eff_auth_mode
        try:
            yield
        finally:
            mm_manager.stop()
            if jobs is not None:
                jobs.shutdown()

    app = FastAPI(title="RadioPlan Local API", version="0.2.0", lifespan=lifespan)

    def _get_jobs() -> JobManager:
        if jobs is None:
            raise HTTPException(status_code=503, detail="JobManager indisponível")
        return jobs

    trusted_proxies = parse_trusted_proxies()
    allowed_origins = parse_allowed_origins()
    rate_limit_enabled = resolve_rate_limit_enabled(eff_auth_mode)
    auth_rl_max, auth_rl_win = resolve_auth_rate_limit()
    heavy_rl_max, heavy_rl_win = resolve_heavy_rate_limit()
    job_max_per_user, job_max_global = resolve_job_limits()
    user_quotas = resolve_user_quotas()
    rate_limiter = BoundedRateLimiter(max_keys=10_000)
    lockout_tracker = UsernameLockoutTracker(max_keys=10_000)

    def _client_ip(request: Request) -> str:
        remote = (request.client.host if request.client else "") or ""
        return extract_client_ip(remote, request.headers.get("x-forwarded-for"), trusted_proxies)

    def _enforce_auth_rate_limit(request: Request, bucket: str) -> None:
        if not rate_limit_enabled:
            return
        ip = _client_ip(request) or "unknown"
        ok, retry_after = rate_limiter.check(f"auth:{bucket}:{ip}", auth_rl_max, float(auth_rl_win))
        if not ok:
            raise HTTPException(
                status_code=429,
                detail="Muitas tentativas de autenticação. Aguarde alguns minutos e tente novamente.",
                headers={"Retry-After": str(retry_after)},
            )

    def _enforce_heavy_rate_limit(request: Request, user: dict[str, Any] | None, bucket: str) -> None:
        if not rate_limit_enabled:
            return
        actor = f"u:{int(user['id'])}" if user is not None else f"ip:{_client_ip(request) or 'unknown'}"
        ok, retry_after = rate_limiter.check(f"heavy:{bucket}:{actor}", heavy_rl_max, float(heavy_rl_win))
        if not ok:
            raise HTTPException(
                status_code=429,
                detail="Limite temporário de operações pesadas atingido. Aguarde e tente novamente.",
                headers={"Retry-After": str(retry_after)},
            )

    def _enforce_user_quota(user: dict[str, Any], resource: str, add_count: int = 1) -> None:
        if eff_auth_mode != "multiuser" or is_admin(user) or add_count <= 0:
            return
        limit = user_quotas[resource]
        current = db.count_user_resources(int(user["id"]), resource)
        if current + add_count > limit:
            raise HTTPException(
                status_code=403,
                detail=f"Cota de {resource} excedida ({current}/{limit}; tentando adicionar {add_count}). Exclua itens antigos ou contate o administrador.",
            )

    @app.middleware("http")
    async def security_middleware(request: Request, call_next):
        remote = (request.client.host if request.client else "") or ""
        https_flag = is_https_request(
            request.url.scheme,
            remote,
            request.headers.get("x-forwarded-proto"),
            trusted_proxies,
            cookie_secure=resolve_cookie_secure(),
        )
        sec_headers = build_security_headers(include_hsts=https_flag)

        if request.method in MUTATION_METHODS:
            if allowed_origins and not check_origin_or_referer(
                request.headers.get("origin"),
                request.headers.get("referer"),
                allowed_origins,
            ):
                return JSONResponse(
                    status_code=403,
                    content={"detail": "Origem da requisição não permitida"},
                    headers=sec_headers,
                )

            if eff_auth_mode == "multiuser" and request.url.path not in CSRF_EXEMPT_AUTH_PATHS:
                raw_tok = request.cookies.get(SESSION_COOKIE_NAME)
                if raw_tok:
                    pair = db.get_session_with_user(sha256_hex(raw_tok))
                    if pair is not None:
                        sess, _u = pair
                        provided = request.headers.get("x-csrf-token")
                        if not verify_csrf_token(sess.get("csrf_token"), provided):
                            return JSONResponse(
                                status_code=403,
                                content={"detail": "Token CSRF ausente ou inválido"},
                                headers=sec_headers,
                            )

        response = await call_next(request)
        for k, v in sec_headers.items():
            response.headers.setdefault(k, v)
        return response

    def _set_session_cookie(response: FastApiResponse, raw_token: str) -> None:
        response.set_cookie(
            key=SESSION_COOKIE_NAME,
            value=raw_token,
            httponly=True,
            samesite="lax",
            secure=resolve_cookie_secure(),
            max_age=SESSION_ABS_TTL_S,
            path="/",
        )

    def _clear_session_cookie(response: FastApiResponse) -> None:
        response.delete_cookie(key=SESSION_COOKIE_NAME, path="/")

    def _resolve_current_user(request: Request) -> dict[str, Any] | None:
        if eff_auth_mode == "local":
            u = db.get_user_by_username("local") or (db.list_users()[0] if db.list_users() else None)
            if u is not None:
                u = dict(u)
                u["_csrf_token"] = "local"
                u["_session_id"] = None
            return u
        raw_tok = request.cookies.get(SESSION_COOKIE_NAME)
        if not raw_tok:
            return None
        tok_hash = sha256_hex(raw_tok)
        pair = db.get_session_with_user(tok_hash)
        if pair is None:
            return None
        sess, user = pair
        now = utc_now()
        if user.get("status") != "active" or not is_session_valid(sess, now):
            db.delete_session_by_hash(tok_hash)
            return None
        last_seen = dt_from_iso(sess.get("last_seen_at"))
        if last_seen is None or (now - last_seen).total_seconds() >= SESSION_TOUCH_INTERVAL_S:
            db.touch_session(int(sess["id"]), iso_from_dt(now))
        out_u = dict(user)
        out_u["_csrf_token"] = sess["csrf_token"]
        out_u["_session_id"] = int(sess["id"])
        out_u["_token_hash"] = tok_hash
        return out_u

    def _require_user(user: dict[str, Any] | None = Depends(_resolve_current_user)) -> dict[str, Any]:
        if user is None:
            raise HTTPException(status_code=401, detail="autenticação necessária")
        return user

    def _require_admin(user: dict[str, Any] = Depends(_require_user)) -> dict[str, Any]:
        if not is_admin(user):
            raise HTTPException(status_code=403, detail="acesso restrito a administradores")
        return user

    def _enforce_is_public_write(user: dict[str, Any], is_public: bool | None) -> None:
        if is_public and not is_admin(user):
            raise HTTPException(status_code=403, detail="apenas administradores podem publicar recursos")

    def _private_headers(resource: dict[str, Any], extra: dict[str, str] | None = None) -> dict[str, str]:
        hdrs = dict(extra or {})
        if not resource.get("is_public"):
            hdrs["Cache-Control"] = "private, no-store"
        return hdrs

    def _with_can_write(user: dict[str, Any] | None, resource: dict[str, Any]) -> dict[str, Any]:
        out = dict(resource)
        out["can_write"] = can_write(user, out)
        return out

    def _apply_site_home(site: dict[str, Any], user: dict[str, Any] | None, admin_home_id: int | None = None) -> dict[str, Any]:
        s_out = _with_can_write(user, site)
        if user is not None:
            s_out["is_home"] = (user.get("home_site_id") == s_out["id"])
        else:
            s_out["is_home"] = bool(s_out.get("is_public") and admin_home_id is not None and admin_home_id == s_out["id"])
        return s_out

    def _check_combined_public_components(coverage_ids: list[int]) -> None:
        priv = []
        for cid in coverage_ids:
            c = db.get_coverage(int(cid))
            if c is None or not c.get("is_public"):
                priv.append(int(cid))
        if priv:
            raise HTTPException(
                status_code=400,
                detail=f"combinação pública não pode conter coberturas privadas: {priv}",
            )

    # ------------------------------------------------------------ Auth & Admin (Fase 3 / Marco 9)
    @app.get("/api/auth/me")
    def auth_me(user: dict[str, Any] | None = Depends(_resolve_current_user)) -> dict[str, Any]:
        needs_boot = eff_auth_mode == "multiuser" and db.needs_bootstrap()
        eff_max_res = resolve_user_max_resolution()
        if user is None:
            return {
                "auth_mode": eff_auth_mode,
                "needs_bootstrap": needs_boot,
                "authenticated": False,
                "user": None,
                "user_max_resolution": eff_max_res,
                "max_user_resolution": eff_max_res,
                "pending_users_count": 0,
                "quotas": dict(user_quotas),
            }
        user_is_admin = is_admin(user)
        return {
            "auth_mode": eff_auth_mode,
            "needs_bootstrap": False,
            "authenticated": True,
            "user": sanitize_user(user, csrf_token=user.get("_csrf_token")),
            "user_max_resolution": eff_max_res,
            "max_user_resolution": None if (eff_auth_mode == "local" or user_is_admin) else eff_max_res,
            "pending_users_count": db.count_pending_users() if user_is_admin else 0,
            "quotas": None if (eff_auth_mode == "local" or user_is_admin) else dict(user_quotas),
        }

    @app.post("/api/auth/bootstrap", status_code=201)
    def auth_bootstrap(body: AuthBootstrapIn, request: Request, response: FastApiResponse) -> dict[str, Any]:
        _enforce_auth_rate_limit(request, "bootstrap")
        try:
            username = normalize_username(body.username)
            validate_password(body.password)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        try:
            admin = db.bootstrap_admin(
                username=username,
                password_hash=hash_password(body.password),
                display_name=body.display_name,
                email=body.email,
            )
        except BootstrapAlreadyDoneError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        raw_tok = generate_session_token()
        csrf_tok = generate_csrf_token()
        db.create_session(
            user_id=int(admin["id"]),
            token_hash=sha256_hex(raw_tok),
            csrf_token=csrf_tok,
            expires_at=session_expiry_iso(),
            ip=_client_ip(request),
            user_agent=request.headers.get("user-agent", ""),
        )
        db.update_user_last_login(int(admin["id"]))
        db.add_audit(actor_user_id=int(admin["id"]), action="auth.bootstrap", target_type="user", target_id=admin["id"], ip=_client_ip(request))
        _set_session_cookie(response, raw_tok)
        return {"user": sanitize_user(admin, csrf_token=csrf_tok)}

    @app.post("/api/auth/register", status_code=201)
    def auth_register(body: AuthRegisterIn, request: Request) -> dict[str, Any]:
        _enforce_auth_rate_limit(request, "register")
        if eff_auth_mode == "multiuser" and db.needs_bootstrap():
            raise HTTPException(
                status_code=409,
                detail="crie primeiro a conta de administrador inicial (bootstrap)",
            )
        try:
            username = normalize_username(body.username)
            validate_password(body.password)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        try:
            u = db.create_user(
                username=username,
                password_hash=hash_password(body.password),
                display_name=body.display_name,
                email=body.email,
                role="user",
                status="pending",
            )
        except sqlite3.IntegrityError as exc:
            raise HTTPException(status_code=409, detail="nome de usuário já cadastrado") from exc
        db.add_audit(actor_user_id=int(u["id"]), action="auth.register", target_type="user", target_id=u["id"], ip=_client_ip(request))
        return {"user": sanitize_user(u), "detail": "cadastro enviado; aguarde aprovação do administrador"}

    @app.post("/api/auth/login")
    def auth_login(body: AuthLoginIn, request: Request, response: FastApiResponse) -> dict[str, Any]:
        _enforce_auth_rate_limit(request, "login")
        norm = (body.username or "").strip().lower()
        if rate_limit_enabled and norm:
            locked_s = lockout_tracker.check_locked(norm)
            if locked_s > 0:
                raise HTTPException(
                    status_code=429,
                    detail="Conta temporariamente bloqueada por tentativas inválidas. Aguarde e tente novamente.",
                    headers={"Retry-After": str(locked_s)},
                )
        u = db.get_user_by_username(norm) if norm else None
        if u is None:
            verify_password_dummy(body.password)
            if rate_limit_enabled and norm:
                lockout_tracker.record_failure(norm)
            raise HTTPException(status_code=401, detail="credenciais inválidas")
        # Anti-enumeração: valida senha ANTES de checar status (M9-2)
        if not verify_password(body.password, u["password_hash"]):
            if rate_limit_enabled and norm:
                lockout_tracker.record_failure(norm)
            raise HTTPException(status_code=401, detail="credenciais inválidas")
        if rate_limit_enabled and norm:
            lockout_tracker.record_success(norm)
        status = u["status"]
        if status == "pending":
            raise HTTPException(status_code=403, detail="conta aguardando aprovação do administrador")
        if status == "rejected":
            raise HTTPException(status_code=403, detail="conta rejeitada pelo administrador")
        if status != "active":
            raise HTTPException(status_code=403, detail="conta desativada")
        old_tok = request.cookies.get(SESSION_COOKIE_NAME)
        if old_tok:
            db.delete_session_by_hash(sha256_hex(old_tok))
        raw_tok = generate_session_token()
        csrf_tok = generate_csrf_token()
        db.create_session(
            user_id=int(u["id"]),
            token_hash=sha256_hex(raw_tok),
            csrf_token=csrf_tok,
            expires_at=session_expiry_iso(),
            ip=_client_ip(request),
            user_agent=request.headers.get("user-agent", ""),
        )
        db.update_user_last_login(int(u["id"]))
        db.add_audit(actor_user_id=int(u["id"]), action="auth.login", target_type="user", target_id=u["id"], ip=_client_ip(request))
        _set_session_cookie(response, raw_tok)
        return {"user": sanitize_user(u, csrf_token=csrf_tok)}

    @app.post("/api/auth/logout")
    def auth_logout(request: Request, response: FastApiResponse) -> dict[str, Any]:
        raw_tok = request.cookies.get(SESSION_COOKIE_NAME)
        if raw_tok:
            db.delete_session_by_hash(sha256_hex(raw_tok))
        _clear_session_cookie(response)
        return {"ok": True}

    @app.post("/api/auth/change-password")
    def auth_change_password(
        body: AuthChangePasswordIn,
        request: Request,
        user: dict[str, Any] = Depends(_require_user),
    ) -> dict[str, Any]:
        if not verify_password(body.current_password, user["password_hash"]):
            raise HTTPException(status_code=401, detail="senha atual incorreta")
        try:
            validate_password(body.new_password)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        db.update_user_password(int(user["id"]), hash_password(body.new_password))
        revoked = db.delete_user_sessions(int(user["id"]), except_session_id=user.get("_session_id"))
        db.add_audit(
            actor_user_id=int(user["id"]),
            action="auth.change_password",
            target_type="user",
            target_id=user["id"],
            detail={"revoked_sessions": revoked},
            ip=_client_ip(request),
        )
        return {"ok": True, "revoked_sessions": revoked}

    @app.post("/api/auth/reset-password")
    def auth_reset_password(body: AuthResetPasswordIn, request: Request) -> dict[str, Any]:
        _enforce_auth_rate_limit(request, "reset_password")
        try:
            validate_password(body.new_password)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        norm = (body.username or "").strip().lower()
        u = db.get_user_by_username(norm) if norm else None
        if u is None:
            raise HTTPException(status_code=400, detail="código de redefinição inválido ou expirado")
        ok = db.consume_reset_code_and_set_password(
            user_id=int(u["id"]),
            code_hash=sha256_hex(body.code.strip()),
            new_password_hash=hash_password(body.new_password),
        )
        if not ok:
            raise HTTPException(status_code=400, detail="código de redefinição inválido ou expirado")
        db.add_audit(
            actor_user_id=int(u["id"]),
            action="auth.reset_password",
            target_type="user",
            target_id=u["id"],
            ip=_client_ip(request),
        )
        return {"ok": True}

    # ---- Admin routes
    @app.get("/api/admin/users")
    def admin_list_users(_admin: dict[str, Any] = Depends(_require_admin)) -> dict[str, Any]:
        users = [sanitize_user(u) for u in db.list_users()]
        pending = sum(1 for u in users if u["status"] == "pending")
        return {"users": users, "pending_count": pending}

    @app.post("/api/admin/users/{user_id}/approve")
    def admin_approve_user(
        user_id: int, request: Request, admin: dict[str, Any] = Depends(_require_admin)
    ) -> dict[str, Any]:
        u = db.update_user_status(user_id, "active", approved_by=int(admin["id"]))
        if not u:
            raise HTTPException(status_code=404, detail="usuário não encontrado")
        db.add_audit(actor_user_id=int(admin["id"]), action="admin.user.approve", target_type="user", target_id=user_id, ip=_client_ip(request))
        return {"user": sanitize_user(u)}

    @app.post("/api/admin/users/{user_id}/reject")
    def admin_reject_user(
        user_id: int, request: Request, admin: dict[str, Any] = Depends(_require_admin)
    ) -> dict[str, Any]:
        target = db.get_user_by_id(user_id)
        if not target:
            raise HTTPException(status_code=404, detail="usuário não encontrado")
        if target["role"] == "admin" and target["status"] == "active" and db.count_active_admins() <= 1:
            raise HTTPException(status_code=409, detail="não é permitido rejeitar o último administrador ativo")
        u = db.update_user_status(user_id, "rejected")
        db.delete_user_sessions(user_id)
        db.add_audit(actor_user_id=int(admin["id"]), action="admin.user.reject", target_type="user", target_id=user_id, ip=_client_ip(request))
        return {"user": sanitize_user(u)}

    @app.post("/api/admin/users/{user_id}/disable")
    def admin_disable_user(
        user_id: int, request: Request, admin: dict[str, Any] = Depends(_require_admin)
    ) -> dict[str, Any]:
        target = db.get_user_by_id(user_id)
        if not target:
            raise HTTPException(status_code=404, detail="usuário não encontrado")
        if target["role"] == "admin" and target["status"] == "active" and db.count_active_admins() <= 1:
            raise HTTPException(status_code=409, detail="não é permitido desativar o último administrador ativo")
        u = db.update_user_status(user_id, "disabled")
        db.delete_user_sessions(user_id)
        db.add_audit(actor_user_id=int(admin["id"]), action="admin.user.disable", target_type="user", target_id=user_id, ip=_client_ip(request))
        return {"user": sanitize_user(u)}

    @app.post("/api/admin/users/{user_id}/enable")
    def admin_enable_user(
        user_id: int, request: Request, admin: dict[str, Any] = Depends(_require_admin)
    ) -> dict[str, Any]:
        u = db.update_user_status(user_id, "active", approved_by=int(admin["id"]))
        if not u:
            raise HTTPException(status_code=404, detail="usuário não encontrado")
        db.add_audit(actor_user_id=int(admin["id"]), action="admin.user.enable", target_type="user", target_id=user_id, ip=_client_ip(request))
        return {"user": sanitize_user(u)}

    @app.post("/api/admin/users/{user_id}/role")
    def admin_set_user_role(
        user_id: int, body: AdminRoleIn, request: Request, admin: dict[str, Any] = Depends(_require_admin)
    ) -> dict[str, Any]:
        target = db.get_user_by_id(user_id)
        if not target:
            raise HTTPException(status_code=404, detail="usuário não encontrado")
        if target["role"] == "admin" and body.role != "admin" and target["status"] == "active" and db.count_active_admins() <= 1:
            raise HTTPException(status_code=409, detail="não é permitido rebaixar o último administrador ativo")
        u = db.update_user_role(user_id, body.role)
        db.add_audit(
            actor_user_id=int(admin["id"]),
            action="admin.user.role",
            target_type="user",
            target_id=user_id,
            detail={"role": body.role},
            ip=_client_ip(request),
        )
        return {"user": sanitize_user(u)}

    @app.post("/api/admin/users/{user_id}/reset-code")
    def admin_create_reset_code(
        user_id: int, request: Request, admin: dict[str, Any] = Depends(_require_admin)
    ) -> dict[str, Any]:
        target = db.get_user_by_id(user_id)
        if not target:
            raise HTTPException(status_code=404, detail="usuário não encontrado")
        raw_code = generate_reset_code()
        expires = reset_code_expiry_iso()
        db.create_reset_code(
            user_id=user_id,
            code_hash=sha256_hex(raw_code),
            expires_at=expires,
            created_by=int(admin["id"]),
        )
        db.add_audit(actor_user_id=int(admin["id"]), action="admin.user.reset_code", target_type="user", target_id=user_id, ip=_client_ip(request))
        return {"user_id": user_id, "username": target["username"], "code": raw_code, "expires_at": expires}

    @app.get("/api/admin/audit")
    def admin_list_audit(
        limit: int = Query(default=100, ge=1, le=500),
        offset: int = Query(default=0, ge=0),
        _admin: dict[str, Any] = Depends(_require_admin),
    ) -> dict[str, Any]:
        return {"items": db.list_audit(limit=limit, offset=offset)}

    # ------------------------------------------------------------ Health & Coords
    @app.get("/api/health")
    def health() -> dict[str, Any]:
        cdir = Path(eff_cache_dir)
        tifs = list(cdir.glob("*.tif")) if cdir.exists() else []
        oceans = list(cdir.glob("*.ocean")) if cdir.exists() else []
        total_bytes = sum(p.stat().st_size for p in tifs)
        dem_info: dict[str, Any] = {
            "tiles_tif": len(tifs),
            "tiles_ocean": len(oceans),
            "size_mb": round(total_bytes / (1024 * 1024), 2),
            "offline": offline,
        }
        if eff_auth_mode != "multiuser":
            dem_info["path"] = str(cdir)
        return {
            "status": "ok",
            "version": "0.2.0",
            "auth_mode": eff_auth_mode,
            "dem_cache": dem_info,
            "db": db.pragmas(),
        }

    @app.get("/api/coords/parse")
    def coords_parse(q: str = Query(..., min_length=1)) -> dict[str, Any]:
        try:
            return parse_coordinate(q)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.get("/api/dem/elevation")
    def dem_elevation(
        lat: float = Query(..., ge=-90.0, le=90.0),
        lon: float = Query(..., ge=-180.0, le=180.0),
        _user: dict[str, Any] = Depends(_require_user),
    ) -> dict[str, Any]:
        try:
            elev = dem.elevation(lat, lon)
            return {"elevation_m": round(float(elev), 2), "available": True, "cached": True}
        except DemError as exc:
            return {"elevation_m": None, "available": False, "cached": False, "detail": str(exc)}

    # ------------------------------------------------------------ Sites
    @app.get("/api/sites")
    def list_sites(
        q: str | None = None,
        group: str | None = None,
        user: dict[str, Any] | None = Depends(_resolve_current_user),
    ) -> list[dict[str, Any]]:
        admin_home = db.get_admin_home_site_id() if user is None else None
        return [
            _apply_site_home(st, user, admin_home)
            for st in db.list_sites(q=q, group=group)
            if can_read(user, st)
        ]

    @app.post("/api/sites", status_code=201)
    def create_site(body: SiteIn, user: dict[str, Any] = Depends(_require_user)) -> dict[str, Any]:
        _enforce_is_public_write(user, body.is_public)
        _enforce_user_quota(user, "sites", 1)
        data = body.model_dump()
        data["owner_id"] = int(user["id"])
        data["is_public"] = bool(body.is_public) if is_admin(user) else False
        if data["elevation_m"] is None and body.auto_elevation:
            try:
                data["elevation_m"] = round(dem.elevation(body.lat, body.lon), 2)
            except DemError as exc:
                raise HTTPException(status_code=502, detail=str(exc)) from exc
        created = db.create_site(data)
        if body.is_home:
            db.set_user_home_site(int(user["id"]), int(created["id"]))
            user = dict(user)
            user["home_site_id"] = int(created["id"])
        return _apply_site_home(created, user)

    @app.get("/api/sites/export-csv")
    def export_sites(
        format: CsvFormat = Query(default="extended"),
        q: str | None = None,
        group: str | None = None,
        user: dict[str, Any] | None = Depends(_resolve_current_user),
    ) -> PlainTextResponse:
        sites = [st for st in db.list_sites(q=q, group=group) if can_read(user, st)]
        content = export_sites_csv(sites, fmt=format)
        hdrs = {"Content-Disposition": f'attachment; filename="sites_{format}.csv"'}
        if any(not st.get("is_public") for st in sites):
            hdrs["Cache-Control"] = "private, no-store"
        return PlainTextResponse(
            content=content,
            media_type="text/csv; charset=utf-8",
            headers=hdrs,
        )

    @app.post("/api/sites/import-csv")
    async def import_sites_csv(
        request: Request,
        file: UploadFile | None = File(default=None),
        on_duplicate: Literal["skip", "update"] = Query(default="skip"),
        auto_elevation: bool = Query(default=False),
        user: dict[str, Any] = Depends(_require_user),
    ) -> dict[str, Any]:
        if file is not None:
            raw = await file.read()
        else:
            raw = await request.body()
        if not raw or not raw.strip():
            raise HTTPException(status_code=422, detail="CSV vazio")
        text = decode_csv_bytes(raw)
        try:
            detected, rows, errors = parse_sites_csv(text)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        owned_by_ci = {
            st["name"].strip().lower(): st
            for st in db.list_sites()
            if can_write(user, st)
        }
        new_unique_names: set[str] = set()
        for row in rows:
            key = row["name"].strip().lower()
            if key not in owned_by_ci:
                new_unique_names.add(key)
        _enforce_user_quota(user, "sites", len(new_unique_names))
        imported = 0
        updated = 0
        skipped = 0
        for row in rows:
            if row["elevation_m"] is None and auto_elevation:
                try:
                    row["elevation_m"] = round(dem.elevation(row["lat"], row["lon"]), 2)
                except DemError:
                    pass
            existing = owned_by_ci.get(row["name"].strip().lower())
            if existing:
                if on_duplicate == "update":
                    db.update_site(existing["id"], row)
                    updated += 1
                else:
                    skipped += 1
            else:
                created = db.create_site({**row, "owner_id": int(user["id"]), "is_public": False})
                owned_by_ci[created["name"].strip().lower()] = created
                imported += 1

        return {
            "format": detected,
            "imported": imported,
            "updated": updated,
            "skipped": skipped,
            "errors": errors,
        }

    @app.get("/api/sites/{site_id}")
    def get_site(
        site_id: int,
        user: dict[str, Any] | None = Depends(_resolve_current_user),
    ) -> dict[str, Any]:
        site = db.get_site(site_id)
        if not site or not can_read(user, site):
            raise HTTPException(status_code=404, detail="site não encontrado")
        admin_home = db.get_admin_home_site_id() if user is None else None
        return _apply_site_home(site, user, admin_home)

    @app.put("/api/sites/{site_id}")
    def update_site(
        site_id: int,
        body: SiteUpdate,
        user: dict[str, Any] = Depends(_require_user),
    ) -> dict[str, Any]:
        existing = db.get_site(site_id)
        if not existing or not can_write(user, existing):
            raise HTTPException(status_code=404, detail="site não encontrado")
        _enforce_is_public_write(user, body.is_public)
        data = body.model_dump(exclude_unset=True)
        site = db.update_site(site_id, data)
        if not site:
            raise HTTPException(status_code=404, detail="site não encontrado")
        return _apply_site_home(site, user)

    @app.delete("/api/sites/{site_id}")
    def delete_site(site_id: int, user: dict[str, Any] = Depends(_require_user)) -> dict[str, Any]:
        existing = db.get_site(site_id)
        if not existing or not can_write(user, existing):
            raise HTTPException(status_code=404, detail="site não encontrado")
        if not db.delete_site(site_id):
            raise HTTPException(status_code=404, detail="site não encontrado")
        return {"deleted": True, "id": site_id}

    @app.post("/api/sites/{site_id}/set-home")
    def set_home(site_id: int, user: dict[str, Any] = Depends(_require_user)) -> dict[str, Any]:
        site = db.get_site(site_id)
        if not site or not can_read(user, site):
            raise HTTPException(status_code=404, detail="site não encontrado")
        db.set_user_home_site(int(user["id"]), int(site_id))
        updated_user = dict(user)
        updated_user["home_site_id"] = int(site_id)
        return _apply_site_home(site, updated_user)

    # ------------------------------------------------------------ Presets
    @app.get("/api/presets")
    def list_presets(user: dict[str, Any] | None = Depends(_resolve_current_user)) -> list[dict[str, Any]]:
        return [_with_can_write(user, p) for p in db.list_presets() if can_read(user, p)]

    @app.post("/api/presets", status_code=201)
    def create_preset(body: PresetIn, user: dict[str, Any] = Depends(_require_user)) -> dict[str, Any]:
        _enforce_is_public_write(user, body.is_public)
        data = body.model_dump()
        data["owner_id"] = int(user["id"])
        data["is_public"] = bool(body.is_public) if is_admin(user) else False
        try:
            return _with_can_write(user, db.create_preset(data))
        except sqlite3.IntegrityError as exc:
            raise HTTPException(status_code=409, detail="já existe preset com esse nome") from exc

    @app.put("/api/presets/{preset_id}")
    def update_preset(
        preset_id: int,
        body: PresetUpdate,
        user: dict[str, Any] = Depends(_require_user),
    ) -> dict[str, Any]:
        existing = db.get_preset(preset_id)
        if not existing or not can_write(user, existing):
            raise HTTPException(status_code=404, detail="preset não encontrado")
        _enforce_is_public_write(user, body.is_public)
        try:
            preset = db.update_preset(preset_id, body.model_dump(exclude_unset=True))
        except sqlite3.IntegrityError as exc:
            raise HTTPException(status_code=409, detail="já existe preset com esse nome") from exc
        if not preset:
            raise HTTPException(status_code=404, detail="preset não encontrado")
        return _with_can_write(user, preset)

    @app.delete("/api/presets/{preset_id}")
    def delete_preset(preset_id: int, user: dict[str, Any] = Depends(_require_user)) -> dict[str, Any]:
        existing = db.get_preset(preset_id)
        if not existing or not can_write(user, existing):
            raise HTTPException(status_code=404, detail="preset não encontrado")
        if not db.delete_preset(preset_id):
            raise HTTPException(status_code=404, detail="preset não encontrado")
        return {"deleted": True, "id": preset_id}

    # ------------------------------------------------------------ Links
    def _resolve_link_endpoints(
        body: LinkCalcIn,
        *,
        viewer: dict[str, Any] | None = None,
        enforce_fk_access: bool = False,
    ) -> tuple[Site, Site, dict[str, Any]]:
        tx_lat, tx_lon, tx_name = body.tx_lat, body.tx_lon, body.tx_name
        rx_lat, rx_lon, rx_name = body.rx_lat, body.rx_lon, body.rx_name
        if body.tx_site_id is not None:
            s = db.get_site(body.tx_site_id)
            if not s or (enforce_fk_access and not can_read(viewer, s)):
                raise HTTPException(status_code=404, detail="tx_site_id não encontrado")
            tx_lat, tx_lon = s["lat"], s["lon"]
            tx_name = tx_name or s["name"]
        if body.rx_site_id is not None:
            s = db.get_site(body.rx_site_id)
            if not s or (enforce_fk_access and not can_read(viewer, s)):
                raise HTTPException(status_code=404, detail="rx_site_id não encontrado")
            rx_lat, rx_lon = s["lat"], s["lon"]
            rx_name = rx_name or s["name"]
        if tx_lat is None or tx_lon is None or rx_lat is None or rx_lon is None:
            raise HTTPException(status_code=422, detail="informe tx_site_id/rx_site_id ou coordenadas lat/lon")
        tx = Site(tx_lat, tx_lon, body.tx_antenna_height_m, name=tx_name)
        rx = Site(rx_lat, rx_lon, body.rx_antenna_height_m, name=rx_name)
        meta = {
            "tx_lat": tx_lat, "tx_lon": tx_lon, "tx_name": tx_name,
            "rx_lat": rx_lat, "rx_lon": rx_lon, "rx_name": rx_name,
        }
        return tx, rx, meta

    def _build_link_pattern(
        antenna_id: int | None,
        antenna_type: str | None,
        auto_align: bool,
        manual_az_deg: float,
        link_az_deg: float,
        tilt_deg_opt: float | None,
        legacy_tilt_deg: float,
        side_label: str,
        *,
        viewer: dict[str, Any] | None = None,
        enforce_fk_access: bool = False,
    ):
        eff_tilt = tilt_deg_opt if tilt_deg_opt is not None else legacy_tilt_deg
        has_explicit_tilt = (tilt_deg_opt is not None) or (abs(legacy_tilt_deg) > 1e-9)
        if antenna_id is not None:
            ant = db.get_antenna(antenna_id)
            if not ant or (enforce_fk_access and not can_read(viewer, ant)):
                raise HTTPException(status_code=404, detail=f"{side_label}_antenna_id={antenna_id} não encontrado")
            # NB4: auto_align=True alinha azimute horizontal no enlace mas mantém avaliação do plano vertical!
            return CustomAntPattern(
                azimuth_deg=link_az_deg if auto_align else manual_az_deg,
                tilt_deg=eff_tilt,
                h_atten_db=tuple(float(x) for x in ant["h_atten_db"]),
                v_atten_db=tuple(float(x) for x in ant["v_atten_db"]) if ant["v_atten_db"] is not None else None,
            )
        if antenna_type:
            return make_antenna(
                antenna_type,
                azimuth_deg=link_az_deg if auto_align else manual_az_deg,
                tilt_deg=eff_tilt,
            )
        return None

    def _run_link(
        body: LinkCalcIn,
        *,
        viewer: dict[str, Any] | None = None,
        enforce_fk_access: bool = False,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        tx, rx, meta = _resolve_link_endpoints(body, viewer=viewer, enforce_fk_access=enforce_fk_access)
        az_tx_to_rx = azimuth_tn(tx.lat, tx.lon, rx.lat, rx.lon)
        az_rx_to_tx = azimuth_tn(rx.lat, rx.lon, tx.lat, tx.lon)
        tx_pat = _build_link_pattern(
            body.tx_antenna_id,
            body.tx_antenna_type,
            body.tx_auto_align,
            body.tx_antenna_azimuth_deg,
            az_tx_to_rx,
            body.tx_tilt_deg,
            body.tx_antenna_tilt_deg,
            "tx",
            viewer=viewer,
            enforce_fk_access=enforce_fk_access,
        )
        rx_pat = _build_link_pattern(
            body.rx_antenna_id,
            body.rx_antenna_type,
            body.rx_auto_align,
            body.rx_antenna_azimuth_deg,
            az_rx_to_tx,
            body.rx_tilt_deg,
            body.rx_antenna_tilt_deg,
            "rx",
            viewer=viewer,
            enforce_fk_access=enforce_fk_access,
        )
        sens_dbm = body.rx_sensitivity_dbm
        if sens_dbm is None:
            if body.rx_sensitivity_uv is None:
                raise HTTPException(status_code=422, detail="informe rx_sensitivity_dbm ou rx_sensitivity_uv")
            sens_dbm = uv_to_dbm(body.rx_sensitivity_uv)
        lp = LinkParams(
            freq_mhz=body.freq_mhz,
            tx_power_w=body.tx_power_w,
            tx_line_loss_db=body.tx_line_loss_db,
            tx_antenna_gain_dbi=body.tx_antenna_gain_dbi,
            rx_antenna_gain_dbi=body.rx_antenna_gain_dbi,
            rx_line_loss_db=body.rx_line_loss_db,
            rx_sensitivity_dbm=sens_dbm,
            rx_sensitivity_uv=None,
            reliability_pct=body.reliability_pct,
            use_two_rays=body.use_two_rays,
            step_m=body.step_m,
            tx_pattern=tx_pat,
            rx_pattern=rx_pat,
        )
        try:
            res = engine.compute_link(tx, rx, lp)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except DemError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        out = _serialize_link_result(res, meta['tx_lat'], meta['tx_lon'], meta['rx_lat'], meta['rx_lon'])
        if body.clutter_enabled:
            cc = ClutterClient(eff_clutter_dir, offline=offline)
            tx_cls, tx_miss = cc.sample_class(tx.lat, tx.lon)
            rx_cls, rx_miss = cc.sample_class(rx.lat, rx.lon)
            tx_cl = clutter_terminal_loss_db(
                tx_cls, tx.antenna_height_m, body.freq_mhz, body.clutter_loss_table, body.clutter_h_ref_table
            )
            rx_cl = clutter_terminal_loss_db(
                rx_cls, rx.antenna_height_m, body.freq_mhz, body.clutter_loss_table, body.clutter_h_ref_table
            )
            total_cl = round(tx_cl + rx_cl, 3)
            out["clutter_enabled"] = True
            out["clutter_loss_db"] = total_cl
            out["clutter_tx_loss_db"] = round(tx_cl, 3)
            out["clutter_rx_loss_db"] = round(rx_cl, 3)
            out["clutter_tx_class"] = int(tx_cls)
            out["clutter_rx_class"] = int(rx_cls)
            out["clutter_tx_label"] = CLUTTER_CLASS_LABELS.get(int(tx_cls), f"Classe {tx_cls}")
            out["clutter_rx_label"] = CLUTTER_CLASS_LABELS.get(int(rx_cls), f"Classe {rx_cls}")
            out["clutter_source"] = CLUTTER_SOURCE_LABEL
            out["total_path_loss_db"] = round(float(out["total_path_loss_db"]) + total_cl, 3)
            new_rx_dbm = round(float(out["received_dbm"]) - total_cl, 3)
            out["received_dbm"] = new_rx_dbm
            out["received_uv"] = round(dbm_to_uv(new_rx_dbm), 4)
            out["fade_margin_db"] = round(float(out["fade_margin_db"]) - total_cl, 3)
            if tx_miss or rx_miss:
                out.setdefault("warnings", []).append(
                    "Dados de clutter indisponíveis no cache local (modo offline) para um ou mais terminais; perda de clutter aplicada apenas onde disponível."
                )
        attach_field_verdict(out)
        return out, meta

    @app.post("/api/links/calculate")
    def calculate_link(body: LinkCalcIn, request: Request, user: dict[str, Any] = Depends(_require_user)) -> dict[str, Any]:
        _enforce_heavy_rate_limit(request, user, "links_calc")
        result, meta = _run_link(body, viewer=user, enforce_fk_access=True)
        return {**meta, "result": result}

    @app.get("/api/links")
    def list_links(
        q: str | None = None,
        freq_min: float | None = None,
        freq_max: float | None = None,
        user: dict[str, Any] | None = Depends(_resolve_current_user),
    ) -> list[dict[str, Any]]:
        links = [_with_can_write(user, lk) for lk in db.list_links(q=q, freq_min=freq_min, freq_max=freq_max) if can_read(user, lk)]
        for lk in links:
            _ensure_link_verdict(lk)
        return links

    @app.post("/api/links", status_code=201)
    def create_link(body: LinkSaveIn, user: dict[str, Any] = Depends(_require_user)) -> dict[str, Any]:
        _enforce_is_public_write(user, body.is_public)
        _enforce_user_quota(user, "links", 1)
        result, meta = _run_link(body, viewer=user, enforce_fk_access=True)
        summary = {k: v for k, v in result.items() if k != "profile"}
        return _with_can_write(user, _ensure_link_verdict(db.create_link({
            "name": body.name,
            "description": body.description,
            "tx_site_id": body.tx_site_id,
            "rx_site_id": body.rx_site_id,
            "tx_antenna_id": body.tx_antenna_id,
            "rx_antenna_id": body.rx_antenna_id,
            "tx_name": meta["tx_name"],
            "tx_lat": meta["tx_lat"],
            "tx_lon": meta["tx_lon"],
            "tx_antenna_height_m": body.tx_antenna_height_m,
            "rx_name": meta["rx_name"],
            "rx_lat": meta["rx_lat"],
            "rx_lon": meta["rx_lon"],
            "rx_antenna_height_m": body.rx_antenna_height_m,
            "freq_mhz": body.freq_mhz,
            "params": body.model_dump(),
            "result": summary,
            "owner_id": int(user["id"]),
            "is_public": bool(body.is_public) if is_admin(user) else False,
        })))

    @app.post("/api/links/export.pdf")
    def export_link_pdf_ad_hoc(body: LinkPdfIn, request: Request, user: dict[str, Any] = Depends(_require_user)) -> Response:
        _enforce_heavy_rate_limit(request, user, "pdf")
        try:
            map_img = decode_and_validate_map_image(body.map_image_base64)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        result, meta = _run_link(body, viewer=user, enforce_fk_access=True)
        tx_ant_name = db.get_antenna(body.tx_antenna_id)["name"] if body.tx_antenna_id and db.get_antenna(body.tx_antenna_id) else None
        rx_ant_name = db.get_antenna(body.rx_antenna_id)["name"] if body.rx_antenna_id and db.get_antenna(body.rx_antenna_id) else None
        pdf_bytes = build_link_pdf(
            name=body.name or "Enlace Ponto-a-Ponto",
            meta=meta,
            params=body.model_dump(),
            result=result,
            profile=result.get("profile"),
            tx_antenna_name=tx_ant_name,
            rx_antenna_name=rx_ant_name,
            map_img=map_img,
        )
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={
                "Content-Disposition": 'attachment; filename="enlace.pdf"',
                "Cache-Control": "private, no-store",
            },
        )

    @app.get("/api/links/{link_id}")
    def get_link(link_id: int, user: dict[str, Any] | None = Depends(_resolve_current_user)) -> dict[str, Any]:
        link = db.get_link(link_id)
        if not link or not can_read(user, link):
            raise HTTPException(status_code=404, detail="enlace não encontrado")
        return _with_can_write(user, _ensure_link_verdict(link))

    @app.put("/api/links/{link_id}")
    def update_link(link_id: int, body: LinkSaveIn, user: dict[str, Any] = Depends(_require_user)) -> dict[str, Any]:
        existing = db.get_link(link_id)
        if not existing or not can_write(user, existing):
            raise HTTPException(status_code=404, detail="enlace não encontrado")
        _enforce_is_public_write(user, body.is_public)
        result, meta = _run_link(body, viewer=user, enforce_fk_access=True)
        summary = {k: v for k, v in result.items() if k != "profile"}
        updated = _ensure_link_verdict(db.update_link(link_id, {
            "name": body.name,
            "description": body.description,
            "tx_site_id": body.tx_site_id,
            "rx_site_id": body.rx_site_id,
            "tx_antenna_id": body.tx_antenna_id,
            "rx_antenna_id": body.rx_antenna_id,
            "tx_name": meta["tx_name"],
            "tx_lat": meta["tx_lat"],
            "tx_lon": meta["tx_lon"],
            "tx_antenna_height_m": body.tx_antenna_height_m,
            "rx_name": meta["rx_name"],
            "rx_lat": meta["rx_lat"],
            "rx_lon": meta["rx_lon"],
            "rx_antenna_height_m": body.rx_antenna_height_m,
            "freq_mhz": body.freq_mhz,
            "params": body.model_dump(),
            "result": summary,
            "is_public": body.is_public,
        }))
        assert updated is not None
        return _with_can_write(user, updated)

    @app.delete("/api/links/{link_id}")
    def delete_link(link_id: int, user: dict[str, Any] = Depends(_require_user)) -> dict[str, Any]:
        existing = db.get_link(link_id)
        if not existing or not can_write(user, existing):
            raise HTTPException(status_code=404, detail="enlace não encontrado")
        if not db.delete_link(link_id):
            raise HTTPException(status_code=404, detail="enlace não encontrado")
        return {"deleted": True, "id": link_id}

    def _export_saved_link_pdf(
        link_id: int,
        map_image_base64: str | None = None,
        *,
        viewer: dict[str, Any] | None = None,
    ) -> Response:
        link = db.get_link(link_id)
        if not link or not can_read(viewer, link):
            raise HTTPException(status_code=404, detail="enlace não encontrado")
        try:
            map_img = decode_and_validate_map_image(map_image_base64)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        params = dict(link.get("params") or {})
        meta = {
            "tx_lat": link["tx_lat"], "tx_lon": link["tx_lon"], "tx_name": link["tx_name"],
            "rx_lat": link["rx_lat"], "rx_lon": link["rx_lon"], "rx_name": link["rx_name"],
        }
        result = dict(link.get("result") or {})
        profile: list[dict[str, Any]] | None = None
        try:
            calc_in = LinkCalcIn(**{**params, "tx_lat": link["tx_lat"], "tx_lon": link["tx_lon"], "rx_lat": link["rx_lat"], "rx_lon": link["rx_lon"]})
            recalc, _ = _run_link(calc_in)
            result = recalc
            profile = recalc.get("profile")
        except Exception:
            # Degradação graciosa se offline sem tile DEM (nunca 500 — P2)
            profile = None
        attach_field_verdict(result)
        tx_aid = link.get("tx_antenna_id") or params.get("tx_antenna_id")
        rx_aid = link.get("rx_antenna_id") or params.get("rx_antenna_id")
        tx_ant_name = db.get_antenna(int(tx_aid))["name"] if tx_aid and db.get_antenna(int(tx_aid)) else None
        rx_ant_name = db.get_antenna(int(rx_aid))["name"] if rx_aid and db.get_antenna(int(rx_aid)) else None
        pdf_bytes = build_link_pdf(
            name=link["name"],
            meta=meta,
            params=params,
            result=result,
            profile=profile,
            tx_antenna_name=tx_ant_name,
            rx_antenna_name=rx_ant_name,
            map_img=map_img,
        )
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers=_private_headers(link, {"Content-Disposition": f'attachment; filename="enlace_{link_id}.pdf"'}),
        )

    @app.get("/api/links/{link_id}/export.pdf")
    def get_saved_link_pdf(
        link_id: int,
        request: Request,
        user: dict[str, Any] | None = Depends(_resolve_current_user),
    ) -> Response:
        _enforce_heavy_rate_limit(request, user, "pdf")
        return _export_saved_link_pdf(link_id, None, viewer=user)

    @app.post("/api/links/{link_id}/export.pdf")
    def post_saved_link_pdf(
        link_id: int,
        request: Request,
        body: PdfMapIn | None = None,
        user: dict[str, Any] = Depends(_require_user),
    ) -> Response:
        _enforce_heavy_rate_limit(request, user, "pdf")
        return _export_saved_link_pdf(link_id, body.map_image_base64 if body else None, viewer=user)

    # ------------------------------------------------------------ Coverages & Jobs
    @app.post("/api/coverages/jobs", status_code=202)
    def create_coverage_job(
        body: CoverageJobIn,
        request: Request,
        user: dict[str, Any] = Depends(_require_user),
    ) -> dict[str, Any]:
        _enforce_heavy_rate_limit(request, user, "coverage_job")
        if body.replace_coverage_id is None:
            _enforce_user_quota(user, "coverages", 1)
        if body.resolution not in RESOLUTION_PRESETS:
            raise HTTPException(status_code=422, detail="resolução inválida")
        if not resolution_allowed(body.resolution, user):
            raise HTTPException(
                status_code=403,
                detail=f"resolução '{body.resolution}' restrita a administradores (máximo permitido: '{resolve_user_max_resolution()}')",
            )
        _enforce_is_public_write(user, body.is_public)
        lat, lon, site_name = body.lat, body.lon, body.site_name
        if body.site_id is not None:
            s = db.get_site(body.site_id)
            if not s or not can_read(user, s):
                raise HTTPException(status_code=404, detail="site_id não encontrado")
            lat, lon = s["lat"], s["lon"]
            site_name = site_name or s["name"]
        if lat is None or lon is None:
            raise HTTPException(status_code=422, detail="informe site_id ou lat/lon")
        req_dict = body.model_dump()
        req_dict["lat"] = lat
        req_dict["lon"] = lon
        req_dict["site_name"] = site_name
        req_dict["is_public"] = bool(body.is_public) if is_admin(user) else False
        if body.tilt_deg is not None:
            req_dict["antenna_tilt_deg"] = float(body.tilt_deg)
        if body.replace_coverage_id is not None:
            rep = db.get_coverage(body.replace_coverage_id)
            if not rep or not can_write(user, rep):
                raise HTTPException(status_code=404, detail=f"replace_coverage_id={body.replace_coverage_id} não encontrado")
        if body.antenna_id is not None:
            ant = db.get_antenna(body.antenna_id)
            if not ant or not can_read(user, ant):
                raise HTTPException(status_code=404, detail=f"antenna_id={body.antenna_id} não encontrado")
            req_dict["custom_h_atten"] = ant["h_atten_db"]
            req_dict["custom_v_atten"] = ant["v_atten_db"]
        try:
            if eff_auth_mode == "multiuser":
                job = _get_jobs().submit(
                    req_dict,
                    owner_id=int(user["id"]),
                    is_admin=is_admin(user),
                    max_active_per_user=job_max_per_user,
                    max_global_active=job_max_global,
                )
            else:
                job = _get_jobs().submit(req_dict, owner_id=int(user["id"]), is_admin=True)
        except JobConcurrencyLimitError as exc:
            raise HTTPException(status_code=429, detail=str(exc)) from exc
        return job.to_dict()

    @app.get("/api/coverages/jobs/{job_id}")
    def get_coverage_job(
        job_id: str,
        user: dict[str, Any] = Depends(_require_user),
    ) -> dict[str, Any]:
        st = _get_jobs().get(job_id, viewer_id=int(user["id"]), is_admin=is_admin(user))
        if not st:
            raise HTTPException(status_code=404, detail="job não encontrado")
        return st

    @app.post("/api/coverages/jobs/{job_id}/cancel")
    def cancel_coverage_job(
        job_id: str,
        user: dict[str, Any] = Depends(_require_user),
    ) -> dict[str, Any]:
        st = _get_jobs().cancel(job_id, viewer_id=int(user["id"]), is_admin=is_admin(user))
        if not st:
            raise HTTPException(status_code=404, detail="job não encontrado")
        return st

    @app.get("/api/coverages")
    def list_coverages(
        q: str | None = None,
        min_freq_mhz: float | None = Query(default=None, gt=0),
        max_freq_mhz: float | None = Query(default=None, gt=0),
        user: dict[str, Any] | None = Depends(_resolve_current_user),
    ) -> list[dict[str, Any]]:
        if min_freq_mhz is not None and max_freq_mhz is not None and min_freq_mhz > max_freq_mhz:
            raise HTTPException(
                status_code=422,
                detail="min_freq_mhz deve ser menor ou igual a max_freq_mhz",
            )
        return [_with_can_write(user, c) for c in db.list_coverages(q=q, min_freq_mhz=min_freq_mhz, max_freq_mhz=max_freq_mhz) if can_read(user, c)]

    # ------------------------------------------------------------ Combined Coverages (C1–C5, registradas ANTES de /{coverage_id})
    def _safe_combined_grid(
        combined_id: int,
        *,
        viewer: dict[str, Any] | None = None,
        require_write: bool = False,
    ) -> tuple[dict[str, Any], Path]:
        comb = db.get_combined_coverage(combined_id)
        if not comb or (require_write and not can_write(viewer, comb)) or (not require_write and not can_read(viewer, comb)):
            raise HTTPException(status_code=404, detail="cobertura combinada não encontrada")
        try:
            p = db.resolve_combined_file(comb["grid_relpath"])
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if not p.is_file():
            raise HTTPException(status_code=404, detail="arquivo da cobertura combinada ausente em disco")
        return comb, p

    @app.post("/api/coverages/combine", status_code=201)
    def combine_coverages_endpoint(
        body: CoverageCombineIn,
        request: Request,
        user: dict[str, Any] = Depends(_require_user),
    ) -> dict[str, Any]:
        _enforce_heavy_rate_limit(request, user, "combine")
        _enforce_is_public_write(user, body.is_public)
        _enforce_user_quota(user, "combined", 1)
        # Validar IDs únicos (rejeitar [1, 1] ou < 2 ou > MAX_COMBINED_SOURCES)
        seen: set[int] = set()
        unique_ids: list[int] = []
        for cid in body.coverage_ids:
            if cid in seen:
                raise HTTPException(
                    status_code=422,
                    detail=f"cobertura duplicada na seleção (id={cid}); selecione IDs distintos",
                )
            seen.add(cid)
            unique_ids.append(cid)
        if len(unique_ids) < 2:
            raise HTTPException(status_code=422, detail="selecione ao menos 2 coberturas distintas")
        if len(unique_ids) > MAX_COMBINED_SOURCES:
            raise HTTPException(
                status_code=422,
                detail=f"máximo de {MAX_COMBINED_SOURCES} coberturas por combinação",
            )

        sources: list[dict[str, Any]] = []
        snapshot: list[dict[str, Any]] = []
        for cid in unique_ids:
            cov = db.get_coverage(cid)
            if not cov or not can_read(user, cov):
                raise HTTPException(status_code=404, detail=f"cobertura id={cid} não encontrada")
            try:
                grid_path = db.resolve_coverage_file(cov["grid_relpath"])
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            if not grid_path.is_file():
                raise HTTPException(
                    status_code=422,
                    detail=f"arquivo grid.npz ausente para a cobertura '{cov['name']}' (id={cid})",
                )
            snap_item = {
                "id": cov["id"],
                "name": cov["name"],
                "site_name": cov["site_name"],
                "lat": cov["lat"],
                "lon": cov["lon"],
                "freq_mhz": cov["freq_mhz"],
                "max_range_km": cov["max_range_km"],
                "total_area_km2": cov["total_area_km2"],
            }
            snapshot.append(snap_item)
            sources.append({**snap_item, "grid_path": grid_path})

        try:
            res = combine_coverage_grids(sources)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        folder_name = uuid.uuid4().hex[:12]
        db.combined_dir.mkdir(parents=True, exist_ok=True)
        tmp_dir = db.combined_dir / f".tmp_{folder_name}"
        final_dir = db.combined_dir / folder_name
        tmp_dir.mkdir(parents=True, exist_ok=True)
        try:
            np.savez_compressed(
                str(tmp_dir / "combined_grid.npz"),
                combined_class=res["combined_class"],
                overlap_count=res["overlap_count"],
                best_rx_dbm=res["best_rx_dbm"],
                north=np.float64(res["bounds"]["north"]),
                south=np.float64(res["bounds"]["south"]),
                east=np.float64(res["bounds"]["east"]),
                west=np.float64(res["bounds"]["west"]),
            )
            os.replace(tmp_dir, final_dir)
        except BaseException:
            shutil.rmtree(tmp_dir, ignore_errors=True)
            raise

        eff_pub = bool(body.is_public) if is_admin(user) else False
        if eff_pub:
            _check_combined_public_components(unique_ids)
        comb_name = (body.name or "").strip() or f"Combinação ({len(unique_ids)} coberturas)"
        return _with_can_write(user, db.create_combined_coverage({
            "owner_id": int(user["id"]),
            "is_public": eff_pub,
            "name": comb_name,
            "mode": body.mode,
            "coverage_ids": unique_ids,
            "sources": snapshot,
            "north": res["bounds"]["north"],
            "south": res["bounds"]["south"],
            "east": res["bounds"]["east"],
            "west": res["bounds"]["west"],
            "area_weak_km2": res["area_weak_km2"],
            "area_strong_km2": res["area_strong_km2"],
            "area_total_km2": res["area_total_km2"],
            "area_overlap_2plus_km2": res["area_overlap_2plus_km2"],
            "individual_max_total_km2": res["individual_max_total_km2"],
            "gain_km2": res["gain_km2"],
            "warnings": res["warnings"],
            "weak_color": body.weak_color,
            "strong_color": body.strong_color,
            "opacity": body.opacity,
            "grid_relpath": f"{folder_name}/combined_grid.npz",
        }))

    @app.get("/api/coverages/combined")
    def list_combined_coverages(
        user: dict[str, Any] | None = Depends(_resolve_current_user),
    ) -> list[dict[str, Any]]:
        return [_with_can_write(user, c) for c in db.list_combined_coverages() if can_read(user, c)]

    @app.get("/api/coverages/combined/{combined_id}")
    def get_combined_coverage(
        combined_id: int,
        user: dict[str, Any] | None = Depends(_resolve_current_user),
    ) -> dict[str, Any]:
        comb = db.get_combined_coverage(combined_id)
        if not comb or not can_read(user, comb):
            raise HTTPException(status_code=404, detail="cobertura combinada não encontrada")
        return _with_can_write(user, comb)

    @app.delete("/api/coverages/combined/{combined_id}")
    def delete_combined_coverage(
        combined_id: int,
        user: dict[str, Any] = Depends(_require_user),
    ) -> dict[str, Any]:
        existing = db.get_combined_coverage(combined_id)
        if not existing or not can_write(user, existing):
            raise HTTPException(status_code=404, detail="cobertura combinada não encontrada")
        if not db.delete_combined_coverage(combined_id):
            raise HTTPException(status_code=404, detail="cobertura combinada não encontrada")
        return {"deleted": True, "id": combined_id}

    @app.get("/api/coverages/combined/{combined_id}/overlay.png")
    def get_combined_overlay(
        combined_id: int,
        mode: Literal["best_signal", "overlap"] | None = Query(default=None),
        show_weak: bool = Query(default=True),
        show_strong: bool = Query(default=True),
        user: dict[str, Any] | None = Depends(_resolve_current_user),
    ) -> Response:
        comb, grid_path = _safe_combined_grid(combined_id, viewer=user)
        eff_mode = mode or comb.get("mode", "best_signal")
        png_bytes = render_combined_overlay_from_npz(
            grid_path=grid_path,
            mode=eff_mode,
            weak_color=comb.get("weak_color", "#ffff00"),
            strong_color=comb.get("strong_color", "#00ff00"),
            opacity=float(comb.get("opacity", 0.55)),
            show_weak=show_weak,
            show_strong=show_strong,
        )
        return Response(content=png_bytes, media_type="image/png", headers=_private_headers(comb))

    @app.get("/api/coverages/combined/{combined_id}/export.kmz")
    def get_combined_kmz(
        combined_id: int,
        mode: Literal["best_signal", "overlap"] | None = Query(default=None),
        show_weak: bool = Query(default=True),
        show_strong: bool = Query(default=True),
        user: dict[str, Any] | None = Depends(_resolve_current_user),
    ) -> Response:
        comb, grid_path = _safe_combined_grid(combined_id, viewer=user)
        eff_mode = mode or comb.get("mode", "best_signal")
        png_bytes = render_combined_overlay_from_npz(
            grid_path=grid_path,
            mode=eff_mode,
            weak_color=comb.get("weak_color", "#ffff00"),
            strong_color=comb.get("strong_color", "#00ff00"),
            opacity=float(comb.get("opacity", 0.55)),
            show_weak=show_weak,
            show_strong=show_strong,
        )
        kmz_bytes = build_combined_kmz_bytes(
            name=comb["name"],
            mode=eff_mode,
            bounds=comb["bounds"],
            sources_snapshot=comb["sources"],
            overlay_png_bytes=png_bytes,
        )
        return Response(
            content=kmz_bytes,
            media_type="application/vnd.google-earth.kmz",
            headers=_private_headers(
                comb,
                {"Content-Disposition": f'attachment; filename="combinacao_{combined_id}_{eff_mode}.kmz"'},
            ),
        )

    @app.patch("/api/coverages/combined/{combined_id}")
    def patch_combined_coverage(
        combined_id: int,
        body: CombinedPatchIn,
        user: dict[str, Any] = Depends(_require_user),
    ) -> dict[str, Any]:
        existing = db.get_combined_coverage(combined_id)
        if not existing or not can_write(user, existing):
            raise HTTPException(status_code=404, detail="cobertura combinada não encontrada")
        _enforce_is_public_write(user, body.is_public)
        if body.is_public is True:
            _check_combined_public_components(existing["coverage_ids"])
        updated = db.patch_combined_coverage(combined_id, name=body.name, mode=body.mode, is_public=body.is_public)
        if not updated:
            raise HTTPException(status_code=404, detail="cobertura combinada não encontrada")
        return _with_can_write(user, updated)

    @app.put("/api/coverages/combined/{combined_id}")
    def put_combined_coverage(
        combined_id: int,
        body: CoverageCombineIn,
        user: dict[str, Any] = Depends(_require_user),
    ) -> dict[str, Any]:
        existing = db.get_combined_coverage(combined_id)
        if not existing or not can_write(user, existing):
            raise HTTPException(status_code=404, detail="cobertura combinada não encontrada")
        _enforce_is_public_write(user, body.is_public)
        seen: set[int] = set()
        unique_ids: list[int] = []
        for cid in body.coverage_ids:
            if cid in seen:
                raise HTTPException(status_code=422, detail=f"cobertura duplicada na seleção (id={cid})")
            seen.add(cid)
            unique_ids.append(cid)
        if len(unique_ids) < 2 or len(unique_ids) > MAX_COMBINED_SOURCES:
            raise HTTPException(status_code=422, detail=f"selecione entre 2 e {MAX_COMBINED_SOURCES} coberturas distintas")

        sources: list[dict[str, Any]] = []
        snapshot: list[dict[str, Any]] = []
        for cid in unique_ids:
            cov = db.get_coverage(cid)
            if not cov or not can_read(user, cov):
                raise HTTPException(status_code=404, detail=f"cobertura id={cid} não encontrada")
            grid_path = db.resolve_coverage_file(cov["grid_relpath"])
            if not grid_path.is_file():
                raise HTTPException(status_code=422, detail=f"grid.npz ausente para cobertura id={cid}")
            snap_item = {
                "id": cov["id"], "name": cov["name"], "site_name": cov["site_name"],
                "lat": cov["lat"], "lon": cov["lon"], "freq_mhz": cov["freq_mhz"],
                "max_range_km": cov["max_range_km"], "total_area_km2": cov["total_area_km2"],
            }
            snapshot.append(snap_item)
            sources.append({**snap_item, "grid_path": grid_path})
        try:
            res = combine_coverage_grids(sources)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        folder_name = uuid.uuid4().hex[:12]
        db.combined_dir.mkdir(parents=True, exist_ok=True)
        tmp_dir = db.combined_dir / f".tmp_{folder_name}"
        final_dir = db.combined_dir / folder_name
        tmp_dir.mkdir(parents=True, exist_ok=True)
        try:
            np.savez_compressed(
                str(tmp_dir / "combined_grid.npz"),
                combined_class=res["combined_class"],
                overlap_count=res["overlap_count"],
                best_rx_dbm=res["best_rx_dbm"],
                north=np.float64(res["bounds"]["north"]),
                south=np.float64(res["bounds"]["south"]),
                east=np.float64(res["bounds"]["east"]),
                west=np.float64(res["bounds"]["west"]),
            )
            os.replace(tmp_dir, final_dir)
        except BaseException:
            shutil.rmtree(tmp_dir, ignore_errors=True)
            raise

        eff_pub = existing["is_public"] if body.is_public is None else bool(body.is_public)
        if eff_pub:
            _check_combined_public_components(unique_ids)
        comb_name = (body.name or "").strip() or existing["name"]
        replaced = db.replace_combined_coverage(combined_id, {
            "is_public": eff_pub,
            "name": comb_name, "mode": body.mode, "coverage_ids": unique_ids, "sources": snapshot,
            "north": res["bounds"]["north"], "south": res["bounds"]["south"],
            "east": res["bounds"]["east"], "west": res["bounds"]["west"],
            "area_weak_km2": res["area_weak_km2"], "area_strong_km2": res["area_strong_km2"],
            "area_total_km2": res["area_total_km2"], "area_overlap_2plus_km2": res["area_overlap_2plus_km2"],
            "individual_max_total_km2": res["individual_max_total_km2"], "gain_km2": res["gain_km2"],
            "warnings": res["warnings"], "weak_color": body.weak_color,
            "strong_color": body.strong_color, "opacity": body.opacity,
            "grid_relpath": f"{folder_name}/combined_grid.npz",
        })
        if replaced is None:
            shutil.rmtree(final_dir, ignore_errors=True)
            raise HTTPException(status_code=404, detail="cobertura combinada não encontrada")
        updated, old_grid_rel = replaced
        if old_grid_rel:
            base = db.combined_dir.resolve()
            old_folder = (base / Path(old_grid_rel).parent).resolve()
            if old_folder != base and old_folder != final_dir.resolve() and old_folder.is_relative_to(base):
                shutil.rmtree(old_folder, ignore_errors=True)
        return _with_can_write(user, updated)

    def _export_combined_pdf(
        combined_id: int,
        mode: Literal["best_signal", "overlap"] | None,
        map_image_base64: str | None,
        *,
        viewer: dict[str, Any] | None = None,
    ) -> Response:
        comb, grid_path = _safe_combined_grid(combined_id, viewer=viewer)
        try:
            map_img = decode_and_validate_map_image(map_image_base64)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        eff_mode = mode or comb.get("mode", "best_signal")
        png_bytes = render_combined_overlay_from_npz(
            grid_path=grid_path,
            mode=eff_mode,
            weak_color=comb.get("weak_color", "#ffff00"),
            strong_color=comb.get("strong_color", "#00ff00"),
            opacity=float(comb.get("opacity", 0.55)),
        )
        pop_data = load_population_json(grid_path.parent)
        pdf_bytes = build_combined_coverage_pdf(comb, eff_mode, png_bytes, map_img=map_img, population=pop_data)
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers=_private_headers(
                comb,
                {"Content-Disposition": f'attachment; filename="combinacao_{combined_id}_{eff_mode}.pdf"'},
            ),
        )

    @app.get("/api/coverages/combined/{combined_id}/export.pdf")
    def get_combined_pdf(
        combined_id: int,
        request: Request,
        mode: Literal["best_signal", "overlap"] | None = Query(default=None),
        user: dict[str, Any] | None = Depends(_resolve_current_user),
    ) -> Response:
        _enforce_heavy_rate_limit(request, user, "pdf")
        return _export_combined_pdf(combined_id, mode, None, viewer=user)

    @app.post("/api/coverages/combined/{combined_id}/export.pdf")
    def post_combined_pdf(
        combined_id: int,
        request: Request,
        body: PdfMapIn | None = None,
        mode: Literal["best_signal", "overlap"] | None = Query(default=None),
        user: dict[str, Any] = Depends(_require_user),
    ) -> Response:
        _enforce_heavy_rate_limit(request, user, "pdf")
        eff_mode = mode or (body.mode if body else None)
        return _export_combined_pdf(combined_id, eff_mode, body.map_image_base64 if body else None, viewer=user)

    @app.get("/api/coverages/combined/{combined_id}/population")
    def get_combined_population(
        combined_id: int,
        response: FastApiResponse,
        user: dict[str, Any] | None = Depends(_resolve_current_user),
    ) -> dict[str, Any]:
        comb, grid_path = _safe_combined_grid(combined_id, viewer=user)
        if not comb.get("is_public"):
            response.headers["Cache-Control"] = "private, no-store"
        pop = load_population_json(grid_path.parent)
        return {"calculated": pop is not None, "population": pop}

    @app.post("/api/coverages/combined/{combined_id}/population")
    def compute_combined_population(
        combined_id: int,
        request: Request,
        mode: Literal["best_signal", "overlap"] | None = Query(default=None),
        user: dict[str, Any] = Depends(_require_user),
    ) -> dict[str, Any]:
        _enforce_heavy_rate_limit(request, user, "population")
        comb, grid_path = _safe_combined_grid(combined_id, viewer=user, require_write=True)
        eff_mode = mode or comb.get("mode", "best_signal")
        try:
            pop = compute_population_for_combined(
                grid_path=grid_path,
                bounds=comb["bounds"],
                mode=eff_mode,
                cache_dir=eff_pop_dir,
                offline=offline,
            )
        except PopulationOfflineCacheMissError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except PopulationNoCountryError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except PopulationError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        save_population_json(grid_path.parent, pop)
        return {"calculated": True, "population": pop}

    @app.get("/api/coverages/{coverage_id}")
    def get_coverage(
        coverage_id: int,
        user: dict[str, Any] | None = Depends(_resolve_current_user),
    ) -> dict[str, Any]:
        cov = db.get_coverage(coverage_id)
        if not cov or not can_read(user, cov):
            raise HTTPException(status_code=404, detail="cobertura não encontrada")
        return _with_can_write(user, cov)

    @app.delete("/api/coverages/{coverage_id}")
    def delete_coverage(
        coverage_id: int,
        user: dict[str, Any] = Depends(_require_user),
    ) -> dict[str, Any]:
        existing = db.get_coverage(coverage_id)
        if not existing or not can_write(user, existing):
            raise HTTPException(status_code=404, detail="cobertura não encontrada")
        # A3: recusar DELETE em cobertura referenciada por combinação pública
        deps = db.find_public_combined_referencing_coverage(coverage_id)
        if deps:
            raise HTTPException(
                status_code=409,
                detail=f"cobertura referenciada por combinações públicas {deps}; remova ou despublique as combinações antes",
            )
        if not db.delete_coverage(coverage_id):
            raise HTTPException(status_code=404, detail="cobertura não encontrada")
        return {"deleted": True, "id": coverage_id}

    def _safe_coverage_file(
        coverage_id: int,
        field_name: str,
        *,
        viewer: dict[str, Any] | None = None,
        require_write: bool = False,
    ) -> tuple[dict[str, Any], Path]:
        cov = db.get_coverage(coverage_id)
        if not cov or (require_write and not can_write(viewer, cov)) or (not require_write and not can_read(viewer, cov)):
            raise HTTPException(status_code=404, detail="cobertura não encontrada")
        try:
            p = db.resolve_coverage_file(cov[field_name])
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if not p.exists() or not p.is_file():
            raise HTTPException(status_code=404, detail="arquivo da cobertura não encontrado")
        return cov, p

    @app.get("/api/coverages/{coverage_id}/overlay.png")
    def get_coverage_overlay(
        coverage_id: int,
        show_weak: bool = Query(default=True),
        show_strong: bool = Query(default=True),
        user: dict[str, Any] | None = Depends(_resolve_current_user),
    ) -> Response:
        if show_weak and show_strong:
            cov, p = _safe_coverage_file(coverage_id, "overlay_relpath", viewer=user)
            return FileResponse(str(p), media_type="image/png", headers=_private_headers(cov))
        cov, grid_p = _safe_coverage_file(coverage_id, "grid_relpath", viewer=user)
        params = cov.get("params") or {}
        png_bytes = render_overlay_from_grid(
            grid_p,
            show_weak=show_weak,
            show_strong=show_strong,
            weak_color=str(params.get("weak_color", "#ffff00")),
            strong_color=str(params.get("strong_color", "#00ff00")),
            opacity=float(params.get("opacity", 0.55)),
        )
        return Response(content=png_bytes, media_type="image/png", headers=_private_headers(cov))

    @app.get("/api/coverages/{coverage_id}/export.kmz")
    def get_coverage_kmz(
        coverage_id: int,
        user: dict[str, Any] | None = Depends(_resolve_current_user),
    ) -> FileResponse:
        cov, p = _safe_coverage_file(coverage_id, "kmz_relpath", viewer=user)
        return FileResponse(
            str(p),
            media_type="application/vnd.google-earth.kmz",
            filename=f"cobertura_{coverage_id}.kmz",
            headers=_private_headers(cov),
        )

    @app.patch("/api/coverages/{coverage_id}")
    def patch_coverage(
        coverage_id: int,
        body: CoveragePatchIn,
        user: dict[str, Any] = Depends(_require_user),
    ) -> dict[str, Any]:
        existing = db.get_coverage(coverage_id)
        if not existing or not can_write(user, existing):
            raise HTTPException(status_code=404, detail="cobertura não encontrada")
        _enforce_is_public_write(user, body.is_public)
        # A3: recusar is_public=0 em cobertura referenciada por combinação pública
        if body.is_public is False and existing.get("is_public"):
            deps = db.find_public_combined_referencing_coverage(coverage_id)
            if deps:
                raise HTTPException(
                    status_code=409,
                    detail=f"cobertura referenciada por combinações públicas {deps}; despublique as combinações antes",
                )
        updated = db.patch_coverage(coverage_id, name=body.name, description=body.description, is_public=body.is_public)
        if not updated:
            raise HTTPException(status_code=404, detail="cobertura não encontrada")
        return _with_can_write(user, updated)

    def _export_coverage_pdf(
        coverage_id: int,
        map_image_base64: str | None,
        *,
        viewer: dict[str, Any] | None = None,
    ) -> Response:
        cov, p = _safe_coverage_file(coverage_id, "overlay_relpath", viewer=viewer)
        try:
            map_img = decode_and_validate_map_image(map_image_base64)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        overlay_bytes = p.read_bytes()
        coords_info = None
        try:
            coords_info = parse_coordinate(f"{cov['lat']}, {cov['lon']}")
        except Exception:
            coords_info = None
        ant_name = None
        if cov.get("antenna_id"):
            ant_row = db.get_antenna(int(cov["antenna_id"]))
            if ant_row:
                ant_name = ant_row["name"]
        pop_data = load_population_json(p.parent)
        pdf_bytes = build_coverage_pdf(
            cov, overlay_bytes, map_img=map_img, coords_info=coords_info, antenna_name=ant_name, population=pop_data
        )
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers=_private_headers(cov, {"Content-Disposition": f'attachment; filename="cobertura_{coverage_id}.pdf"'}),
        )

    @app.get("/api/coverages/{coverage_id}/export.pdf")
    def get_coverage_pdf(
        coverage_id: int,
        request: Request,
        user: dict[str, Any] | None = Depends(_resolve_current_user),
    ) -> Response:
        _enforce_heavy_rate_limit(request, user, "pdf")
        return _export_coverage_pdf(coverage_id, None, viewer=user)

    @app.post("/api/coverages/{coverage_id}/export.pdf")
    def post_coverage_pdf(
        coverage_id: int,
        request: Request,
        body: PdfMapIn | None = None,
        user: dict[str, Any] = Depends(_require_user),
    ) -> Response:
        _enforce_heavy_rate_limit(request, user, "pdf")
        return _export_coverage_pdf(coverage_id, body.map_image_base64 if body else None, viewer=user)

    @app.get("/api/coverages/{coverage_id}/population")
    def get_coverage_population(
        coverage_id: int,
        response: FastApiResponse,
        user: dict[str, Any] | None = Depends(_resolve_current_user),
    ) -> dict[str, Any]:
        cov, p = _safe_coverage_file(coverage_id, "grid_relpath", viewer=user)
        if not cov.get("is_public"):
            response.headers["Cache-Control"] = "private, no-store"
        pop = load_population_json(p.parent)
        return {"calculated": pop is not None, "population": pop}

    @app.post("/api/coverages/{coverage_id}/population")
    def compute_coverage_population(
        coverage_id: int,
        request: Request,
        user: dict[str, Any] = Depends(_require_user),
    ) -> dict[str, Any]:
        _enforce_heavy_rate_limit(request, user, "population")
        cov, grid_path = _safe_coverage_file(coverage_id, "grid_relpath", viewer=user, require_write=True)
        try:
            pop = compute_population_for_coverage(
                grid_path=grid_path,
                bounds=cov["bounds"],
                weak_dbm=float(cov["weak_threshold_dbm"]),
                strong_dbm=float(cov["strong_threshold_dbm"]),
                cache_dir=eff_pop_dir,
                offline=offline,
            )
        except PopulationOfflineCacheMissError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except PopulationNoCountryError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except PopulationError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        save_population_json(grid_path.parent, pop)
        return {"calculated": True, "population": pop}

    @app.get("/api/cache/regional/status")
    def regional_cache_status(_user: dict[str, Any] = Depends(_require_user)) -> dict[str, Any]:
        return get_regional_cache_status(eff_clutter_dir, eff_pop_dir)

    @app.delete("/api/cache/regional/{kind}")
    def regional_cache_clear(
        kind: Literal["clutter", "population", "all"],
        _admin: dict[str, Any] = Depends(_require_admin),
    ) -> dict[str, Any]:
        return clear_regional_cache(kind, eff_clutter_dir, eff_pop_dir)

    @app.get("/api/coverages/{coverage_id}/sample")
    def get_coverage_sample(
        coverage_id: int,
        lat: float = Query(..., ge=-90.0, le=90.0),
        lon: float = Query(..., ge=-180.0, le=180.0),
        user: dict[str, Any] | None = Depends(_resolve_current_user),
    ) -> dict[str, Any]:
        _cov, p = _safe_coverage_file(coverage_id, "grid_relpath", viewer=user)
        return sample_coverage(p, lat, lon)

    # ------------------------------------------------------------ Antennas .ant (Marco 5 — A1–A6)
    @app.get("/api/antennas/builtins")
    def list_builtin_antennas() -> list[dict[str, Any]]:
        return builtin_antennas_payload()

    @app.get("/api/antennas")
    def list_antennas(user: dict[str, Any] | None = Depends(_resolve_current_user)) -> list[dict[str, Any]]:
        return [_with_can_write(user, a) for a in db.list_antennas() if can_read(user, a)]

    @app.post("/api/antennas/upload", status_code=201)
    async def upload_antenna(
        file: UploadFile = File(...),
        name: str | None = Form(default=None),
        description: str = Form(default=""),
        nominal_gain_dbi: float = Form(default=0.0),
        is_public: bool = Form(default=False),
        user: dict[str, Any] = Depends(_require_user),
    ) -> dict[str, Any]:
        _enforce_is_public_write(user, is_public)
        _enforce_user_quota(user, "antennas", 1)
        raw = await file.read(MAX_ANT_BYTES + 1)
        if len(raw) > MAX_ANT_BYTES:
            raise HTTPException(status_code=422, detail="arquivo .ant excede o limite máximo de 512 KB")
        try:
            parsed = parse_ant_bytes(raw, filename=file.filename or "antena.ant")
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        final_name = (name or "").strip() or Path(parsed["original_filename"]).stem or "Antena .ant"
        return _with_can_write(user, db.create_antenna({
            **parsed,
            "name": final_name,
            "description": description,
            "nominal_gain_dbi": float(nominal_gain_dbi),
            "owner_id": int(user["id"]),
            "is_public": bool(is_public) if is_admin(user) else False,
        }))

    @app.get("/api/antennas/{antenna_id:int}")
    def get_antenna(
        antenna_id: int,
        user: dict[str, Any] | None = Depends(_resolve_current_user),
    ) -> dict[str, Any]:
        ant = db.get_antenna(antenna_id)
        if not ant or not can_read(user, ant):
            raise HTTPException(status_code=404, detail="antena não encontrada")
        return _with_can_write(user, ant)

    @app.patch("/api/antennas/{antenna_id:int}")
    def patch_antenna(
        antenna_id: int,
        body: AntennaPatchIn,
        user: dict[str, Any] = Depends(_require_user),
    ) -> dict[str, Any]:
        existing = db.get_antenna(antenna_id)
        if not existing or not can_write(user, existing):
            raise HTTPException(status_code=404, detail="antena não encontrada")
        _enforce_is_public_write(user, body.is_public)
        ant = db.update_antenna(antenna_id, body.model_dump(exclude_unset=True))
        if not ant:
            raise HTTPException(status_code=404, detail="antena não encontrada")
        return _with_can_write(user, ant)

    @app.delete("/api/antennas/{antenna_id:int}")
    def delete_antenna(
        antenna_id: int,
        user: dict[str, Any] = Depends(_require_user),
    ) -> dict[str, Any]:
        existing = db.get_antenna(antenna_id)
        if not existing or not can_write(user, existing):
            raise HTTPException(status_code=404, detail="antena não encontrada")
        if not db.delete_antenna(antenna_id):
            raise HTTPException(status_code=404, detail="antena não encontrada")
        return {"deleted": True, "id": antenna_id}

    @app.get("/api/antennas/{antenna_id:int}/download.ant")
    def download_antenna_ant(
        antenna_id: int,
        user: dict[str, Any] | None = Depends(_resolve_current_user),
    ) -> Response:
        ant = db.get_antenna(antenna_id)
        if not ant or not can_read(user, ant):
            raise HTTPException(status_code=404, detail="antena não encontrada")
        text = serialize_ant_text(ant["h_atten_db"], ant["v_atten_db"], name=ant["name"])
        fname = f"antena_{antenna_id}.ant"
        return PlainTextResponse(
            content=text,
            media_type="text/plain; charset=utf-8",
            headers=_private_headers(ant, {"Content-Disposition": f'attachment; filename="{fname}"'}),
        )


    # ------------------------------------------------------------ Integração MeshMonitor (Marco 8)
    @app.get("/api/integrations/meshmonitor/config")
    def mm_get_config(_admin: dict[str, Any] = Depends(_require_admin)) -> dict[str, Any]:
        cfg = db.get_meshmonitor_config()
        return {**cfg, **token_store.status()}

    @app.put("/api/integrations/meshmonitor/config")
    def mm_put_config(body: MeshMonitorConfigIn, _admin: dict[str, Any] = Depends(_require_admin)) -> dict[str, Any]:
        patch = body.model_dump(exclude_none=True)
        cfg = db.save_meshmonitor_config(patch)
        mm_manager.notify_config_changed()
        return {**cfg, **token_store.status()}

    @app.put("/api/integrations/meshmonitor/token")
    def mm_put_token(body: MeshMonitorTokenIn, _admin: dict[str, Any] = Depends(_require_admin)) -> dict[str, Any]:
        try:
            return token_store.save_token(body.token)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.delete("/api/integrations/meshmonitor/token")
    def mm_delete_token(_admin: dict[str, Any] = Depends(_require_admin)) -> dict[str, Any]:
        return token_store.delete_token()

    @app.post("/api/integrations/meshmonitor/test")
    def mm_test(_admin: dict[str, Any] = Depends(_require_admin)) -> dict[str, Any]:
        try:
            return mm_manager.test_connection()
        except MeshMonitorError as exc:
            raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    @app.post("/api/integrations/meshmonitor/preview")
    def mm_preview(_admin: dict[str, Any] = Depends(_require_admin)) -> dict[str, Any]:
        try:
            return mm_manager.preview()
        except MeshMonitorError as exc:
            raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    @app.post("/api/integrations/meshmonitor/sync")
    def mm_sync(admin: dict[str, Any] = Depends(_require_admin)) -> dict[str, Any]:
        try:
            return mm_manager.run_sync(kind="manual", owner_id=int(admin["id"]))
        except MeshMonitorBusyError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except MeshMonitorError as exc:
            raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    @app.get("/api/integrations/meshmonitor/status")
    def mm_status(_admin: dict[str, Any] = Depends(_require_admin)) -> dict[str, Any]:
        cfg = db.get_meshmonitor_config()
        st = db.get_meshmonitor_status()
        return {
            **st,
            **token_store.status(),
            "sync_interval_min": cfg["sync_interval_min"],
            "is_running": mm_manager.is_running,
        }

    @app.get("/api/integrations/meshmonitor/links")
    def mm_links(source_id: str | None = None, _admin: dict[str, Any] = Depends(_require_admin)) -> list[dict[str, Any]]:
        if source_id is not None:
            try:
                source_id = validate_source_id(source_id)
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
        return db.list_meshmonitor_links(source_id=source_id)

    @app.get("/api/integrations/meshmonitor/force-include")
    def mm_force_include_list(
        source_id: str | None = None,
        _admin: dict[str, Any] = Depends(_require_admin),
    ) -> list[dict[str, Any]]:
        if source_id is not None:
            try:
                source_id = validate_source_id(source_id)
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
        else:
            source_id = db.get_meshmonitor_config()["source_id"]
        return db.list_meshmonitor_force_include(source_id=source_id)

    @app.post("/api/integrations/meshmonitor/force-include")
    def mm_force_include_add(
        body: MeshMonitorForceIncludeIn,
        _admin: dict[str, Any] = Depends(_require_admin),
    ) -> dict[str, Any]:
        source_id = body.source_id or db.get_meshmonitor_config()["source_id"]
        return db.add_meshmonitor_force_include(source_id, body.node_id)

    @app.delete("/api/integrations/meshmonitor/force-include/{node_id}")
    def mm_force_include_remove(
        node_id: str,
        source_id: str | None = Query(default=None),
        _admin: dict[str, Any] = Depends(_require_admin),
    ) -> dict[str, Any]:
        try:
            clean_node = validate_node_id(node_id)
            eff_source = validate_source_id(source_id) if source_id else db.get_meshmonitor_config()["source_id"]
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        removed = db.remove_meshmonitor_force_include(eff_source, clean_node)
        if not removed:
            raise HTTPException(status_code=404, detail="nó não está na lista de inclusão forçada")
        return {"ok": True, "source_id": eff_source, "node_id": clean_node}

    @app.get("/api/integrations/meshmonitor/ignored")
    def mm_ignored(source_id: str | None = None, _admin: dict[str, Any] = Depends(_require_admin)) -> list[dict[str, Any]]:
        if source_id is not None:
            try:
                source_id = validate_source_id(source_id)
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
        return db.list_meshmonitor_ignored(source_id=source_id)

    @app.post("/api/integrations/meshmonitor/links/{node_id}/unignore")
    def mm_unignore(
        node_id: str,
        source_id: str | None = Query(default=None),
        body: MeshMonitorUnignoreIn | None = None,
        _admin: dict[str, Any] = Depends(_require_admin),
    ) -> dict[str, Any]:
        eff_source = source_id or (body.source_id if body else None) or db.get_meshmonitor_config()["source_id"]
        try:
            eff_source = validate_source_id(eff_source)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        updated = db.unignore_meshmonitor_link(eff_source, node_id)
        if not updated:
            raise HTTPException(status_code=404, detail="vínculo MeshMonitor não encontrado")
        return updated

    @app.post("/api/integrations/meshmonitor/links/{node_id}/reset-manual")
    def mm_reset_manual(
        node_id: str,
        source_id: str | None = Query(default=None),
        body: MeshMonitorResetManualIn | None = None,
        _admin: dict[str, Any] = Depends(_require_admin),
    ) -> dict[str, Any]:
        eff_source = source_id or (body.source_id if body else None) or db.get_meshmonitor_config()["source_id"]
        try:
            eff_source = validate_source_id(eff_source)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        fields = body.fields if body else None
        updated = db.reset_manual_meshmonitor_link(eff_source, node_id, fields=fields)
        if not updated:
            raise HTTPException(status_code=404, detail="vínculo MeshMonitor não encontrado")
        return updated

    # ------------------------------------------------------------ SPA static_app (F1)
    resolved_static = (
        Path(static_dir).resolve()
        if static_dir is not None
        else (Path(__file__).resolve().parent / "static_app").resolve()
    )

    def _serve_spa(full_path: str) -> Response:
        clean = full_path.lstrip("/")
        if clean == "api" or clean.startswith("api/"):
            raise HTTPException(status_code=404, detail="rota da API não encontrada")
        if ".." in Path(clean).parts:
            raise HTTPException(status_code=400, detail="caminho inválido")
        if not resolved_static.exists():
            raise HTTPException(status_code=404, detail="frontend não compilado (static_app ausente)")
        if clean:
            candidate = (resolved_static / clean).resolve()
            if not candidate.is_relative_to(resolved_static):
                raise HTTPException(status_code=400, detail="caminho fora de static_app")
            if candidate.is_file():
                return FileResponse(str(candidate))
            if "." in Path(clean).name:
                raise HTTPException(status_code=404, detail="arquivo estático não encontrado")
        index_html = resolved_static / "index.html"
        if not index_html.is_file():
            raise HTTPException(status_code=404, detail="index.html não encontrado")
        return FileResponse(str(index_html), media_type="text/html; charset=utf-8")

    @app.get("/", include_in_schema=False)
    def spa_root() -> Response:
        return _serve_spa("")

    @app.get("/{full_path:path}", include_in_schema=False)
    def spa_fallback(full_path: str) -> Response:
        return _serve_spa(full_path)

    return app


app = create_app()
