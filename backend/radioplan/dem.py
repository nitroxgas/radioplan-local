"""Cliente Copernicus DEM GLO-30 (30 m) com cache regional atômico.

Leitura de GeoTIFF via tifffile + imagecodecs (sem rasterio/GDAL).

Regras:
- Índice do tile por math.floor (nunca int()): -27.5976, -48.4635 -> S28_00_W049_00.
  Tiles COP-DEM são PixelIsPoint: o tile S28 tem o centro do pixel (0,0) em
  (-27, -49) e a última linha/coluna fica pouco antes de (-28, -48).
- Marcador .ocean (elevação 0.0 m) é gravado SOMENTE em HTTP 404 confirmado.
- offline=True: nunca faz HTTP; cache miss levanta TileNotCachedError.
- nodata/NaN nunca chega ao chamador.
"""
from __future__ import annotations

import math
import os
import tempfile
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import tifffile

APP_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CACHE_DIR = APP_ROOT / "data" / "dem_cache"
BASE_URL = "https://copernicus-dem-30m.s3.amazonaws.com"
NODATA_LIMIT = -1000.0  # valores <= isto (ex.: -32768) são tratados como nodata
USER_AGENT = "RadioPlanLocal/0.1 (uso local)"
TIFF_MAGICS = (b"II*\x00", b"MM\x00*", b"II+\x00", b"MM\x00+")


class DemError(Exception):
    """Erro base do cliente DEM."""


class TileNotCachedError(DemError):
    """Tile ausente do cache em modo offline."""


class DemDownloadError(DemError):
    """Falha de rede/HTTP (não-404) ao baixar tile."""


def tile_index(lat: float, lon: float) -> tuple[int, int]:
    """Índices (lat_idx, lon_idx) do canto sudoeste do tile de 1 grau que contém o ponto.

    Longitude: floor(lon) (o pixel (0,0) do tile fica na borda oeste).
    Latitude: tiles do hemisfério sul são nomeados pela borda SUL; o tile S28
    cobre (-28, -27], com o pixel do topo em lat=-27.0. Portanto, para latitude
    negativa inteira exata o índice é lat-1; nos demais casos (e para lat >= 0)
    é floor(lat).
    """
    lat = float(lat)
    lon = float(lon)
    if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
        raise ValueError("lat/lon fora do intervalo")
    lon_idx = math.floor(min(lon, 180.0 - 1e-9))
    if lat < 0 and lat == math.floor(lat):
        lat_idx = int(lat) - 1
    else:
        lat_idx = math.floor(min(lat, 90.0 - 1e-9))
    return max(lat_idx, -90), lon_idx


def tile_name(lat_idx: int, lon_idx: int) -> str:
    ns = "N" if lat_idx >= 0 else "S"
    ew = "E" if lon_idx >= 0 else "W"
    return f"Copernicus_DSM_COG_10_{ns}{abs(lat_idx):02d}_00_{ew}{abs(lon_idx):03d}_00_DEM"


def tile_url(name: str) -> str:
    return f"{BASE_URL}/{name}/{name}.tif"


@dataclass
class _Tile:
    data: np.ndarray | None  # None = oceano
    top_lat: float
    left_lon: float
    dlat: float
    dlon: float


class DemClient:
    def __init__(self, cache_dir: Path | str = DEFAULT_CACHE_DIR, offline: bool = False,
                 timeout: float = 30.0, retries: int = 3, backoff: float = 1.0,
                 opener=None):
        self.cache_dir = Path(cache_dir)
        self.offline = bool(offline)
        self.timeout = float(timeout)
        self.retries = int(retries)
        self.backoff = float(backoff)
        self._opener = opener or urllib.request.urlopen
        self.http_requests = 0
        self._tiles: dict[tuple[int, int], _Tile] = {}

    def _paths(self, name: str) -> tuple[Path, Path]:
        return self.cache_dir / f"{name}.tif", self.cache_dir / f"{name}.ocean"

    def _atomic_write(self, dest: Path, payload: bytes) -> None:
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=dest.name + ".", suffix=".tmp", dir=str(self.cache_dir))
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(payload)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, dest)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    def _fetch(self, name: str) -> bytes | None:
        """Baixa o tile. Retorna bytes, ou None em 404 confirmado. Levanta em outros erros."""
        url = tile_url(name)
        last: Exception | None = None
        attempts = max(1, self.retries)
        for attempt in range(attempts):
            self.http_requests += 1
            try:
                req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
                with self._opener(req, timeout=self.timeout) as resp:
                    status = getattr(resp, "status", 200)
                    if status == 404:
                        return None
                    if status != 200:
                        raise DemDownloadError(f"HTTP {status} ao baixar {name}")
                    data = resp.read()
                if not data.startswith(TIFF_MAGICS):
                    raise DemDownloadError(f"resposta não é TIFF para {name}")
                return data
            except urllib.error.HTTPError as exc:
                if exc.code == 404:
                    return None
                last = exc
                if exc.code < 500 and exc.code != 429:
                    break
            except DemDownloadError as exc:
                last = exc
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                last = exc
            if attempt < attempts - 1:
                time.sleep(self.backoff * (attempt + 1))
        raise DemDownloadError(f"falha ao baixar {name}: {last}") from last

    def _load(self, lat_idx: int, lon_idx: int) -> _Tile:
        key = (lat_idx, lon_idx)
        if key in self._tiles:
            return self._tiles[key]
        name = tile_name(lat_idx, lon_idx)
        tif_path, ocean_path = self._paths(name)
        if ocean_path.exists():
            tile = _Tile(None, lat_idx + 1.0, float(lon_idx), 1 / 3600, 1 / 3600)
        elif tif_path.exists():
            tile = self._read_tif(tif_path, lat_idx, lon_idx)
        else:
            if self.offline:
                raise TileNotCachedError(f"tile {name} não está no cache e offline=True")
            payload = self._fetch(name)
            if payload is None:
                self._atomic_write(ocean_path, b"")
                tile = _Tile(None, lat_idx + 1.0, float(lon_idx), 1 / 3600, 1 / 3600)
            else:
                self._atomic_write(tif_path, payload)
                tile = self._read_tif(tif_path, lat_idx, lon_idx)
        self._tiles[key] = tile
        return tile

    @staticmethod
    def _read_tif(path: Path, lat_idx: int, lon_idx: int) -> _Tile:
        try:
            with tifffile.TiffFile(str(path)) as tf:
                if len(tf.pages) == 0:
                    raise DemError(f"tile corrompido (sem páginas): {path.name}")
                page = tf.pages[0]
                arr = page.asarray()
                sc = page.tags.get("ModelPixelScaleTag")
                tp = page.tags.get("ModelTiepointTag")
                nd_tag = page.tags.get("GDAL_NODATA")
                scale = tuple(sc.value) if sc is not None else None
                tie = tuple(tp.value) if tp is not None else None
                nodata = str(nd_tag.value) if nd_tag is not None else None
        except DemError:
            raise
        except Exception as exc:
            raise DemError(f"tile corrompido {path.name}: {exc}") from exc
        arr = np.array(arr, dtype=np.float64)
        if arr.ndim == 3:
            arr = arr[..., 0]
        if arr.ndim != 2 or arr.size == 0:
            raise DemError(f"tile corrompido (dimensões inválidas {arr.shape}): {path.name}")
        if scale is not None and tie is not None and len(scale) >= 2 and len(tie) >= 5:
            dlon, dlat = float(scale[0]), float(scale[1])
            left = float(tie[3]) - float(tie[0]) * dlon
            top = float(tie[4]) + float(tie[1]) * dlat
        else:
            rows, cols = arr.shape
            dlat, dlon = 1.0 / rows, 1.0 / cols
            left, top = float(lon_idx), float(lat_idx + 1)
        bad = ~np.isfinite(arr) | (arr <= NODATA_LIMIT)
        if nodata is not None:
            try:
                nd = float(nodata.strip("\x00 "))
                bad |= arr == nd
            except ValueError:
                pass
        if bad.any():
            if bad.all():
                raise DemError(f"tile {path.name} contém 100% nodata")
            arr = _fill_nodata(arr, bad)
        return _Tile(arr, top, left, dlat, dlon)

    def _pixel(self, lat_idx: int, lon_idx: int, row: int, col: int) -> float:
        """Valor do pixel (row, col) do tile; row/col fora da faixa vão para o tile vizinho."""
        tile = self._load(lat_idx, lon_idx)
        if tile.data is None:
            if 0 <= row < 3600 and 0 <= col < 3600:
                return 0.0
            rows = cols = 3600
        else:
            rows, cols = tile.data.shape
        d_lat, rr = divmod(row, rows)  # linhas crescem para o sul
        d_lon, cc = divmod(col, cols)
        if d_lat == 0 and d_lon == 0:
            return 0.0 if tile.data is None else float(tile.data[rr, cc])
        nlat = lat_idx - d_lat
        nlon = lon_idx + d_lon
        if nlon > 179:
            nlon -= 360
        elif nlon < -180:
            nlon += 360
        if nlat > 89 or nlat < -90:
            nlat = max(-90, min(89, nlat))
            rr = 0 if nlat == 89 else rows - 1
        return self._pixel(nlat, nlon, rr, cc)

    def elevation(self, lat: float, lon: float) -> float:
        """Elevação (m) com interpolação bilinear."""
        lat_idx, lon_idx = tile_index(lat, lon)
        tile = self._load(lat_idx, lon_idx)
        if tile.data is None:
            return 0.0
        fr = (tile.top_lat - float(lat)) / tile.dlat
        fc = (float(lon) - tile.left_lon) / tile.dlon
        r0 = math.floor(fr)
        c0 = math.floor(fc)
        tr = fr - r0
        tc = fc - c0
        v00 = self._pixel(lat_idx, lon_idx, r0, c0)
        v01 = self._pixel(lat_idx, lon_idx, r0, c0 + 1) if tc > 0 else v00
        v10 = self._pixel(lat_idx, lon_idx, r0 + 1, c0) if tr > 0 else v00
        if tr > 0 and tc > 0:
            v11 = self._pixel(lat_idx, lon_idx, r0 + 1, c0 + 1)
        else:
            v11 = v10 if tr > 0 else v01
        top = v00 * (1 - tc) + v01 * tc
        bot = v10 * (1 - tc) + v11 * tc
        val = top * (1 - tr) + bot * tr
        return float(val) if math.isfinite(val) else 0.0

    def profile(self, lat1: float, lon1: float, lat2: float, lon2: float,
                step_m: float = 30.0, distance_m: float | None = None) -> tuple[list[float], float]:
        """Perfil de elevação TX->RX com passo uniforme <= step_m.

        Retorna (elevações, passo_real_m). Interpolação linear em lat/lon entre as pontas.
        """
        from .coords import geodesic_distance_m
        if step_m <= 0:
            raise ValueError("step_m deve ser > 0")
        d = geodesic_distance_m(lat1, lon1, lat2, lon2) if distance_m is None else float(distance_m)
        n = max(1, math.ceil(d / step_m - 1e-9))
        step = d / n
        elev = []
        for i in range(n + 1):
            f = i / n
            elev.append(self.elevation(lat1 + (lat2 - lat1) * f, lon1 + (lon2 - lon1) * f))
        return elev, step


def _fill_nodata(arr: np.ndarray, bad: np.ndarray) -> np.ndarray:
    """Substitui nodata pela média dos vizinhos válidos adjacentes (sem wrap nas bordas)."""
    if bad.all():
        raise DemError("tile contém 100% nodata")
    out = arr.copy()
    remaining = bad.copy()
    rows, cols = out.shape
    for _ in range(256):
        if not remaining.any():
            break
        acc = np.zeros_like(out)
        cnt = np.zeros_like(out)
        valid = ~remaining
        base_v = np.where(valid, out, 0.0)
        base_m = valid.astype(float)
        if rows > 1:
            acc[1:, :] += base_v[:-1, :]
            cnt[1:, :] += base_m[:-1, :]
            acc[:-1, :] += base_v[1:, :]
            cnt[:-1, :] += base_m[1:, :]
        if cols > 1:
            acc[:, 1:] += base_v[:, :-1]
            cnt[:, 1:] += base_m[:, :-1]
            acc[:, :-1] += base_v[:, 1:]
            cnt[:, :-1] += base_m[:, 1:]
        fillable = remaining & (cnt > 0)
        if not fillable.any():
            break
        out[fillable] = acc[fillable] / cnt[fillable]
        remaining &= ~fillable
    if remaining.any():
        out[remaining] = float(np.mean(out[~bad]))
    return out
