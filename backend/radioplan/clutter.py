"""Cliente ESA WorldCover 10 m v200 (2021) via HTTP Range + modelo de perda RF por clutter (Marco 7).

- Fonte: ESA WorldCover 10m 2021 v200 COG no S3 público (sem API key, CC BY 4.0).
- Leitura COG por HTTP Range usando apenas httpx + tifffile + imagecodecs (sem GDAL/rasterio).
- Cache regional de blocos 1024x1024 em data/cache/clutter/<tile>/blk_<r>_<c>.npz (escrita atômica).
- Q1 (spawn-safe): prefetch_bbox roda no processo pai antes do ProcessPoolExecutor;
  workers operam read-only sobre o cache em disco (offline=True).
- P-B: modelo de perda por terminal (AGL) declarado como aproximação configurável,
  desligado por padrão (clutter_enabled=False -> retrocompatível bit a bit com Marco 6).
"""
from __future__ import annotations

import io
import json
import math
import os
import threading
import uuid
from pathlib import Path
from typing import Any

import httpx
import numpy as np
import tifffile

APP_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CLUTTER_CACHE_DIR = APP_ROOT / "data" / "cache" / "clutter"
WORLDCOVER_BASE_URL = "https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/map"
CLUTTER_SOURCE_LABEL = "ESA WorldCover 2021 v200 (10 m)"
USER_AGENT = "RadioPlanLocal/0.1 (uso local)"

CLUTTER_CLASS_LABELS: dict[int, str] = {
    0: "Sem dados",
    10: "Árvores / Floresta",
    20: "Arbustos",
    30: "Campo / Pastagem",
    40: "Área agrícola",
    50: "Área construída / Urbano",
    60: "Solo exposto / Rocha",
    70: "Neve / Gelo",
    80: "Água",
    90: "Área úmida",
    95: "Mangue",
    100: "Musgo / Líquen",
}

DEFAULT_CLUTTER_LOSS_DB: dict[int, float] = {
    0: 0.0,
    10: 12.0,
    20: 5.0,
    30: 0.5,
    40: 0.5,
    50: 15.0,
    60: 0.0,
    70: 0.0,
    80: 0.0,
    90: 2.0,
    95: 10.0,
    100: 0.0,
}

DEFAULT_CLUTTER_H_REF_M: dict[int, float] = {
    10: 15.0,
    20: 4.0,
    30: 2.0,
    40: 2.0,
    50: 20.0,
    60: 2.0,
    70: 2.0,
    80: 1.0,
    90: 2.0,
    95: 10.0,
    100: 1.0,
}

_TILE_LOCKS: dict[str, threading.Lock] = {}
_TILE_LOCKS_GUARD = threading.Lock()


def _get_tile_lock(key: str) -> threading.Lock:
    with _TILE_LOCKS_GUARD:
        lk = _TILE_LOCKS.get(key)
        if lk is None:
            lk = threading.Lock()
            _TILE_LOCKS[key] = lk
        return lk


def worldcover_tile_index(lat: float, lon: float) -> tuple[int, int]:
    """Canto sudoeste múltiplo de 3° do tile WorldCover 3°x3° que contém (lat, lon)."""
    lat_c = max(-90.0, min(89.999999, float(lat)))
    lon_c = max(-180.0, min(179.999999, float(lon)))
    lat0 = int(math.floor(lat_c / 3.0)) * 3
    lon0 = int(math.floor(lon_c / 3.0)) * 3
    return lat0, lon0


def worldcover_tile_name(lat0: int, lon0: int) -> str:
    ns = "N" if lat0 >= 0 else "S"
    ew = "E" if lon0 >= 0 else "W"
    return f"{ns}{abs(lat0):02d}{ew}{abs(lon0):03d}"


def worldcover_tile_url(tname: str) -> str:
    return f"{WORLDCOVER_BASE_URL}/ESA_WorldCover_10m_2021_v200_{tname}_Map.tif"


def clutter_terminal_loss_db(
    land_class: int,
    h_terminal_agl_m: float,
    freq_mhz: float,
    loss_table: dict[int, float] | None = None,
    h_ref_table: dict[int, float] | None = None,
) -> float:
    """Perda adicional estimada no terminal (AGL) pela classe WorldCover (P-B).

    Fórmula documentada (aproximação):
      loss = base_loss(classe) * max(0, 1 - h_terminal_agl / h_ref(classe)) * clamp(sqrt(freq_mhz / 900), 0.5, 2.0)
    """
    cls = int(land_class)
    l_tbl = loss_table if loss_table is not None else DEFAULT_CLUTTER_LOSS_DB
    base = float(l_tbl.get(cls, DEFAULT_CLUTTER_LOSS_DB.get(cls, 0.0)))
    if base <= 0.0:
        return 0.0
    h_tbl = h_ref_table if h_ref_table is not None else DEFAULT_CLUTTER_H_REF_M
    h_ref = max(0.5, float(h_tbl.get(cls, DEFAULT_CLUTTER_H_REF_M.get(cls, 2.0))))
    h_factor = max(0.0, 1.0 - max(0.0, float(h_terminal_agl_m)) / h_ref)
    if h_factor <= 0.0:
        return 0.0
    f_factor = max(0.5, min(2.0, math.sqrt(max(1.0, float(freq_mhz)) / 900.0)))
    return float(base * h_factor * f_factor)


class _HttpRangeFile(io.RawIOBase):
    """Stream seekable sobre HTTP Range para leitura de cabeçalho COG no tifffile."""

    def __init__(self, url: str, client: httpx.Client) -> None:
        self.url = url
        self.client = client
        self.pos = 0
        self.bytes_fetched = 0
        self.range_requests = 0
        h = client.head(url, follow_redirects=True)
        self.status_code = h.status_code
        self.size = int(h.headers.get("content-length", "0"))
        self.accept_ranges = h.headers.get("accept-ranges", "")

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def tell(self) -> int:
        return self.pos

    def seek(self, offset: int, whence: int = io.SEEK_SET) -> int:
        if whence == io.SEEK_SET:
            self.pos = offset
        elif whence == io.SEEK_CUR:
            self.pos += offset
        elif whence == io.SEEK_END:
            self.pos = self.size + offset
        return self.pos

    def readinto(self, b: bytearray | memoryview) -> int:
        n = len(b)
        if n == 0 or self.pos >= self.size:
            return 0
        end = min(self.size, self.pos + n) - 1
        r = self.client.get(self.url, headers={"Range": f"bytes={self.pos}-{end}"}, follow_redirects=True)
        if r.status_code not in (200, 206):
            raise OSError(f"HTTP {r.status_code} ao ler range de {self.url}")
        data = r.content[:n]
        b[: len(data)] = data
        self.pos += len(data)
        self.bytes_fetched += len(data)
        self.range_requests += 1
        return len(data)


def _atomic_write_bytes(dest: Path, payload: bytes) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.parent / f".tmp_{dest.name}_{uuid.uuid4().hex[:8]}"
    try:
        tmp.write_bytes(payload)
        os.replace(tmp, dest)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def _atomic_save_npz(dest: Path, **arrays: np.ndarray) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    buf = io.BytesIO()
    np.savez_compressed(buf, **arrays)
    _atomic_write_bytes(dest, buf.getvalue())


class ClutterClient:
    """Cliente regional de clutter WorldCover 10 m com cache atômico por bloco 1024x1024."""

    def __init__(
        self,
        cache_dir: Path | str = DEFAULT_CLUTTER_CACHE_DIR,
        offline: bool = False,
        timeout: float = 30.0,
    ) -> None:
        self.cache_dir = Path(cache_dir)
        self.offline = bool(offline)
        self.timeout = float(timeout)
        self._meta_mem: dict[str, dict[str, Any] | None] = {}
        self._blk_mem: dict[tuple[str, int, int], np.ndarray | None] = {}
        self.missing_blocks = 0
        self.http_requests = 0

    def _tile_dir(self, tname: str) -> Path:
        return self.cache_dir / tname

    def _meta_path(self, tname: str) -> Path:
        return self._tile_dir(tname) / "meta.json"

    def _ocean_path(self, tname: str) -> Path:
        return self._tile_dir(tname) / ".ocean"

    def _blk_path(self, tname: str, tr: int, tc: int) -> Path:
        return self._tile_dir(tname) / f"blk_{tr}_{tc}.npz"

    def _load_or_fetch_meta(self, tname: str, client: httpx.Client | None = None) -> dict[str, Any] | None:
        """Retorna metadados do COG (ou None se .ocean / indisponível offline)."""
        if tname in self._meta_mem:
            return self._meta_mem[tname]
        if self._ocean_path(tname).exists():
            self._meta_mem[tname] = None
            return None
        mp = self._meta_path(tname)
        if mp.exists():
            meta = json.loads(mp.read_text(encoding="utf-8"))
            self._meta_mem[tname] = meta
            return meta
        if self.offline:
            return None

        lk = _get_tile_lock(f"meta:{tname}")
        with lk:
            if self._ocean_path(tname).exists():
                self._meta_mem[tname] = None
                return None
            if mp.exists():
                meta = json.loads(mp.read_text(encoding="utf-8"))
                self._meta_mem[tname] = meta
                return meta
            url = worldcover_tile_url(tname)
            own_client = client is None
            c = client or httpx.Client(timeout=self.timeout, headers={"User-Agent": USER_AGENT})
            try:
                rf = _HttpRangeFile(url, c)
                if rf.status_code == 404:
                    _atomic_write_bytes(self._ocean_path(tname), b"")
                    self._meta_mem[tname] = None
                    return None
                if rf.status_code != 200:
                    raise OSError(f"HTTP {rf.status_code} ao consultar {url}")
                with tifffile.TiffFile(rf) as tf:
                    p = tf.pages[0]
                    tags = {t.name: t.value for t in p.tags.values()}
                    scale = tags["ModelPixelScaleTag"]
                    tie = tags["ModelTiepointTag"]
                    meta = {
                        "url": url,
                        "height": int(p.imagelength),
                        "width": int(p.imagewidth),
                        "tile_h": int(p.tilelength),
                        "tile_w": int(p.tilewidth),
                        "dx": float(scale[0]),
                        "dy": float(scale[1]),
                        "x0": float(tie[3]) - float(tie[0]) * float(scale[0]),
                        "y0": float(tie[4]) + float(tie[1]) * float(scale[1]),
                        "compression": int(p.compression),
                        "offsets": [int(x) for x in p.dataoffsets],
                        "counts": [int(x) for x in p.databytecounts],
                    }
                    self.http_requests += rf.range_requests + 1
                _atomic_write_bytes(mp, json.dumps(meta).encode("utf-8"))
                self._meta_mem[tname] = meta
                return meta
            finally:
                if own_client:
                    c.close()

    def _load_or_fetch_block(
        self,
        tname: str,
        meta: dict[str, Any],
        tr: int,
        tc: int,
        client: httpx.Client | None = None,
    ) -> np.ndarray | None:
        key = (tname, tr, tc)
        if key in self._blk_mem:
            return self._blk_mem[key]
        bp = self._blk_path(tname, tr, tc)
        if bp.exists():
            with np.load(bp) as npz:
                arr = np.array(npz["data"], dtype=np.uint8)
            self._blk_mem[key] = arr
            return arr
        if self.offline:
            self.missing_blocks += 1
            return None

        lk = _get_tile_lock(f"blk:{tname}:{tr}:{tc}")
        with lk:
            if bp.exists():
                with np.load(bp) as npz:
                    arr = np.array(npz["data"], dtype=np.uint8)
                self._blk_mem[key] = arr
                return arr
            ntx = (meta["width"] + meta["tile_w"] - 1) // meta["tile_w"]
            idx = tr * ntx + tc
            if idx < 0 or idx >= len(meta["offsets"]):
                return None
            off = meta["offsets"][idx]
            cnt = meta["counts"][idx]
            if cnt <= 0:
                arr = np.zeros((meta["tile_h"], meta["tile_w"]), dtype=np.uint8)
                _atomic_save_npz(bp, data=arr)
                self._blk_mem[key] = arr
                return arr

            own_client = client is None
            c = client or httpx.Client(timeout=self.timeout, headers={"User-Agent": USER_AGENT})
            try:
                r = c.get(meta["url"], headers={"Range": f"bytes={off}-{off + cnt - 1}"}, follow_redirects=True)
                self.http_requests += 1
                if r.status_code not in (200, 206):
                    raise OSError(f"HTTP {r.status_code} ao ler bloco {tname} ({tr},{tc})")
                raw = r.content
                # WorldCover usa DEFLATE (8) ou ZSTD/LZW via imagecodecs/zlib
                comp = int(meta.get("compression", 8))
                if comp == 8:
                    import zlib
                    dec = zlib.decompress(raw)
                elif comp == 1:
                    dec = raw
                else:
                    import imagecodecs
                    dec = imagecodecs.zlib_decode(raw) if comp == 32946 else imagecodecs.lzw_decode(raw)
                arr = np.frombuffer(dec, dtype=np.uint8).reshape((meta["tile_h"], meta["tile_w"])).copy()
                _atomic_save_npz(bp, data=arr)
                self._blk_mem[key] = arr
                return arr
            finally:
                if own_client:
                    c.close()

    def prefetch_bbox(
        self,
        south: float,
        west: float,
        north: float,
        east: float,
        cancel_event: threading.Event | None = None,
    ) -> dict[str, Any]:
        """Pré-carrega todos os blocos COG que cobrem o bbox no processo pai (Q1 spawn-safe)."""
        lat_start = int(math.floor(max(-90.0, south) / 3.0)) * 3
        lat_end = int(math.floor(min(89.999999, north) / 3.0)) * 3
        lon_start = int(math.floor(max(-180.0, west) / 3.0)) * 3
        lon_end = int(math.floor(min(179.999999, east) / 3.0)) * 3

        blocks_total = 0
        blocks_missing = 0
        warnings: list[str] = []

        with httpx.Client(timeout=self.timeout, headers={"User-Agent": USER_AGENT}) as client:
            for lat0 in range(lat_start, lat_end + 1, 3):
                for lon0 in range(lon_start, lon_end + 1, 3):
                    if cancel_event is not None and cancel_event.is_set():
                        return {"cancelled": True, "blocks_total": blocks_total, "blocks_missing": blocks_missing, "warnings": warnings}
                    tname = worldcover_tile_name(lat0, lon0)
                    try:
                        meta = self._load_or_fetch_meta(tname, client=client)
                    except Exception as exc:
                        warnings.append(f"Clutter indisponível para tile {tname}: {exc}")
                        blocks_missing += 1
                        continue
                    if meta is None:
                        if not self._ocean_path(tname).exists():
                            blocks_missing += 1
                            warnings.append(f"Tile de clutter {tname} não está no cache (modo offline).")
                        continue

                    r_min = max(0, int((meta["y0"] - min(north, lat0 + 3.0)) / meta["dy"]))
                    r_max = min(meta["height"] - 1, int((meta["y0"] - max(south, float(lat0))) / meta["dy"]))
                    c_min = max(0, int((max(west, float(lon0)) - meta["x0"]) / meta["dx"]))
                    c_max = min(meta["width"] - 1, int((min(east, lon0 + 3.0) - meta["x0"]) / meta["dx"]))

                    tr0, tr1 = r_min // meta["tile_h"], r_max // meta["tile_h"]
                    tc0, tc1 = c_min // meta["tile_w"], c_max // meta["tile_w"]
                    for tr in range(tr0, tr1 + 1):
                        for tc in range(tc0, tc1 + 1):
                            if cancel_event is not None and cancel_event.is_set():
                                return {"cancelled": True, "blocks_total": blocks_total, "blocks_missing": blocks_missing, "warnings": warnings}
                            blocks_total += 1
                            try:
                                blk = self._load_or_fetch_block(tname, meta, tr, tc, client=client)
                                if blk is None:
                                    blocks_missing += 1
                            except Exception as exc:
                                blocks_missing += 1
                                warnings.append(f"Falha ao baixar bloco {tname} ({tr},{tc}): {exc}")

        if blocks_missing > 0 and not warnings:
            warnings.append("Parte da área de clutter não está no cache local; pontos sem cache foram calculados sem perda de clutter.")
        return {
            "cancelled": False,
            "blocks_total": blocks_total,
            "blocks_missing": blocks_missing,
            "warnings": warnings,
        }

    def sample_class(self, lat: float, lon: float) -> tuple[int, bool]:
        """Retorna (classe_worldcover, cache_miss) no ponto (lat, lon)."""
        lat0, lon0 = worldcover_tile_index(lat, lon)
        tname = worldcover_tile_name(lat0, lon0)
        try:
            meta = self._load_or_fetch_meta(tname)
        except Exception:
            self.missing_blocks += 1
            return 0, True
        if meta is None:
            if self._ocean_path(tname).exists():
                return 80, False
            self.missing_blocks += 1
            return 0, True
        row = max(0, min(meta["height"] - 1, int((meta["y0"] - float(lat)) / meta["dy"])))
        col = max(0, min(meta["width"] - 1, int((float(lon) - meta["x0"]) / meta["dx"])))
        tr, tc = row // meta["tile_h"], col // meta["tile_w"]
        try:
            blk = self._load_or_fetch_block(tname, meta, tr, tc)
        except Exception:
            self.missing_blocks += 1
            return 0, True
        if blk is None:
            return 0, True
        return int(blk[row % meta["tile_h"], col % meta["tile_w"]]), False
