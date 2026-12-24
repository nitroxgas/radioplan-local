"""Motor de cobertura radial assíncrona, raster EPSG:4326, PNG RGBA e KMZ (Marco 2).

- Grade polar (n_az x n_r) calculada em lotes via ProcessPoolExecutor (spawn-safe).
- Mapeamento inverso (pixel -> polar) vetorizado em NumPy com interpolação bilinear
  e wrap circular 359° <-> 0° (zero furos angulares, K5).
- Faixas exclusivas (K2): Fraco [weak, strong), Forte >= strong, total == weak + strong,
  ponderado por cos(lat).
- Campo elétrico incidente (K1): E_dBuVm = EIRP_dBm - L_path + 20*log10(f_MHz) + 77.2157.
- KMZ com xml.etree.ElementTree (K6, escape automático de &/<) + overlay.png.
- JobManager com max 1 job pesado ativo, progresso monotônico 0..100, cancelamento
  determinístico sem órfãos no banco ou no disco e shutdown limpo (K6).
"""
from __future__ import annotations

import math
import multiprocessing
import os
import queue
import shutil
import threading
import time
import uuid
import xml.etree.ElementTree as ET
import zipfile
from concurrent.futures import Future, ProcessPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from .coords import EARTH_RADIUS_M, destination_point
from .dem import DEFAULT_CACHE_DIR, DemClient
from .clutter import (
    CLUTTER_SOURCE_LABEL,
    DEFAULT_CLUTTER_CACHE_DIR,
    ClutterClient,
    clutter_terminal_loss_db,
)
from .rf import CustomAntPattern, ItmPropagationEngine, LinkParams, Site, dbm_to_uv, make_antenna

RESOLUTION_PRESETS: dict[str, tuple[int, int]] = {
    "rapida": (180, 60),
    "media": (360, 120),
    "alta": (360, 180),
    "ultra": (720, 240),
    "maxima": (1080, 320),
}

RESOLUTION_RASTER_SIZE: dict[str, int] = {
    "rapida": 480,
    "media": 720,
    "alta": 960,
    "ultra": 1440,
    "maxima": 1920,
}

FIELD_STRENGTH_CONST = 77.2156649  # E[dBuV/m] = EIRP[dBm] - L[dB] + 20*log10(f[MHz]) + 77.2157
KML_NS = "http://www.opengis.net/kml/2.2"


def field_strength_dbuvm(eirp_dbm: float, total_path_loss_db: float, freq_mhz: float) -> float:
    """Campo elétrico incidente no RX (dBuV/m), independente de G_rx e L_rx (K1)."""
    return float(eirp_dbm - total_path_loss_db + 20.0 * math.log10(freq_mhz) + FIELD_STRENGTH_CONST)


def parse_hex_color(color: str) -> tuple[int, int, int]:
    s = color.strip().lstrip("#")
    if len(s) != 6:
        raise ValueError(f"cor hexadecimal inválida: {color}")
    return int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)


# ------------------------------------------------------------ Worker spawn-safe
def _compute_radial_batch(args: tuple) -> tuple[list[int], np.ndarray, np.ndarray]:
    """Worker top-level (spawn-safe): calcula um lote de radiais polares."""
    (
        cache_dir_str,
        clutter_cache_dir_str,
        offline,
        tx_lat,
        tx_lon,
        tx_h_m,
        mobile_h_m,
        params_dict,
        az_indices,
        az_step_deg,
        r_values_m,
    ) = args

    dem = DemClient(Path(cache_dir_str), offline=bool(offline))
    engine = ItmPropagationEngine(dem)
    tx_site = Site(tx_lat, tx_lon, tx_h_m)

    if params_dict.get("custom_h_atten") is not None:
        v_raw = params_dict.get("custom_v_atten")
        tx_pat = CustomAntPattern(
            azimuth_deg=float(params_dict.get("antenna_azimuth_deg", 0.0)),
            tilt_deg=float(params_dict.get("antenna_tilt_deg", 0.0)),
            h_atten_db=tuple(float(x) for x in params_dict["custom_h_atten"]),
            v_atten_db=tuple(float(x) for x in v_raw) if v_raw is not None else None,
        )
    else:
        ant_type = params_dict.get("antenna_type", "Omni")
        ant_kwargs: dict[str, Any] = {
            "azimuth_deg": float(params_dict.get("antenna_azimuth_deg", 0.0)),
            "tilt_deg": float(params_dict.get("antenna_tilt_deg", 0.0)),
        }
        for opt_k in ("h_beamwidth_deg", "v_beamwidth_deg", "front_to_back_db"):
            if params_dict.get(opt_k) is not None:
                ant_kwargs[opt_k] = float(params_dict[opt_k])
        tx_pat = make_antenna(ant_type, **ant_kwargs)
    lp = LinkParams(
        freq_mhz=float(params_dict["freq_mhz"]),
        tx_power_w=float(params_dict["tx_power_w"]),
        tx_line_loss_db=float(params_dict.get("tx_line_loss_db", 1.0)),
        tx_antenna_gain_dbi=float(params_dict.get("tx_antenna_gain_dbi", 12.0)),
        rx_antenna_gain_dbi=float(params_dict.get("rx_antenna_gain_dbi", 3.0)),
        rx_line_loss_db=float(params_dict.get("rx_line_loss_db", 0.5)),
        rx_sensitivity_dbm=float(params_dict["weak_threshold_dbm"]),
        rx_sensitivity_uv=None,
        reliability_pct=float(params_dict.get("reliability_pct", 70.0)),
        use_two_rays=bool(params_dict.get("use_two_rays", False)),
        step_m=float(params_dict.get("profile_step_m", 60.0)),
        tx_pattern=tx_pat,
    )

    n_batch = len(az_indices)
    n_r = len(r_values_m)
    rx_rows = np.full((n_batch, n_r), np.nan, dtype=np.float64)
    e_rows = np.full((n_batch, n_r), np.nan, dtype=np.float64)

    clutter_on = bool(params_dict.get("clutter_enabled", False))
    clutter_client = (
        ClutterClient(Path(clutter_cache_dir_str), offline=True)
        if clutter_on and clutter_cache_dir_str
        else None
    )
    loss_tbl = (
        {int(k): float(v) for k, v in params_dict["clutter_loss_table"].items()}
        if params_dict.get("clutter_loss_table")
        else None
    )
    href_tbl = (
        {int(k): float(v) for k, v in params_dict["clutter_h_ref_table"].items()}
        if params_dict.get("clutter_h_ref_table")
        else None
    )
    tx_clutter_loss = 0.0
    if clutter_client is not None:
        tx_cls, _ = clutter_client.sample_class(tx_lat, tx_lon)
        tx_clutter_loss = clutter_terminal_loss_db(tx_cls, tx_h_m, lp.freq_mhz, loss_tbl, href_tbl)

    for k, ia in enumerate(az_indices):
        az = ia * az_step_deg
        for ir, r_m in enumerate(r_values_m):
            lat, lon = destination_point(tx_lat, tx_lon, az, r_m)
            res = engine.compute_link(tx_site, Site(lat, lon, mobile_h_m), lp)
            extra_loss = 0.0
            if clutter_client is not None:
                rx_cls, _ = clutter_client.sample_class(lat, lon)
                rx_clutter_loss = clutter_terminal_loss_db(rx_cls, mobile_h_m, lp.freq_mhz, loss_tbl, href_tbl)
                extra_loss = tx_clutter_loss + rx_clutter_loss
            rx_rows[k, ir] = res.received_dbm - extra_loss
            e_rows[k, ir] = field_strength_dbuvm(res.eirp_dbm, res.total_path_loss_db + extra_loss, res.freq_mhz)

    return az_indices, rx_rows, e_rows


# ------------------------------------------------------------ Mapeamento inverso & artefatos
def compute_bounds(lat0: float, lon0: float, max_range_m: float) -> dict[str, float]:
    dlat = math.degrees(max_range_m / EARTH_RADIUS_M)
    cos_lat = max(math.cos(math.radians(lat0)), 1e-6)
    dlon = math.degrees(max_range_m / (EARTH_RADIUS_M * cos_lat))
    return {
        "north": min(89.9, lat0 + dlat),
        "south": max(-89.9, lat0 - dlat),
        "east": min(180.0, lon0 + dlon),
        "west": max(-180.0, lon0 - dlon),
    }


def project_polar_to_raster(
    polar_rx: np.ndarray,
    polar_e: np.ndarray,
    lat0: float,
    lon0: float,
    max_range_m: float,
    raster_size: int | None = None,
) -> tuple[np.ndarray, np.ndarray, dict[str, float]]:
    """Projeta grade polar (n_az, n_r) para raster EPSG:4326 via mapeamento inverso (K5).

    row=0 corresponde a north, col=0 corresponde a west.
    Wrap circular 359° <-> 0° elimina furos e costuras angulares.
    """
    n_az, n_r = polar_rx.shape
    bounds = compute_bounds(lat0, lon0, max_range_m)
    north, south, east, west = bounds["north"], bounds["south"], bounds["east"], bounds["west"]
    size = raster_size if raster_size is not None else max(256, min(720, n_r * 4))
    height = size
    width = size

    dlat_px = (north - south) / height
    dlon_px = (east - west) / width
    lats = north - (np.arange(height, dtype=np.float64) + 0.5) * dlat_px  # row=0 -> north
    lons = west + (np.arange(width, dtype=np.float64) + 0.5) * dlon_px   # col=0 -> west
    lat_grid, lon_grid = np.meshgrid(lats, lons, indexing="ij")

    p1 = math.radians(lat0)
    l1 = math.radians(lon0)
    p2 = np.radians(lat_grid)
    l2 = np.radians(lon_grid)
    dp = p2 - p1
    dl = l2 - l1

    # distância esférica (coerente com destination_point)
    a = np.sin(dp / 2.0) ** 2 + math.cos(p1) * np.cos(p2) * np.sin(dl / 2.0) ** 2
    dist_m = 2.0 * EARTH_RADIUS_M * np.arcsin(np.minimum(1.0, np.sqrt(a)))

    # azimute verdadeiro (0=N, horário)
    y = np.sin(dl) * np.cos(p2)
    x = math.cos(p1) * np.sin(p2) - math.sin(p1) * np.cos(p2) * np.cos(dl)
    az_deg = np.degrees(np.arctan2(y, x)) % 360.0

    in_range = dist_m <= max_range_m

    # índice radial: r_values vão de max_range_m/n_r (ir=0) até max_range_m (ir=n_r-1)
    r_step = max_range_m / n_r
    ir_f = np.clip((dist_m - r_step) / r_step, 0.0, n_r - 1.0)
    ir0 = np.floor(ir_f).astype(np.int64)
    ir1 = np.minimum(ir0 + 1, n_r - 1)
    tr = ir_f - ir0

    # índice azimutal com wrap circular 359° <-> 0°
    az_step = 360.0 / n_az
    ia_f = az_deg / az_step
    ia0 = np.floor(ia_f).astype(np.int64) % n_az
    ia1 = (ia0 + 1) % n_az
    ta = ia_f - np.floor(ia_f)

    def _interp(arr: np.ndarray) -> np.ndarray:
        v00 = arr[ia0, ir0]
        v01 = arr[ia0, ir1]
        v10 = arr[ia1, ir0]
        v11 = arr[ia1, ir1]
        top = v00 * (1.0 - tr) + v01 * tr
        bot = v10 * (1.0 - tr) + v11 * tr
        out = top * (1.0 - ta) + bot * ta
        return np.where(in_range, out, np.nan)

    return _interp(polar_rx), _interp(polar_e), bounds


def compute_areas_km2(
    rx_grid: np.ndarray,
    bounds: dict[str, float],
    weak_threshold_dbm: float,
    strong_threshold_dbm: float,
) -> tuple[float, float, float]:
    """Calcula áreas exclusivas weak [weak, strong) e strong >= strong em km² (K2)."""
    height, width = rx_grid.shape
    north, south, east, west = bounds["north"], bounds["south"], bounds["east"], bounds["west"]
    dlat_px = (north - south) / height
    dlon_px = (east - west) / width
    lats = north - (np.arange(height, dtype=np.float64) + 0.5) * dlat_px

    r_km = EARTH_RADIUS_M / 1000.0
    pixel_h_km = r_km * math.radians(dlat_px)
    pixel_w_km = r_km * math.radians(dlon_px) * np.cos(np.radians(lats))
    row_area_km2 = pixel_h_km * pixel_w_km  # (height,)

    valid = np.isfinite(rx_grid)
    strong_mask = valid & (rx_grid >= strong_threshold_dbm)
    weak_mask = valid & (rx_grid >= weak_threshold_dbm) & (rx_grid < strong_threshold_dbm)

    strong_km2 = float(np.sum(row_area_km2[:, None] * strong_mask))
    weak_km2 = float(np.sum(row_area_km2[:, None] * weak_mask))
    total_km2 = weak_km2 + strong_km2
    return weak_km2, strong_km2, total_km2


def render_overlay_png(
    rx_grid: np.ndarray,
    weak_threshold_dbm: float,
    strong_threshold_dbm: float,
    weak_color: str = "#ffff00",
    strong_color: str = "#00ff00",
    opacity: float = 0.55,
    show_weak: bool = True,
    show_strong: bool = True,
) -> Image.Image:
    """Gera PNG RGBA transparente com faixas Fraco [weak, strong) e Forte >= strong."""
    height, width = rx_grid.shape
    rgba = np.zeros((height, width, 4), dtype=np.uint8)
    alpha = max(0, min(255, int(round(opacity * 255))))
    wr, wg, wb = parse_hex_color(weak_color)
    sr, sg, sb = parse_hex_color(strong_color)

    valid = np.isfinite(rx_grid)
    if show_weak:
        weak_mask = valid & (rx_grid >= weak_threshold_dbm) & (rx_grid < strong_threshold_dbm)
        rgba[weak_mask] = (wr, wg, wb, alpha)
    if show_strong:
        strong_mask = valid & (rx_grid >= strong_threshold_dbm)
        rgba[strong_mask] = (sr, sg, sb, alpha)
    return Image.fromarray(rgba, mode="RGBA")


def render_overlay_from_grid(
    grid_path: Path,
    show_weak: bool = True,
    show_strong: bool = True,
    weak_color: str = "#ffff00",
    strong_color: str = "#00ff00",
    opacity: float = 0.55,
) -> bytes:
    """Re-renderiza PNG RGBA em memória a partir de grid.npz (F2)."""
    import io

    with np.load(str(grid_path)) as data:
        rx_grid = data["rx_dbm"].astype(np.float64)
        weak_thr = float(data["weak_threshold_dbm"])
        strong_thr = float(data["strong_threshold_dbm"])
    img = render_overlay_png(
        rx_grid,
        weak_thr,
        strong_thr,
        weak_color=weak_color,
        strong_color=strong_color,
        opacity=opacity,
        show_weak=show_weak,
        show_strong=show_strong,
    )
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def build_kml_bytes(
    name: str,
    description: str,
    site_name: str,
    lat0: float,
    lon0: float,
    bounds: dict[str, float],
) -> bytes:
    """Gera doc.kml UTF-8 (KML 2.2) via ElementTree com escape automático de &/< (K6)."""
    ET.register_namespace("", KML_NS)
    kml = ET.Element(f"{{{KML_NS}}}kml")
    doc = ET.SubElement(kml, f"{{{KML_NS}}}Document")
    ET.SubElement(doc, f"{{{KML_NS}}}name").text = name
    if description:
        ET.SubElement(doc, f"{{{KML_NS}}}description").text = description

    overlay = ET.SubElement(doc, f"{{{KML_NS}}}GroundOverlay")
    ET.SubElement(overlay, f"{{{KML_NS}}}name").text = f"{name} - Cobertura"
    icon = ET.SubElement(overlay, f"{{{KML_NS}}}Icon")
    ET.SubElement(icon, f"{{{KML_NS}}}href").text = "overlay.png"
    box = ET.SubElement(overlay, f"{{{KML_NS}}}LatLonBox")
    ET.SubElement(box, f"{{{KML_NS}}}north").text = f"{bounds['north']:.8f}"
    ET.SubElement(box, f"{{{KML_NS}}}south").text = f"{bounds['south']:.8f}"
    ET.SubElement(box, f"{{{KML_NS}}}east").text = f"{bounds['east']:.8f}"
    ET.SubElement(box, f"{{{KML_NS}}}west").text = f"{bounds['west']:.8f}"

    pm = ET.SubElement(doc, f"{{{KML_NS}}}Placemark")
    ET.SubElement(pm, f"{{{KML_NS}}}name").text = site_name or name
    pt = ET.SubElement(pm, f"{{{KML_NS}}}Point")
    ET.SubElement(pt, f"{{{KML_NS}}}coordinates").text = f"{lon0:.8f},{lat0:.8f},0"

    return ET.tostring(kml, encoding="utf-8", xml_declaration=True)


def write_kmz(
    kmz_path: Path,
    overlay_png_path: Path,
    name: str,
    description: str,
    site_name: str,
    lat0: float,
    lon0: float,
    bounds: dict[str, float],
) -> None:
    kml_bytes = build_kml_bytes(name, description, site_name, lat0, lon0, bounds)
    with zipfile.ZipFile(str(kmz_path), "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("doc.kml", kml_bytes)
        zf.write(str(overlay_png_path), arcname="overlay.png")


def sample_coverage(grid_path: Path, lat: float, lon: float) -> dict[str, Any]:
    """Consulta valor em (lat, lon) no raster salvo (K1, K3)."""
    with np.load(str(grid_path)) as data:
        rx_grid = data["rx_dbm"]
        e_grid = data["e_dbuvm"]
        north = float(data["north"])
        south = float(data["south"])
        east = float(data["east"])
        west = float(data["west"])
        weak_thr = float(data["weak_threshold_dbm"])
        strong_thr = float(data["strong_threshold_dbm"])

    if not (south <= lat <= north and west <= lon <= east):
        return {
            "out_of_bounds": True,
            "received_dbm": None,
            "received_uv": None,
            "field_strength_dbuvm": None,
            "band": None,
        }

    height, width = rx_grid.shape
    row = int(min(height - 1, max(0, math.floor((north - lat) / (north - south) * height))))
    col = int(min(width - 1, max(0, math.floor((lon - west) / (east - west) * width))))

    rx_val = float(rx_grid[row, col])
    e_val = float(e_grid[row, col])
    if not (math.isfinite(rx_val) and math.isfinite(e_val)):
        return {
            "out_of_bounds": True,
            "received_dbm": None,
            "received_uv": None,
            "field_strength_dbuvm": None,
            "band": None,
        }

    if rx_val >= strong_thr:
        band = "strong"
    elif rx_val >= weak_thr:
        band = "weak"
    else:
        band = "below_threshold"

    return {
        "out_of_bounds": False,
        "received_dbm": round(rx_val, 3),
        "received_uv": round(dbm_to_uv(rx_val), 6),
        "field_strength_dbuvm": round(e_val, 3),
        "band": band,
    }


# ------------------------------------------------------------ JobManager (K6)
@dataclass
class CoverageJob:
    job_id: str
    request: dict[str, Any]
    status: str = "queued"  # queued | running | completed | cancelled | failed
    progress: int = 0
    message: str = "na fila"
    coverage_id: int | None = None
    error: str | None = None
    owner_id: int | None = None
    cancel_event: threading.Event = field(default_factory=threading.Event)

    def to_dict(self) -> dict[str, Any]:
        return {
            "job_id": self.job_id,
            "status": self.status,
            "progress": self.progress,
            "message": self.message,
            "coverage_id": self.coverage_id,
            "error": self.error,
        }


class JobConcurrencyLimitError(RuntimeError):
    """Limite de concorrência de jobs ativos atingido (HTTP 429)."""


class JobManager:
    """Gerencia fila de jobs de cobertura (max 1 job pesado ativo, spawn-safe)."""

    def __init__(
        self,
        db,
        cache_dir: Path | str = DEFAULT_CACHE_DIR,
        clutter_cache_dir: Path | str = DEFAULT_CLUTTER_CACHE_DIR,
        offline: bool = False,
        max_workers: int | None = None,
        batch_delay_s: float = 0.0,
    ):
        self.db = db
        self.cache_dir = Path(cache_dir)
        self.clutter_cache_dir = Path(clutter_cache_dir)
        self.offline = bool(offline)
        self.max_workers = max_workers or max(1, min(os.cpu_count() or 1, 8))
        self.batch_delay_s = float(batch_delay_s)

        self._lock = threading.Lock()
        self._jobs: dict[str, CoverageJob] = {}
        self._queue: queue.Queue[str | None] = queue.Queue()
        self._shutdown_event = threading.Event()
        self._executor: ProcessPoolExecutor | None = None
        self._worker_thread = threading.Thread(target=self._loop, name="radioplan-jobs", daemon=True)
        self._worker_thread.start()

    def _ensure_executor(self) -> ProcessPoolExecutor:
        if self._executor is None:
            ctx = multiprocessing.get_context("spawn")
            self._executor = ProcessPoolExecutor(max_workers=self.max_workers, mp_context=ctx)
        return self._executor

    def submit(
        self,
        request: dict[str, Any],
        *,
        owner_id: int | None = None,
        is_admin: bool = True,
        max_active_per_user: int | None = None,
        max_global_active: int | None = None,
    ) -> CoverageJob:
        job_id = uuid.uuid4().hex[:12]
        job = CoverageJob(job_id=job_id, request=dict(request), owner_id=owner_id)
        active_states = ("queued", "running")
        with self._lock:
            if max_global_active is not None:
                global_active = sum(1 for j in self._jobs.values() if j.status in active_states)
                if global_active >= max_global_active:
                    raise JobConcurrencyLimitError(
                        f"Limite global de jobs de cobertura ativos atingido ({max_global_active}). Aguarde um job finalizar e tente novamente."
                    )
            if not is_admin and max_active_per_user is not None and owner_id is not None:
                user_active = sum(
                    1 for j in self._jobs.values()
                    if j.status in active_states and j.owner_id == owner_id
                )
                if user_active >= max_active_per_user:
                    raise JobConcurrencyLimitError(
                        f"Você já possui {user_active} cálculo(s) de cobertura ativo(s) (máximo: {max_active_per_user}). Aguarde concluir ou cancele o atual."
                    )
            self._jobs[job_id] = job
        self._queue.put(job_id)
        return job

    def get(self, job_id: str, *, viewer_id: int | None = None, is_admin: bool = True) -> dict[str, Any] | None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return None
            if not is_admin and (viewer_id is None or job.owner_id != viewer_id):
                return None
            return job.to_dict()

    def cancel(self, job_id: str, *, viewer_id: int | None = None, is_admin: bool = True) -> dict[str, Any] | None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return None
            if not is_admin and (viewer_id is None or job.owner_id != viewer_id):
                return None
            if job.status in ("completed", "failed", "cancelled"):
                return job.to_dict()
            job.cancel_event.set()
            if job.status == "queued":
                job.status = "cancelled"
                job.message = "cancelado antes de iniciar"
            else:
                job.message = "cancelamento solicitado"
            return job.to_dict()

    def _set_progress(self, job: CoverageJob, progress: int, message: str | None = None) -> None:
        with self._lock:
            job.progress = max(job.progress, min(100, int(progress)))
            if message is not None:
                job.message = message

    def _loop(self) -> None:
        while not self._shutdown_event.is_set():
            try:
                job_id = self._queue.get(timeout=0.2)
            except queue.Empty:
                continue
            if job_id is None:
                break
            with self._lock:
                job = self._jobs.get(job_id)
                if job is None or job.cancel_event.is_set() or job.status == "cancelled":
                    if job is not None:
                        job.status = "cancelled"
                        job.message = "cancelado"
                    continue
                job.status = "running"
                job.progress = 1
                job.message = "iniciando cálculo radial"
            self._run_job(job)

    def _run_job(self, job: CoverageJob) -> None:
        req = job.request
        tmp_dir = self.db.coverages_dir / f".tmp_{job.job_id}"
        try:
            res_name = req.get("resolution", "rapida")
            n_az, n_r = RESOLUTION_PRESETS[res_name]
            max_range_km = float(req["max_range_km"])
            max_range_m = max_range_km * 1000.0
            lat0 = float(req["lat"])
            lon0 = float(req["lon"])
            tx_h_m = float(req.get("antenna_height_m", 12.0))
            mobile_h_m = float(req.get("mobile_height_m", 3.0))
            weak_thr = float(req["weak_threshold_dbm"])
            strong_thr = float(req["strong_threshold_dbm"])

            # aquece cache DEM no processo principal antes de distribuir (se online)
            if not self.offline:
                dem = DemClient(self.cache_dir, offline=False)
                dem.elevation(lat0, lon0)
                for az_check in (0.0, 90.0, 180.0, 270.0):
                    clat, clon = destination_point(lat0, lon0, az_check, max_range_m)
                    dem.elevation(clat, clon)

            # Q1: prefetch de clutter uma única vez no processo pai (respeitando cancel_event)
            clutter_warnings: list[str] = []
            if req.get("clutter_enabled"):
                self._set_progress(job, 2, "preparando cache regional de clutter")
                b_pre = compute_bounds(lat0, lon0, max_range_m)
                c_client = ClutterClient(self.clutter_cache_dir, offline=self.offline)
                pf = c_client.prefetch_bbox(
                    b_pre["south"], b_pre["west"], b_pre["north"], b_pre["east"],
                    cancel_event=job.cancel_event,
                )
                if pf.get("cancelled"):
                    with self._lock:
                        job.status = "cancelled"
                        job.message = "cancelado pelo usuário"
                    return
                clutter_warnings = list(pf.get("warnings") or [])
                req["clutter_warnings"] = clutter_warnings
                req["clutter_source"] = CLUTTER_SOURCE_LABEL

            r_values_m = [max_range_m * (i + 1) / n_r for i in range(n_r)]
            az_step_deg = 360.0 / n_az
            batch_size = 12 if n_az >= 360 else max(5, min(12, n_az // max(self.max_workers * 2, 1)))
            batches = [list(range(i, min(i + batch_size, n_az))) for i in range(0, n_az, batch_size)]

            polar_rx = np.full((n_az, n_r), np.nan, dtype=np.float64)
            polar_e = np.full((n_az, n_r), np.nan, dtype=np.float64)

            executor = self._ensure_executor()
            futures: list[Future] = []
            for batch in batches:
                if job.cancel_event.is_set() or self._shutdown_event.is_set():
                    break
                args = (
                    str(self.cache_dir),
                    str(self.clutter_cache_dir),
                    self.offline,
                    lat0,
                    lon0,
                    tx_h_m,
                    mobile_h_m,
                    req,
                    batch,
                    az_step_deg,
                    r_values_m,
                )
                futures.append(executor.submit(_compute_radial_batch, args))

            completed_batches = 0
            total_batches = len(batches)
            for fut in futures:
                if job.cancel_event.is_set() or self._shutdown_event.is_set():
                    for pending in futures:
                        pending.cancel()
                    with self._lock:
                        job.status = "cancelled"
                        job.message = "cancelado pelo usuário"
                    return
                if self.batch_delay_s > 0:
                    time.sleep(self.batch_delay_s)
                    if job.cancel_event.is_set():
                        for pending in futures:
                            pending.cancel()
                        with self._lock:
                            job.status = "cancelled"
                            job.message = "cancelado pelo usuário"
                        return
                az_idx, rx_rows, e_rows = fut.result()
                for k, ia in enumerate(az_idx):
                    polar_rx[ia, :] = rx_rows[k, :]
                    polar_e[ia, :] = e_rows[k, :]
                completed_batches += 1
                pct = 5 + int(80 * completed_batches / total_batches)
                self._set_progress(job, pct, f"radiais {completed_batches}/{total_batches}")

            if job.cancel_event.is_set() or self._shutdown_event.is_set():
                with self._lock:
                    job.status = "cancelled"
                    job.message = "cancelado pelo usuário"
                return

            self._set_progress(job, 88, "projetando raster e gerando PNG/KMZ")
            raster_sz = RESOLUTION_RASTER_SIZE.get(res_name, 720)
            rx_grid, e_grid, bounds = project_polar_to_raster(polar_rx, polar_e, lat0, lon0, max_range_m, raster_size=raster_sz)
            weak_km2, strong_km2, total_km2 = compute_areas_km2(rx_grid, bounds, weak_thr, strong_thr)

            tmp_dir.mkdir(parents=True, exist_ok=True)
            overlay_tmp = tmp_dir / "overlay.png"
            grid_tmp = tmp_dir / "grid.npz"
            kmz_tmp = tmp_dir / "export.kmz"

            img = render_overlay_png(
                rx_grid,
                weak_thr,
                strong_thr,
                weak_color=req.get("weak_color", "#ffff00"),
                strong_color=req.get("strong_color", "#00ff00"),
                opacity=float(req.get("opacity", 0.55)),
            )
            img.save(str(overlay_tmp), format="PNG")
            np.savez_compressed(
                str(grid_tmp),
                rx_dbm=rx_grid.astype(np.float32),
                e_dbuvm=e_grid.astype(np.float32),
                north=np.float64(bounds["north"]),
                south=np.float64(bounds["south"]),
                east=np.float64(bounds["east"]),
                west=np.float64(bounds["west"]),
                lat0=np.float64(lat0),
                lon0=np.float64(lon0),
                max_range_m=np.float64(max_range_m),
                weak_threshold_dbm=np.float64(weak_thr),
                strong_threshold_dbm=np.float64(strong_thr),
                freq_mhz=np.float64(req["freq_mhz"]),
            )
            write_kmz(
                kmz_tmp,
                overlay_tmp,
                name=req["name"],
                description=req.get("description", ""),
                site_name=req.get("site_name", req["name"]),
                lat0=lat0,
                lon0=lon0,
                bounds=bounds,
            )

            if job.cancel_event.is_set() or self._shutdown_event.is_set():
                shutil.rmtree(tmp_dir, ignore_errors=True)
                with self._lock:
                    job.status = "cancelled"
                    job.message = "cancelado antes de salvar"
                return

            folder_name = job.job_id
            final_dir = self.db.coverages_dir / folder_name
            os.replace(tmp_dir, final_dir)

            cov_payload = {
                "name": req["name"],
                "description": req.get("description", ""),
                "site_id": req.get("site_id"),
                "site_name": req.get("site_name", ""),
                "lat": lat0,
                "lon": lon0,
                "antenna_height_m": tx_h_m,
                "mobile_height_m": mobile_h_m,
                "freq_mhz": float(req["freq_mhz"]),
                "resolution": res_name,
                "max_range_km": max_range_km,
                "weak_threshold_dbm": weak_thr,
                "strong_threshold_dbm": strong_thr,
                "antenna_id": req.get("antenna_id"),
                "tilt_deg": float(req.get("antenna_tilt_deg", 0.0)),
                "params": {k: v for k, v in req.items() if k not in ("custom_h_atten", "custom_v_atten", "replace_coverage_id")},
                "north": bounds["north"],
                "south": bounds["south"],
                "east": bounds["east"],
                "west": bounds["west"],
                "weak_area_km2": round(weak_km2, 4),
                "strong_area_km2": round(strong_km2, 4),
                "total_area_km2": round(total_km2, 4),
                "overlay_relpath": f"{folder_name}/overlay.png",
                "grid_relpath": f"{folder_name}/grid.npz",
                "kmz_relpath": f"{folder_name}/export.kmz",
                "owner_id": job.owner_id,
                "is_public": bool(req.get("is_public", False)),
            }
            replace_id = req.get("replace_coverage_id")
            if replace_id is not None:
                replaced = self.db.replace_coverage(int(replace_id), cov_payload)
                if replaced is None:
                    shutil.rmtree(final_dir, ignore_errors=True)
                    raise RuntimeError(f"cobertura id={replace_id} foi removida durante o recálculo")
                cov, old_overlay_rel = replaced
                # Remove pasta antiga SOMENTE após commit bem-sucedido (P1)
                if old_overlay_rel:
                    base = self.db.coverages_dir.resolve()
                    old_folder = (base / Path(old_overlay_rel).parent).resolve()
                    if old_folder != base and old_folder != final_dir.resolve() and old_folder.is_relative_to(base):
                        shutil.rmtree(old_folder, ignore_errors=True)
            else:
                cov = self.db.create_coverage(cov_payload)

            with self._lock:
                job.coverage_id = cov["id"]
                job.progress = 100
                job.status = "completed"
                job.message = "concluído"
        except BaseException as exc:
            shutil.rmtree(tmp_dir, ignore_errors=True)
            with self._lock:
                if job.cancel_event.is_set():
                    job.status = "cancelled"
                    job.message = "cancelado"
                else:
                    job.status = "failed"
                    job.error = str(exc)
                    job.message = f"falha: {exc}"

    def shutdown(self) -> None:
        self._shutdown_event.set()
        with self._lock:
            for job in self._jobs.values():
                if job.status in ("queued", "running"):
                    job.cancel_event.set()
        self._queue.put(None)
        self._worker_thread.join(timeout=5.0)
        if self._executor is not None:
            self._executor.shutdown(wait=True, cancel_futures=True)
            self._executor = None
