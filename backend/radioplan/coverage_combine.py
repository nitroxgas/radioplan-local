"""Combinação de múltiplas coberturas RF (Marco 4 — C1, C3, C4, C5).

Opera raster-para-raster em EPSG:4326 diretamente sobre os arquivos grid.npz
salvos pelas coberturas individuais (sem recalcular RF/ITM).
"""
from __future__ import annotations

import io
import math
import zipfile
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

import numpy as np
from PIL import Image

from .coverage import KML_NS, parse_hex_color

MAX_COMBINED_SOURCES = 20
MAX_GRID_DIM = 1024
MIN_GRID_DIM = 64

# Paleta distinta para o modo Redundância (Sobreposição) — C5
OVERLAP_COLORS: dict[int, tuple[int, int, int]] = {
    1: (56, 189, 248),   # #38bdf8 — 1 estação
    2: (168, 85, 247),   # #a855f7 — 2 estações
    3: (249, 115, 22),   # #f97316 — 3+ estações
}


def compute_common_grid_shape(
    north: float,
    south: float,
    east: float,
    west: float,
    max_dim: int = MAX_GRID_DIM,
    min_dim: int = MIN_GRID_DIM,
) -> tuple[int, int, float, float]:
    """Calcula (width, height, span_ew_km, span_ns_km) proporcional a cos(lat_mid) (C4)."""
    if north <= south:
        raise ValueError("limites norte/sul inválidos")
    span_lon = east - west
    if span_lon <= 0.0:
        raise ValueError("limites leste/oeste inválidos")
    if span_lon > 180.0:
        raise ValueError("alcance longitudinal excede 180° (cruzamento de antimeridiano não suportado)")

    lat_mid = 0.5 * (north + south)
    cos_mid = max(0.05, math.cos(math.radians(lat_mid)))
    span_ns_km = (north - south) * 111.32
    span_ew_km = span_lon * 111.32 * cos_mid

    if span_ew_km >= span_ns_km:
        width = max_dim
        height = int(round(max_dim * (span_ns_km / max(span_ew_km, 1e-6))))
    else:
        height = max_dim
        width = int(round(max_dim * (span_ew_km / max(span_ns_km, 1e-6))))

    width = max(min_dim, min(max_dim, width))
    height = max(min_dim, min(max_dim, height))
    return width, height, span_ew_km, span_ns_km


def resample_raster_to_grid(
    src_rx: np.ndarray,
    src_north: float,
    src_south: float,
    src_east: float,
    src_west: float,
    dst_lats: np.ndarray,
    dst_lons: np.ndarray,
) -> np.ndarray:
    """Re-amostra raster EPSG:4326 (src_rx) para centros (dst_lats, dst_lons) (C1).

    Usa interpolação bilinear mascarada apenas com vizinhos finitos, com fallback
    para o vizinho mais próximo nas bordas com NaN para não encolher o contorno.
    """
    src_h, src_w = src_rx.shape
    out_h = dst_lats.shape[0]
    out_w = dst_lons.shape[0]
    out = np.full((out_h, out_w), np.nan, dtype=np.float32)

    if src_h == 0 or src_w == 0 or src_north <= src_south or src_east <= src_west:
        return out

    row_mask = (dst_lats <= src_north) & (dst_lats >= src_south)
    col_mask = (dst_lons >= src_west) & (dst_lons <= src_east)
    if not np.any(row_mask) or not np.any(col_mask):
        return out

    r_idx = np.nonzero(row_mask)[0]
    c_idx = np.nonzero(col_mask)[0]

    y_f = (src_north - dst_lats[r_idx]) / (src_north - src_south) * src_h - 0.5
    x_f = (dst_lons[c_idx] - src_west) / (src_east - src_west) * src_w - 0.5
    y_f = np.clip(y_f, 0.0, src_h - 1.0)
    x_f = np.clip(x_f, 0.0, src_w - 1.0)

    r0 = np.floor(y_f).astype(np.int32)
    c0 = np.floor(x_f).astype(np.int32)
    r1 = np.minimum(r0 + 1, src_h - 1)
    c1 = np.minimum(c0 + 1, src_w - 1)
    wy = (y_f - r0).astype(np.float64)[:, None]
    wx = (x_f - c0).astype(np.float64)[None, :]

    v00 = src_rx[np.ix_(r0, c0)].astype(np.float64)
    v01 = src_rx[np.ix_(r0, c1)].astype(np.float64)
    v10 = src_rx[np.ix_(r1, c0)].astype(np.float64)
    v11 = src_rx[np.ix_(r1, c1)].astype(np.float64)

    w00 = (1.0 - wy) * (1.0 - wx)
    w01 = (1.0 - wy) * wx
    w10 = wy * (1.0 - wx)
    w11 = wy * wx

    m00 = np.isfinite(v00)
    m01 = np.isfinite(v01)
    m10 = np.isfinite(v10)
    m11 = np.isfinite(v11)

    w_sum = (
        np.where(m00, w00, 0.0)
        + np.where(m01, w01, 0.0)
        + np.where(m10, w10, 0.0)
        + np.where(m11, w11, 0.0)
    )
    v_sum = (
        np.where(m00, v00 * w00, 0.0)
        + np.where(m01, v01 * w01, 0.0)
        + np.where(m10, v10 * w10, 0.0)
        + np.where(m11, v11 * w11, 0.0)
    )

    interp = np.full(v00.shape, np.nan, dtype=np.float64)
    has_any = w_sum > 0.0
    interp[has_any] = v_sum[has_any] / w_sum[has_any]

    rn = np.clip(np.rint(y_f).astype(np.int32), 0, src_h - 1)
    cn = np.clip(np.rint(x_f).astype(np.int32), 0, src_w - 1)
    vn = src_rx[np.ix_(rn, cn)].astype(np.float64)
    fallback_mask = (~has_any) & np.isfinite(vn)
    interp[fallback_mask] = vn[fallback_mask]

    out[np.ix_(r_idx, c_idx)] = interp.astype(np.float32)
    return out


def compute_row_areas_km2(
    north: float,
    south: float,
    east: float,
    west: float,
    height: int,
    width: int,
) -> np.ndarray:
    """Área de 1 pixel (km²) por linha, ponderada por cos(lat) (mesma convenção de coverage.py)."""
    dlat_deg = (north - south) / height
    dlon_deg = (east - west) / width
    lat_centers = north - (np.arange(height) + 0.5) * dlat_deg
    dy_km = dlat_deg * 111.32
    dx_km_row = dlon_deg * 111.32 * np.cos(np.radians(lat_centers))
    return np.maximum(0.0, dy_km * dx_km_row)


def combine_coverage_grids(
    sources: list[dict[str, Any]],
) -> dict[str, Any]:
    """Combina >= 2 coberturas carregadas a partir dos seus grid.npz (C1, C3, C4).

    Cada item de sources deve conter:
      - id, name, site_name, lat, lon, freq_mhz, max_range_km, total_area_km2
      - grid_path: Path para o grid.npz existente
    """
    if len(sources) < 2:
        raise ValueError("selecione ao menos 2 coberturas únicas para combinar")
    if len(sources) > MAX_COMBINED_SOURCES:
        raise ValueError(f"limite máximo de {MAX_COMBINED_SOURCES} coberturas por combinação")

    loaded: list[dict[str, Any]] = []
    for src in sources:
        gp = Path(src["grid_path"])
        if not gp.is_file():
            raise ValueError(f"arquivo grid.npz ausente para a cobertura '{src['name']}' (id={src['id']})")
        try:
            with np.load(str(gp)) as data:
                rx_dbm = np.array(data["rx_dbm"], dtype=np.float32)
                north = float(data["north"])
                south = float(data["south"])
                east = float(data["east"])
                west = float(data["west"])
                weak_thr = float(data["weak_threshold_dbm"])
                strong_thr = float(data["strong_threshold_dbm"])
        except Exception as exc:
            raise ValueError(
                f"grid.npz corrompido ou ilegível para a cobertura '{src['name']}' (id={src['id']}): {exc}"
            ) from exc
        if rx_dbm.ndim != 2 or rx_dbm.size == 0:
            raise ValueError(f"grade inválida para a cobertura '{src['name']}' (id={src['id']})")
        loaded.append({
            **src,
            "rx_dbm": rx_dbm,
            "north": north,
            "south": south,
            "east": east,
            "west": west,
            "weak_thr": weak_thr,
            "strong_thr": strong_thr,
        })

    union_north = max(s["north"] for s in loaded)
    union_south = min(s["south"] for s in loaded)
    union_east = max(s["east"] for s in loaded)
    union_west = min(s["west"] for s in loaded)

    width, height, span_ew_km, span_ns_km = compute_common_grid_shape(
        union_north, union_south, union_east, union_west
    )

    warnings: list[str] = []
    if max(span_ew_km, span_ns_km) > 100.0:
        warnings.append(
            f"Extensão combinada de {max(span_ew_km, span_ns_km):.0f} km (> 100 km): "
            "pode haver distorção visual em Web Mercator e redução de detalhe por pixel."
        )

    dlat = (union_north - union_south) / height
    dlon = (union_east - union_west) / width
    dst_lats = union_north - (np.arange(height, dtype=np.float64) + 0.5) * dlat
    dst_lons = union_west + (np.arange(width, dtype=np.float64) + 0.5) * dlon

    row_area_km2 = compute_row_areas_km2(union_north, union_south, union_east, union_west, height, width)

    best_class = np.zeros((height, width), dtype=np.uint8)
    overlap_count = np.zeros((height, width), dtype=np.uint8)
    best_rx_dbm = np.full((height, width), np.nan, dtype=np.float32)

    individual_max_total_km2 = 0.0

    for s in loaded:
        res_rx = resample_raster_to_grid(
            s["rx_dbm"],
            s["north"],
            s["south"],
            s["east"],
            s["west"],
            dst_lats,
            dst_lons,
        )
        valid = np.isfinite(res_rx)
        cls = np.zeros((height, width), dtype=np.uint8)
        cls[valid & (res_rx >= s["weak_thr"]) & (res_rx < s["strong_thr"])] = 1
        cls[valid & (res_rx >= s["strong_thr"])] = 2

        best_class = np.maximum(best_class, cls)
        overlap_count = (overlap_count.astype(np.uint16) + (cls >= 1).astype(np.uint16)).clip(0, 255).astype(np.uint8)

        better_rx = valid & (~np.isfinite(best_rx_dbm) | (res_rx > best_rx_dbm))
        best_rx_dbm[better_rx] = res_rx[better_rx]

        indiv_area = float(np.sum(row_area_km2[:, None] * (cls >= 1)))
        if indiv_area > individual_max_total_km2:
            individual_max_total_km2 = indiv_area

    area_weak_km2 = float(np.sum(row_area_km2[:, None] * (best_class == 1)))
    area_strong_km2 = float(np.sum(row_area_km2[:, None] * (best_class == 2)))
    area_total_km2 = area_weak_km2 + area_strong_km2
    area_overlap_2plus_km2 = float(np.sum(row_area_km2[:, None] * (overlap_count >= 2)))
    gain_km2 = max(0.0, area_total_km2 - individual_max_total_km2)

    return {
        "combined_class": best_class,
        "overlap_count": overlap_count,
        "best_rx_dbm": best_rx_dbm,
        "bounds": {
            "north": union_north,
            "south": union_south,
            "east": union_east,
            "west": union_west,
        },
        "width": width,
        "height": height,
        "area_weak_km2": round(area_weak_km2, 4),
        "area_strong_km2": round(area_strong_km2, 4),
        "area_total_km2": round(area_total_km2, 4),
        "area_overlap_2plus_km2": round(area_overlap_2plus_km2, 4),
        "individual_max_total_km2": round(individual_max_total_km2, 4),
        "gain_km2": round(gain_km2, 4),
        "warnings": warnings,
    }


def render_combined_overlay_png(
    combined_class: np.ndarray,
    overlap_count: np.ndarray,
    mode: str = "best_signal",
    weak_color: str = "#ffff00",
    strong_color: str = "#00ff00",
    opacity: float = 0.55,
    show_weak: bool = True,
    show_strong: bool = True,
) -> bytes:
    """Renderiza PNG RGBA transparente em memória a partir de combined_grid.npz (C5)."""
    height, width = combined_class.shape
    rgba = np.zeros((height, width, 4), dtype=np.uint8)
    alpha = max(0, min(255, int(round(opacity * 255))))

    if mode == "overlap":
        r1, g1, b1 = OVERLAP_COLORS[1]
        r2, g2, b2 = OVERLAP_COLORS[2]
        r3, g3, b3 = OVERLAP_COLORS[3]
        rgba[overlap_count == 1] = (r1, g1, b1, alpha)
        rgba[overlap_count == 2] = (r2, g2, b2, alpha)
        rgba[overlap_count >= 3] = (r3, g3, b3, alpha)
    else:
        wr, wg, wb = parse_hex_color(weak_color)
        sr, sg, sb = parse_hex_color(strong_color)
        if show_weak:
            rgba[combined_class == 1] = (wr, wg, wb, alpha)
        if show_strong:
            rgba[combined_class == 2] = (sr, sg, sb, alpha)

    img = Image.fromarray(rgba, mode="RGBA")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def render_combined_overlay_from_npz(
    grid_path: Path,
    mode: str = "best_signal",
    weak_color: str = "#ffff00",
    strong_color: str = "#00ff00",
    opacity: float = 0.55,
    show_weak: bool = True,
    show_strong: bool = True,
) -> bytes:
    with np.load(str(grid_path)) as data:
        combined_class = data["combined_class"]
        overlap_count = data["overlap_count"]
    return render_combined_overlay_png(
        combined_class=combined_class,
        overlap_count=overlap_count,
        mode=mode,
        weak_color=weak_color,
        strong_color=strong_color,
        opacity=opacity,
        show_weak=show_weak,
        show_strong=show_strong,
    )


def build_combined_kmz_bytes(
    name: str,
    mode: str,
    bounds: dict[str, float],
    sources_snapshot: list[dict[str, Any]],
    overlay_png_bytes: bytes,
) -> bytes:
    """Monta KMZ (ZIP com doc.kml UTF-8 via ElementTree + overlay.png) (C5)."""
    ET.register_namespace("", KML_NS)
    kml = ET.Element(f"{{{KML_NS}}}kml")
    doc = ET.SubElement(kml, f"{{{KML_NS}}}Document")
    mode_label = "Redundância (Sobreposição)" if mode == "overlap" else "Melhor Sinal (Fraco/Forte)"
    ET.SubElement(doc, f"{{{KML_NS}}}name").text = name
    desc_lines = [
        f"Modo: {mode_label}",
        f"Coberturas combinadas: {len(sources_snapshot)}",
    ]
    if mode == "overlap":
        desc_lines.append("Legenda: Azul (#38bdf8) = 1 estação | Roxo (#a855f7) = 2 estações | Laranja (#f97316) = 3+ estações")
    else:
        desc_lines.append("Legenda: Melhor classe de sinal (Fraco / Forte) entre as estações selecionadas")
    ET.SubElement(doc, f"{{{KML_NS}}}description").text = "\n".join(desc_lines)

    overlay = ET.SubElement(doc, f"{{{KML_NS}}}GroundOverlay")
    ET.SubElement(overlay, f"{{{KML_NS}}}name").text = f"{name} - {mode_label}"
    icon = ET.SubElement(overlay, f"{{{KML_NS}}}Icon")
    ET.SubElement(icon, f"{{{KML_NS}}}href").text = "overlay.png"
    box = ET.SubElement(overlay, f"{{{KML_NS}}}LatLonBox")
    ET.SubElement(box, f"{{{KML_NS}}}north").text = f"{bounds['north']:.8f}"
    ET.SubElement(box, f"{{{KML_NS}}}south").text = f"{bounds['south']:.8f}"
    ET.SubElement(box, f"{{{KML_NS}}}east").text = f"{bounds['east']:.8f}"
    ET.SubElement(box, f"{{{KML_NS}}}west").text = f"{bounds['west']:.8f}"

    for src in sources_snapshot:
        pm = ET.SubElement(doc, f"{{{KML_NS}}}Placemark")
        ET.SubElement(pm, f"{{{KML_NS}}}name").text = src.get("site_name") or src.get("name") or f"Site {src.get('id')}"
        ET.SubElement(pm, f"{{{KML_NS}}}description").text = (
            f"Cobertura: {src.get('name', '')} | Freq: {src.get('freq_mhz', '')} MHz"
        )
        pt = ET.SubElement(pm, f"{{{KML_NS}}}Point")
        ET.SubElement(pt, f"{{{KML_NS}}}coordinates").text = f"{float(src['lon']):.8f},{float(src['lat']):.8f},0"

    kml_bytes = ET.tostring(kml, encoding="utf-8", xml_declaration=True)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("doc.kml", kml_bytes)
        zf.writestr("overlay.png", overlay_png_bytes)
    return buf.getvalue()
