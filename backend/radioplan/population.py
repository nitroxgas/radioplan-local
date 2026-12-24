"""População coberta sob demanda com WorldPop 2020 Constrained BSGM (UNadj) + cache por país (Marco 7).

- P-A / P-D: WorldPop 2020 Constrained BSGM UNadj (~100 m, EPSG:4326), cache regional por país
  em data/cache/population/<iso3>_ppp_2020_UNadj_constrained.tif.
- P-C: índice de país compacto em backend/radioplan/data/countries_50m.json.gz (~554 KB),
  com correção ISO_A3 == "-99" (FRA/NOR) e fallback de país mais próximo até 25 km (costa/ilhas).
- Q2: download via httpx.stream em chunks direto para .tmp_<uuid> -> os.replace + lock por ISO3;
  leitura GeoTIFF strip por strip recortando [col_min:col_max] (zero OOM).
- Q4: contagem sem dupla contagem (cada célula ~100 m classificada 1x pela máscara da cobertura
  individual ou combinada; invariante population_strong + population_weak == population_total).
"""
from __future__ import annotations

import gzip
import json
import math
import os
import shutil
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
import numpy as np
import tifffile

from .clutter import DEFAULT_CLUTTER_CACHE_DIR

APP_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_POP_CACHE_DIR = APP_ROOT / "data" / "cache" / "population"
COUNTRIES_GZ_PATH = Path(__file__).resolve().parent / "data" / "countries_50m.json.gz"
POPULATION_SOURCE_LABEL = "WorldPop 2020 constrained (UNadj), ~100 m"
USER_AGENT = "RadioPlanLocal/0.1 (uso local)"

_COUNTRIES_CACHE: list[dict[str, Any]] | None = None
_COUNTRIES_LOCK = threading.Lock()
_ISO_LOCKS: dict[str, threading.Lock] = {}
_ISO_LOCKS_GUARD = threading.Lock()


class PopulationError(Exception):
    """Erro base de população."""


class PopulationOfflineCacheMissError(PopulationError):
    """Arquivo do país não está no cache local em modo offline (HTTP 409/424)."""


class PopulationNoCountryError(PopulationError):
    """Ponto/área em alto-mar ou fora de qualquer país conhecido."""


def _get_iso_lock(iso3: str) -> threading.Lock:
    k = iso3.upper()
    with _ISO_LOCKS_GUARD:
        lk = _ISO_LOCKS.get(k)
        if lk is None:
            lk = threading.Lock()
            _ISO_LOCKS[k] = lk
        return lk


def worldpop_country_url(iso3: str) -> str:
    up = iso3.upper()
    lo = iso3.lower()
    return (
        f"https://data.worldpop.org/GIS/Population/Global_2000_2020_Constrained/"
        f"2020/BSGM/{up}/{lo}_ppp_2020_UNadj_constrained.tif"
    )


def worldpop_cache_path(cache_dir: Path | str, iso3: str) -> Path:
    return Path(cache_dir) / f"{iso3.lower()}_ppp_2020_UNadj_constrained.tif"


def load_countries() -> list[dict[str, Any]]:
    global _COUNTRIES_CACHE
    if _COUNTRIES_CACHE is not None:
        return _COUNTRIES_CACHE
    with _COUNTRIES_LOCK:
        if _COUNTRIES_CACHE is not None:
            return _COUNTRIES_CACHE
        with gzip.open(COUNTRIES_GZ_PATH, "rb") as fh:
            payload = json.loads(fh.read().decode("utf-8"))
        _COUNTRIES_CACHE = payload["countries"]
        return _COUNTRIES_CACHE


def _point_in_ring(x: float, y: float, ring: list[list[float]]) -> bool:
    inside = False
    n = len(ring)
    for i in range(n):
        x1, y1 = ring[i][0], ring[i][1]
        x2, y2 = ring[(i + 1) % n][0], ring[(i + 1) % n][1]
        if (y1 > y) != (y2 > y):
            x_int = (x2 - x1) * (y - y1) / (y2 - y1) + x1
            if x < x_int:
                inside = not inside
    return inside


def _point_in_country(lon: float, lat: float, country: dict[str, Any]) -> bool:
    b = country["bbox"]
    if not (b[0] <= lon <= b[2] and b[1] <= lat <= b[3]):
        return False
    for poly in country["polygons"]:
        if _point_in_ring(lon, lat, poly[0]):
            if not any(_point_in_ring(lon, lat, hole) for hole in poly[1:]):
                return True
    return False


def _point_to_segment_dist_km(lon: float, lat: float, x1: float, y1: float, x2: float, y2: float) -> float:
    cos_lat = max(0.05, math.cos(math.radians(lat)))
    px, py = lon * 111.320 * cos_lat, lat * 110.574
    ax, ay = x1 * 111.320 * cos_lat, y1 * 110.574
    bx, by = x2 * 111.320 * cos_lat, y2 * 110.574
    dx, dy = bx - ax, by - ay
    seg_sq = dx * dx + dy * dy
    if seg_sq <= 1e-12:
        return math.hypot(px - ax, py - ay)
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / seg_sq))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def resolve_country_iso3(
    lat: float,
    lon: float,
    max_coastal_km: float = 25.0,
) -> tuple[str | None, bool, str | None]:
    """Resolve (iso3, estimated_by_proximity, country_name) para (lat, lon) (P-C).

    1) Ponto-em-polígono exato;
    2) Fallback de país mais próximo até max_coastal_km (pontos costeiros/ilhas como Florianópolis);
    3) Alto-mar -> (None, False, None).
    """
    countries = load_countries()
    for c in countries:
        if _point_in_country(lon, lat, c):
            return c["iso3"], False, c["name"]

    pad_lat = max_coastal_km / 110.574 + 0.05
    pad_lon = max_coastal_km / (111.320 * max(0.1, math.cos(math.radians(lat)))) + 0.05
    best_iso: str | None = None
    best_name: str | None = None
    best_dist = max_coastal_km + 1.0

    for c in countries:
        b = c["bbox"]
        if not (b[0] - pad_lon <= lon <= b[2] + pad_lon and b[1] - pad_lat <= lat <= b[3] + pad_lat):
            continue
        for poly in c["polygons"]:
            ring = poly[0]
            n = len(ring)
            for i in range(n):
                p1 = ring[i]
                p2 = ring[(i + 1) % n]
                d = _point_to_segment_dist_km(lon, lat, p1[0], p1[1], p2[0], p2[1])
                if d < best_dist:
                    best_dist = d
                    best_iso = c["iso3"]
                    best_name = c["name"]

    if best_iso is not None and best_dist <= max_coastal_km:
        return best_iso, True, best_name
    return None, False, None


def resolve_countries_for_bbox(
    south: float,
    west: float,
    north: float,
    east: float,
) -> list[tuple[str, bool, str]]:
    """Encontra os países (ISO3) que cobrem o bbox amostrando centro + cantos + meios."""
    pts = [
        ((south + north) / 2.0, (west + east) / 2.0),
        (north, west),
        (north, east),
        (south, west),
        (south, east),
        (north, (west + east) / 2.0),
        (south, (west + east) / 2.0),
        ((south + north) / 2.0, west),
        ((south + north) / 2.0, east),
    ]
    found: dict[str, tuple[bool, str]] = {}
    for lat, lon in pts:
        iso3, est, name = resolve_country_iso3(lat, lon)
        if iso3:
            prev = found.get(iso3)
            if prev is None or (prev[0] and not est):
                found[iso3] = (est, name or iso3)
    return [(iso, est, nm) for iso, (est, nm) in found.items()]


def ensure_country_raster(
    iso3: str,
    cache_dir: Path | str = DEFAULT_POP_CACHE_DIR,
    offline: bool = False,
    timeout: float = 120.0,
) -> tuple[Path, bool]:
    """Garante o GeoTIFF do país no cache regional via streaming atômico + lock por ISO3 (Q2).

    Retorna (caminho, downloaded_now).
    """
    cdir = Path(cache_dir)
    dest = worldpop_cache_path(cdir, iso3)
    if dest.is_file():
        return dest, False
    if offline:
        raise PopulationOfflineCacheMissError(
            f"Dados de população do país {iso3.upper()} não estão no cache local (modo offline)."
        )

    lk = _get_iso_lock(iso3)
    with lk:
        if dest.is_file():
            return dest, False
        cdir.mkdir(parents=True, exist_ok=True)
        url = worldpop_country_url(iso3)
        tmp = cdir / f".tmp_{iso3.lower()}_{uuid.uuid4().hex[:8]}.tif"
        try:
            with httpx.Client(timeout=timeout, headers={"User-Agent": USER_AGENT}, follow_redirects=True) as client:
                with client.stream("GET", url) as resp:
                    if resp.status_code == 404:
                        raise PopulationError(f"Arquivo WorldPop 2020 indisponível para {iso3.upper()} (HTTP 404).")
                    if resp.status_code != 200:
                        raise PopulationError(f"Falha HTTP {resp.status_code} ao baixar população de {iso3.upper()}.")
                    with tmp.open("wb") as fh:
                        for chunk in resp.iter_bytes(chunk_size=262_144):
                            if chunk:
                                fh.write(chunk)
                        fh.flush()
                        os.fsync(fh.fileno())
            os.replace(tmp, dest)
            return dest, True
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise


def _sum_population_by_class_strips(
    tif_path: Path,
    class_grid: np.ndarray,
    bounds: dict[str, float],
    overlap_grid: np.ndarray | None = None,
) -> tuple[float, float, float]:
    """Lê GeoTIFF strip por strip (Q2: sem OOM) e acumula (weak, strong, redundant).

    Cada célula do raster de população (~100 m) é classificada no máximo 1 vez
    pelo pixel correspondente na grade da cobertura (sem dupla contagem — Q4).
    """
    north = float(bounds["north"])
    south = float(bounds["south"])
    east = float(bounds["east"])
    west = float(bounds["west"])
    gh, gw = class_grid.shape
    dlat_g = north - south
    dlon_g = east - west
    if gh <= 0 or gw <= 0 or dlat_g <= 0 or dlon_g <= 0:
        return 0.0, 0.0, 0.0

    sum_weak = 0.0
    sum_strong = 0.0
    sum_redundant = 0.0

    with tifffile.TiffFile(str(tif_path)) as tf:
        p = tf.pages[0]
        h_tif, w_tif = int(p.imagelength), int(p.imagewidth)
        tags = {t.name: t.value for t in p.tags.values()}
        nd = float(tags.get("GDAL_NODATA", "nan"))
        scale = tags["ModelPixelScaleTag"]
        tie = tags["ModelTiepointTag"]
        dx, dy = float(scale[0]), float(scale[1])
        x0 = float(tie[3]) - float(tie[0]) * dx
        y0 = float(tie[4]) + float(tie[1]) * dy

        r0 = max(0, int((y0 - north) / dy))
        r1 = min(h_tif - 1, int((y0 - south) / dy))
        c0 = max(0, int((west - x0) / dx))
        c1 = min(w_tif - 1, int((east - x0) / dx))
        if r0 > r1 or c0 > c1:
            return 0.0, 0.0, 0.0

        cols = np.arange(c0, c1 + 1, dtype=np.float64)
        lons = x0 + (cols + 0.5) * dx
        g_cols = np.floor((lons - west) / dlon_g * gw).astype(np.int64)
        valid_col = (g_cols >= 0) & (g_cols < gw)
        if not np.any(valid_col):
            return 0.0, 0.0, 0.0

        fh = tf.filehandle
        if p.is_tiled:
            tw, th = int(p.tilewidth), int(p.tilelength)
            ntx = (w_tif + tw - 1) // tw
            for tr in range(r0 // th, r1 // th + 1):
                top = tr * th
                a = max(r0, top)
                b = min(r1, top + th - 1)
                if b < a:
                    continue
                strip_slice = np.full((b - a + 1, c1 - c0 + 1), np.nan, dtype=np.float32)
                for tc in range(c0 // tw, c1 // tw + 1):
                    idx = tr * ntx + tc
                    fh.seek(p.dataoffsets[idx])
                    raw = fh.read(p.databytecounts[idx])
                    tile = np.squeeze(p.decode(raw, idx)[0])
                    left = tc * tw
                    ca = max(c0, left)
                    cb = min(c1, left + tile.shape[1] - 1)
                    if cb >= ca:
                        strip_slice[:, ca - c0 : cb - c0 + 1] = tile[a - top : b - top + 1, ca - left : cb - left + 1]
                rows = np.arange(a, b + 1, dtype=np.float64)
                lats = y0 - (rows + 0.5) * dy
                g_rows = np.floor((north - lats) / dlat_g * gh).astype(np.int64)
                valid_row = (g_rows >= 0) & (g_rows < gh)
                if not np.any(valid_row):
                    continue
                sub = strip_slice[valid_row][:, valid_col].astype(np.float64)
                gr = g_rows[valid_row][:, None]
                gc = g_cols[valid_col][None, :]
                ok = np.isfinite(sub) & (sub >= 0.0)
                if math.isfinite(nd):
                    ok &= sub != nd
                cls = class_grid[gr, gc]
                sum_weak += float(sub[ok & (cls == 1)].sum())
                sum_strong += float(sub[ok & (cls == 2)].sum())
                if overlap_grid is not None:
                    ov = overlap_grid[gr, gc]
                    sum_redundant += float(sub[ok & (ov >= 2)].sum())
        else:
            rps = int(p.rowsperstrip)
            for si in range(r0 // rps, r1 // rps + 1):
                fh.seek(p.dataoffsets[si])
                raw = fh.read(p.databytecounts[si])
                strip = np.squeeze(p.decode(raw, si)[0])
                top = si * rps
                a = max(r0, top)
                b = min(r1, top + strip.shape[0] - 1)
                if b < a:
                    del strip
                    continue
                sub_raw = strip[a - top : b - top + 1, c0 : c1 + 1]
                del strip  # Q2: descarta strip completa imediatamente após recorte [c0:c1+1]

                rows = np.arange(a, b + 1, dtype=np.float64)
                lats = y0 - (rows + 0.5) * dy
                g_rows = np.floor((north - lats) / dlat_g * gh).astype(np.int64)
                valid_row = (g_rows >= 0) & (g_rows < gh)
                if not np.any(valid_row):
                    continue
                sub = sub_raw[valid_row][:, valid_col].astype(np.float64)
                gr = g_rows[valid_row][:, None]
                gc = g_cols[valid_col][None, :]
                ok = np.isfinite(sub) & (sub >= 0.0)
                if math.isfinite(nd):
                    ok &= sub != nd
                cls = class_grid[gr, gc]
                sum_weak += float(sub[ok & (cls == 1)].sum())
                sum_strong += float(sub[ok & (cls == 2)].sum())
                if overlap_grid is not None:
                    ov = overlap_grid[gr, gc]
                    sum_redundant += float(sub[ok & (ov >= 2)].sum())

    return sum_weak, sum_strong, sum_redundant


def compute_population_for_mask(
    class_grid: np.ndarray,
    bounds: dict[str, float],
    cache_dir: Path | str = DEFAULT_POP_CACHE_DIR,
    offline: bool = False,
    overlap_grid: np.ndarray | None = None,
    mode: str = "best_signal",
) -> dict[str, Any]:
    """Calcula população coberta para uma máscara raster (individual ou combinada — Q4)."""
    countries = resolve_countries_for_bbox(
        bounds["south"], bounds["west"], bounds["north"], bounds["east"]
    )
    if not countries:
        raise PopulationNoCountryError("Área fora de território terrestre (oceano/sem dados de população).")

    total_weak = 0.0
    total_strong = 0.0
    total_redundant = 0.0
    used_countries: list[str] = []
    estimated_countries: list[str] = []
    downloaded_any = False

    for iso3, estimated, _name in countries:
        tif_path, dl = ensure_country_raster(iso3, cache_dir=cache_dir, offline=offline)
        downloaded_any = downloaded_any or dl
        w, s, red = _sum_population_by_class_strips(
            tif_path, class_grid, bounds, overlap_grid=overlap_grid
        )
        total_weak += w
        total_strong += s
        total_redundant += red
        used_countries.append(iso3)
        if estimated:
            estimated_countries.append(iso3)

    pop_strong = int(round(total_strong))
    pop_weak = int(round(total_weak))
    # Q4: invariante exata population_strong + population_weak == population_total
    pop_total = pop_strong + pop_weak
    result: dict[str, Any] = {
        "population_strong": pop_strong,
        "population_weak": pop_weak,
        "population_total": pop_total,
        "mode": mode,
        "source": POPULATION_SOURCE_LABEL,
        "year": 2020,
        "resolution_m": 100,
        "countries": used_countries,
        "estimated_countries": estimated_countries,
        "from_cache": not downloaded_any,
        "computed_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    if overlap_grid is not None:
        result["population_redundant"] = int(round(total_redundant))
    return result


def compute_population_for_coverage(
    grid_path: Path,
    bounds: dict[str, float],
    weak_dbm: float,
    strong_dbm: float,
    cache_dir: Path | str = DEFAULT_POP_CACHE_DIR,
    offline: bool = False,
) -> dict[str, Any]:
    with np.load(grid_path) as data:
        rx = np.array(data["rx_dbm"], dtype=np.float64)
    cls = np.zeros(rx.shape, dtype=np.uint8)
    valid = np.isfinite(rx)
    cls[valid & (rx >= weak_dbm) & (rx < strong_dbm)] = 1
    cls[valid & (rx >= strong_dbm)] = 2
    return compute_population_for_mask(
        cls, bounds, cache_dir=cache_dir, offline=offline, mode="individual"
    )


def compute_population_for_combined(
    grid_path: Path,
    bounds: dict[str, float],
    mode: str = "best_signal",
    cache_dir: Path | str = DEFAULT_POP_CACHE_DIR,
    offline: bool = False,
) -> dict[str, Any]:
    with np.load(grid_path) as data:
        combined_class = np.array(data["combined_class"], dtype=np.uint8)
        overlap_count = np.array(data["overlap_count"], dtype=np.uint8)
    return compute_population_for_mask(
        combined_class,
        bounds,
        cache_dir=cache_dir,
        offline=offline,
        overlap_grid=overlap_count,
        mode=mode,
    )


def save_population_json(artifact_dir: Path, payload: dict[str, Any]) -> Path:
    dest = artifact_dir / "population.json"
    tmp = artifact_dir / f".tmp_pop_{uuid.uuid4().hex[:8]}.json"
    try:
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, dest)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return dest


def load_population_json(artifact_dir: Path) -> dict[str, Any] | None:
    p = artifact_dir / "population.json"
    if not p.is_file():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None


def _dir_stats(base: Path) -> dict[str, Any]:
    if not base.exists():
        return {"files": 0, "bytes": 0, "regions": [], "updated_at": None}
    files = 0
    total_bytes = 0
    latest_mtime = 0.0
    regions: set[str] = set()
    for p in base.rglob("*"):
        if p.is_file() and not p.name.startswith(".tmp_"):
            files += 1
            st = p.stat()
            total_bytes += st.st_size
            if st.st_mtime > latest_mtime:
                latest_mtime = st.st_mtime
            rel = p.relative_to(base)
            if len(rel.parts) > 1:
                regions.add(rel.parts[0])
            else:
                regions.add(p.name.split("_")[0].upper())
    updated = (
        datetime.fromtimestamp(latest_mtime, tz=timezone.utc).isoformat(timespec="seconds")
        if latest_mtime > 0
        else None
    )
    return {
        "files": files,
        "bytes": total_bytes,
        "regions": sorted(regions),
        "updated_at": updated,
    }


def get_regional_cache_status(
    clutter_dir: Path | str = DEFAULT_CLUTTER_CACHE_DIR,
    pop_dir: Path | str = DEFAULT_POP_CACHE_DIR,
) -> dict[str, Any]:
    c_stats = _dir_stats(Path(clutter_dir))
    p_stats = _dir_stats(Path(pop_dir))
    return {
        "clutter": {**c_stats, "source": "ESA WorldCover 2021 v200 (10 m)"},
        "population": {**p_stats, "source": POPULATION_SOURCE_LABEL},
        "total_bytes": c_stats["bytes"] + p_stats["bytes"],
    }


def clear_regional_cache(
    kind: str,
    clutter_dir: Path | str = DEFAULT_CLUTTER_CACHE_DIR,
    pop_dir: Path | str = DEFAULT_POP_CACHE_DIR,
) -> dict[str, Any]:
    """Limpa apenas data/cache/clutter e/ou data/cache/population (nunca dem_cache/coverages/DB — Q4)."""
    if kind not in ("clutter", "population", "all"):
        raise ValueError("kind deve ser 'clutter', 'population' ou 'all'")
    cleared: list[str] = []
    if kind in ("clutter", "all"):
        cd = Path(clutter_dir)
        if cd.exists():
            shutil.rmtree(cd, ignore_errors=True)
        cleared.append("clutter")
    if kind in ("population", "all"):
        pd = Path(pop_dir)
        if pd.exists():
            shutil.rmtree(pd, ignore_errors=True)
        cleared.append("population")
    return {
        "cleared": cleared,
        "status": get_regional_cache_status(clutter_dir, pop_dir),
    }
