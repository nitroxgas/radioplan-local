"""Exportação direta para PDF (.pdf real UTF-8 PT-BR via fpdf2 + DejaVuSans) — Marco 6 (P2).

Zero Chromium/WeasyPrint/wkhtmltopdf em runtime; 100% pure-Python + Pillow.
"""
from __future__ import annotations

import base64
import io
import math
from datetime import datetime
from pathlib import Path
from typing import Any

from fpdf import FPDF
from PIL import Image, ImageDraw

FONTS_DIR = Path(__file__).resolve().parent / "fonts"
FONT_REGULAR = FONTS_DIR / "DejaVuSans.ttf"
FONT_BOLD = FONTS_DIR / "DejaVuSans-Bold.ttf"
MAX_MAP_IMAGE_BYTES = 10 * 1024 * 1024  # 10 MB (P2)


def decode_and_validate_map_image(map_image_base64: str | None) -> Image.Image | None:
    """Decodifica e valida imagem base64 opcional (teto 10 MB, aberta via Pillow — P2).

    Retorna None apenas quando omitida/vazia (aciona fallback server-side).
    Levanta ValueError (HTTP 422) se exceder 10 MB ou se não for imagem válida.
    """
    if map_image_base64 is None:
        return None
    s = map_image_base64.strip()
    if not s:
        return None
    if "," in s and s.lower().startswith("data:"):
        s = s.split(",", 1)[1].strip()
    try:
        raw = base64.b64decode(s, validate=True)
    except Exception as exc:
        raise ValueError("map_image_base64 inválido (base64 malformado)") from exc
    if len(raw) > MAX_MAP_IMAGE_BYTES:
        raise ValueError("map_image_base64 excede o limite máximo de 10 MB")
    try:
        im = Image.open(io.BytesIO(raw))
        im.load()
        return im.convert("RGB")
    except Exception as exc:
        raise ValueError(f"map_image_base64 não é uma imagem válida: {exc}") from exc


def _new_pdf(title: str, subtitle: str) -> FPDF:
    pdf = FPDF(orientation="P", unit="mm", format="A4")
    pdf.set_auto_page_break(auto=True, margin=14)
    pdf.add_font("DejaVu", "", str(FONT_REGULAR))
    pdf.add_font("DejaVu", "B", str(FONT_BOLD))
    pdf.add_page()

    # Cabeçalho limpo
    pdf.set_fill_color(15, 23, 42)
    pdf.rect(0, 0, 210, 24, style="F")
    pdf.set_xy(12, 5)
    pdf.set_text_color(248, 250, 252)
    pdf.set_font("DejaVu", "B", 13)
    pdf.cell(0, 7, f"RadioPlan Local — {title}", new_x="LMARGIN", new_y="NEXT")
    pdf.set_x(12)
    pdf.set_text_color(148, 163, 184)
    pdf.set_font("DejaVu", "", 8.5)
    now_str = datetime.now().strftime("%d/%m/%Y %H:%M")
    pdf.cell(0, 5, f"{subtitle}  •  Gerado em {now_str}", new_x="LMARGIN", new_y="NEXT")
    pdf.set_y(28)
    pdf.set_text_color(15, 23, 42)
    return pdf


def _make_server_fallback_map(
    overlay_png_bytes: bytes,
    bounds: dict[str, float],
    tx_points: list[tuple[float, float, str]],
    legend_text: str,
) -> Image.Image:
    """Composição server-side limpa sobre fundo claro com marcadores TX e legenda (fallback P2)."""
    canvas_w, canvas_h = 900, 560
    bg = Image.new("RGBA", (canvas_w, canvas_h), (241, 245, 249, 255))
    draw = ImageDraw.Draw(bg)

    # Grade de fundo sutil
    for x in range(0, canvas_w, 60):
        draw.line([(x, 0), (x, canvas_h - 40)], fill=(226, 232, 240, 255), width=1)
    for y in range(0, canvas_h - 40, 60):
        draw.line([(0, y), (canvas_w, y)], fill=(226, 232, 240, 255), width=1)

    with Image.open(io.BytesIO(overlay_png_bytes)) as ov:
        ov_rgba = ov.convert("RGBA")
        # Mantém proporção na área útil
        pad = 24
        max_w = canvas_w - 2 * pad
        max_h = canvas_h - 40 - 2 * pad
        scale = min(max_w / max(1, ov_rgba.width), max_h / max(1, ov_rgba.height))
        nw = max(1, int(round(ov_rgba.width * scale)))
        nh = max(1, int(round(ov_rgba.height * scale)))
        ox = (canvas_w - nw) // 2
        oy = pad + (max_h - nh) // 2
        resized = ov_rgba.resize((nw, nh), Image.Resampling.BILINEAR)
        bg.alpha_composite(resized, dest=(ox, oy))

        north, south = bounds["north"], bounds["south"]
        east, west = bounds["east"], bounds["west"]
        for lat, lon, _label in tx_points:
            if north > south and east > west:
                px = ox + int(round((lon - west) / (east - west) * nw))
                py = oy + int(round((north - lat) / (north - south) * nh))
                if 0 <= px < canvas_w and 0 <= py < canvas_h - 40:
                    draw.ellipse((px - 7, py - 7, px + 7, py + 7), fill=(249, 115, 22, 255), outline=(255, 255, 255, 255), width=2)

    # Rodapé de legenda
    draw.rectangle((0, canvas_h - 36, canvas_w, canvas_h), fill=(15, 23, 42, 255))
    return bg.convert("RGB")


def _embed_pil_image(pdf: FPDF, img: Image.Image, max_w_mm: float = 186.0, max_h_mm: float = 108.0) -> None:
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    ratio = img.width / max(1, img.height)
    w = max_w_mm
    h = w / ratio
    if h > max_h_mm:
        h = max_h_mm
        w = h * ratio
    x = (210.0 - w) / 2.0
    y = pdf.get_y()
    pdf.image(buf, x=x, y=y, w=w, h=h)
    pdf.set_y(y + h + 4)


def _draw_kv_table(pdf: FPDF, title: str, rows: list[tuple[str, str]]) -> None:
    """Tabela chave/valor com multi_cell sincronizado nas 2 colunas e quebra de página segura (M9-4 / A7)."""
    pdf.set_font("DejaVu", "B", 10)
    pdf.set_text_color(15, 23, 42)
    if pdf.get_y() + 14.0 > pdf.page_break_trigger:
        pdf.add_page()
    pdf.cell(0, 6.5, title, new_x="LMARGIN", new_y="NEXT")
    col_w1, col_w2 = 76.0, 110.0
    pad_x, pad_y, line_h = 1.6, 1.2, 4.4
    fill = False
    pdf.set_draw_color(148, 163, 184)
    pdf.set_line_width(0.2)
    for k, v in rows:
        k_txt = str(k)
        v_txt = str(v)
        pdf.set_font("DejaVu", "B", 8.2)
        lines1 = pdf.multi_cell(col_w1 - 2 * pad_x, line_h, k_txt, dry_run=True, output="LINES") or [""]
        pdf.set_font("DejaVu", "", 8.2)
        lines2 = pdf.multi_cell(col_w2 - 2 * pad_x, line_h, v_txt, dry_run=True, output="LINES") or [""]
        row_h = max(6.0, max(len(lines1), len(lines2)) * line_h + 2 * pad_y)
        if pdf.get_y() + row_h > pdf.page_break_trigger:
            pdf.add_page()
        x0 = pdf.l_margin
        y0 = pdf.get_y()
        pdf.set_fill_color(248, 250, 252) if fill else pdf.set_fill_color(255, 255, 255)
        pdf.rect(x0, y0, col_w1, row_h, style="DF")
        pdf.rect(x0 + col_w1, y0, col_w2, row_h, style="DF")
        pdf.set_text_color(15, 23, 42)
        pdf.set_font("DejaVu", "B", 8.2)
        pdf.set_xy(x0 + pad_x, y0 + pad_y)
        pdf.multi_cell(col_w1 - 2 * pad_x, line_h, k_txt, border=0, fill=False)
        pdf.set_font("DejaVu", "", 8.2)
        pdf.set_xy(x0 + col_w1 + pad_x, y0 + pad_y)
        pdf.multi_cell(col_w2 - 2 * pad_x, line_h, v_txt, border=0, fill=False)
        pdf.set_xy(x0, y0 + row_h)
        fill = not fill
    pdf.ln(3)


def build_coverage_pdf(
    cov: dict[str, Any],
    overlay_png_bytes: bytes,
    map_img: Image.Image | None = None,
    coords_info: dict[str, Any] | None = None,
    antenna_name: str | None = None,
    population: dict[str, Any] | None = None,
) -> bytes:
    """Gera PDF completo de cobertura individual em PT-BR (P2)."""
    pdf = _new_pdf("Relatório de Cobertura RF", cov["name"])
    img = map_img or _make_server_fallback_map(
        overlay_png_bytes,
        cov["bounds"],
        [(cov["lat"], cov["lon"], cov.get("site_name") or cov["name"])],
        f"Fraco >= {cov['weak_threshold_dbm']} dBm | Forte >= {cov['strong_threshold_dbm']} dBm",
    )
    _embed_pil_image(pdf, img)

    params = cov.get("params") or {}
    coord_str = f"{cov['lat']:.6f}°, {cov['lon']:.6f}°"
    if coords_info:
        dms = coords_info.get("dms", {}).get("formatted", "")
        qra = coords_info.get("qra", {}).get("qra6", "")
        utm = (coords_info.get("utm") or {}).get("formatted", "")
        coord_str = f"{coord_str}  |  DMS: {dms}  |  QRA: {qra}" + (f"  |  UTM: {utm}" if utm else "")

    ant_label = antenna_name or str(params.get("antenna_type", "Omni"))
    rows = [
        ("Site / Estação", cov.get("site_name") or cov["name"]),
        ("Coordenadas", coord_str),
        ("Frequência / Alcance", f"{cov['freq_mhz']} MHz  •  Alcance {cov['max_range_km']} km  •  Resolução: {cov['resolution']}"),
        ("Potência / Alturas", f"{params.get('tx_power_w', '—')} W  •  TX {cov['antenna_height_m']} m  •  Móvel {cov['mobile_height_m']} m"),
        ("Antena / Azimute / Tilt", f"{ant_label}  •  Azimute {params.get('antenna_azimuth_deg', 0)}°  •  Tilt {cov.get('tilt_deg', 0.0)}°"),
        ("Limiares de Sinal", f"Fraco ≥ {cov['weak_threshold_dbm']} dBm  •  Forte ≥ {cov['strong_threshold_dbm']} dBm"),
        ("Área Fraco / Forte", f"Fraco: {cov['weak_area_km2']:.2f} km²  •  Forte: {cov['strong_area_km2']:.2f} km²"),
        ("Área Total Coberta", f"{cov['total_area_km2']:.2f} km²"),
    ]
    if params.get("clutter_enabled"):
        rows.append(("Clutter (ESA WorldCover 2021, 10 m)", "Ativo (aproximação por classe no terminal AGL)"))
    else:
        rows.append(("Clutter (uso do solo)", "Desligado"))
    if population:
        rows.append((
            "População Coberta",
            (
                f"Forte: {population.get('population_strong', 0):,}  •  "
                f"Fraco: {population.get('population_weak', 0):,}  •  "
                f"Total: {population.get('population_total', 0):,}"
            ).replace(",", "."),
        ))
        rows.append(("Fonte População", str(population.get("source") or "WorldPop 2020 constrained (UNadj), ~100 m")))
    else:
        rows.append(("População Coberta", "Não calculada"))
    _draw_kv_table(pdf, "Parâmetros RF e Áreas de Cobertura", rows)
    return bytes(pdf.output())


def build_combined_coverage_pdf(
    comb: dict[str, Any],
    mode: str,
    overlay_png_bytes: bytes,
    map_img: Image.Image | None = None,
    population: dict[str, Any] | None = None,
) -> bytes:
    """Gera PDF completo de cobertura combinada em PT-BR (P2)."""
    mode_label = "Redundância (Sobreposição)" if mode == "overlap" else "Melhor Sinal (Fraco/Forte)"
    pdf = _new_pdf("Relatório de Cobertura Combinada", f"{comb['name']} — {mode_label}")

    tx_pts = [(float(s["lat"]), float(s["lon"]), s.get("site_name") or s.get("name") or "") for s in comb.get("sources", [])]
    img = map_img or _make_server_fallback_map(overlay_png_bytes, comb["bounds"], tx_pts, mode_label)
    _embed_pil_image(pdf, img)

    legend_desc = (
        "1 estação (Azul) • 2 estações (Roxo) • ≥ 3 estações (Laranja)"
        if mode == "overlap"
        else "Melhor classe de sinal entre estações (Fraco / Forte)"
    )
    rows = [
        ("Modo de Visualização", f"{mode_label} — {legend_desc}"),
        ("Estações Combinadas", f"{len(comb.get('sources', []))} coberturas"),
        ("Área Total Combinada", f"{comb['area_total_km2']:.2f} km²"),
        ("Área Forte / Fraco", f"Forte: {comb['area_strong_km2']:.2f} km²  •  Fraco: {comb['area_weak_km2']:.2f} km²"),
        ("Sobreposição (≥ 2 est.)", f"{comb['area_overlap_2plus_km2']:.2f} km²"),
        ("Ganho vs Maior Indiv.", f"+{comb['gain_km2']:.2f} km²"),
    ]
    if population:
        pop_txt = (
            f"Forte: {population.get('population_strong', 0):,}  •  "
            f"Fraco: {population.get('population_weak', 0):,}  •  "
            f"Total: {population.get('population_total', 0):,}"
        ).replace(",", ".")
        if population.get("population_redundant") is not None:
            pop_txt += f"  •  Redundância (≥ 2 est.): {population['population_redundant']:,}".replace(",", ".")
        rows.append(("População Coberta (sem dupla contagem)", pop_txt))
        rows.append(("Fonte População", str(population.get("source") or "WorldPop 2020 constrained (UNadj), ~100 m")))
    else:
        rows.append(("População Coberta", "Não calculada"))
    _draw_kv_table(pdf, "Resumo da Combinação", rows)

    # Tabela de estações participantes (snapshot resiliente)
    pdf.set_font("DejaVu", "B", 10)
    pdf.cell(0, 6.5, "Estações Participantes", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("DejaVu", "B", 8)
    pdf.set_fill_color(226, 232, 240)
    pdf.cell(62, 6, " Cobertura / Site", border=1, fill=True)
    pdf.cell(48, 6, " Coordenadas", border=1, fill=True)
    pdf.cell(36, 6, " Frequência", border=1, fill=True)
    pdf.cell(40, 6, " Área Indiv.", border=1, fill=True, new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("DejaVu", "", 8)
    for s in comb.get("sources", []):
        label = (s.get("site_name") or s.get("name") or "")[:32]
        pdf.cell(62, 5.5, f" {label}", border=1)
        pdf.cell(48, 5.5, f" {float(s['lat']):.4f}°, {float(s['lon']):.4f}°", border=1)
        pdf.cell(36, 5.5, f" {s.get('freq_mhz', '—')} MHz", border=1)
        pdf.cell(40, 5.5, f" {float(s.get('total_area_km2', 0.0)):.2f} km²", border=1, new_x="LMARGIN", new_y="NEXT")

    return bytes(pdf.output())


def _draw_vector_profile_chart(pdf: FPDF, profile: list[dict[str, Any]]) -> None:
    """Desenha gráfico vetorial de perfil de elevação + curvatura k=4/3 + LoS + 1ª Fresnel direto no fpdf2 (P2)."""
    x0, y0, w, h = 14.0, pdf.get_y(), 182.0, 66.0
    pad_l, pad_r, pad_t, pad_b = 14.0, 4.0, 6.0, 10.0
    gx, gy = x0 + pad_l, y0 + pad_t
    gw, gh = w - pad_l - pad_r, h - pad_t - pad_b

    pdf.set_fill_color(248, 250, 252)
    pdf.set_draw_color(203, 213, 225)
    pdf.rect(x0, y0, w, h, style="DF")

    if len(profile) < 2:
        pdf.set_xy(x0 + 8, y0 + 26)
        pdf.set_font("DejaVu", "", 9)
        pdf.set_text_color(100, 116, 139)
        pdf.cell(w - 16, 6, "Perfil de elevação indisponível no modo offline sem tile DEM em cache.", align="C")
        pdf.set_text_color(15, 23, 42)
        pdf.set_y(y0 + h + 4)
        return

    max_d = max(float(p["distance_m"]) for p in profile) or 1.0
    ys: list[float] = []
    for p in profile:
        tb = float(p["terrain_m"]) + float(p.get("bulge_m", 0.0))
        los = float(p["los_height_m"])
        f1 = float(p.get("fresnel_radius_m", 0.0))
        ys.extend([tb, los + f1, los - f1])
    y_min = min(ys) - 5.0
    y_max = max(ys) + 5.0
    if y_max <= y_min:
        y_max = y_min + 10.0

    def map_x(d_m: float) -> float:
        return gx + (d_m / max_d) * gw

    def map_y(elev_m: float) -> float:
        return gy + gh - ((elev_m - y_min) / (y_max - y_min)) * gh

    # Grade horizontal + rótulos Y
    pdf.set_font("DejaVu", "", 6.5)
    pdf.set_text_color(71, 85, 105)
    for k in range(5):
        frac = k / 4.0
        val = y_min + frac * (y_max - y_min)
        yy = map_y(val)
        pdf.set_draw_color(226, 232, 240)
        pdf.set_line_width(0.2)
        pdf.line(gx, yy, gx + gw, yy)
        pdf.set_xy(x0 + 1, yy - 2.0)
        pdf.cell(pad_l - 2, 4, f"{val:.0f} m", align="R")

    # Rótulos X (km)
    for k in range(5):
        frac = k / 4.0
        km = (max_d * frac) / 1000.0
        xx = gx + frac * gw
        pdf.set_xy(xx - 8, gy + gh + 1.5)
        pdf.cell(16, 4, f"{km:.1f} km", align="C")

    # Amostra para no máximo 240 segmentos vetoriais nítidos
    step = max(1, len(profile) // 240)
    pts = profile[::step]
    if pts[-1] is not profile[-1]:
        pts.append(profile[-1])

    # Terreno + curvatura k=4/3 (marrom/cinza)
    pdf.set_draw_color(120, 113, 108)
    pdf.set_line_width(0.5)
    for i in range(len(pts) - 1):
        p0, p1 = pts[i], pts[i + 1]
        pdf.line(
            map_x(p0["distance_m"]), map_y(p0["terrain_m"] + p0.get("bulge_m", 0.0)),
            map_x(p1["distance_m"]), map_y(p1["terrain_m"] + p1.get("bulge_m", 0.0)),
        )

    # Envelope 1ª Zona de Fresnel (azul ciano)
    pdf.set_draw_color(2, 132, 199)
    pdf.set_line_width(0.35)
    for i in range(len(pts) - 1):
        p0, p1 = pts[i], pts[i + 1]
        pdf.line(
            map_x(p0["distance_m"]), map_y(p0["los_height_m"] - p0.get("fresnel_radius_m", 0.0)),
            map_x(p1["distance_m"]), map_y(p1["los_height_m"] - p1.get("fresnel_radius_m", 0.0)),
        )
        pdf.line(
            map_x(p0["distance_m"]), map_y(p0["los_height_m"] + p0.get("fresnel_radius_m", 0.0)),
            map_x(p1["distance_m"]), map_y(p1["los_height_m"] + p1.get("fresnel_radius_m", 0.0)),
        )

    # Linha de visada LoS (verde ou vermelho se obstruído)
    los_clear = all(float(p.get("clearance_m", 0.0)) >= 0.0 for p in profile)
    if los_clear:
        pdf.set_draw_color(22, 163, 74)
    else:
        pdf.set_draw_color(220, 38, 38)
    pdf.set_line_width(0.55)
    pdf.line(
        map_x(pts[0]["distance_m"]), map_y(pts[0]["los_height_m"]),
        map_x(pts[-1]["distance_m"]), map_y(pts[-1]["los_height_m"]),
    )

    # Legenda no topo do gráfico
    pdf.set_xy(gx, y0 + 1.2)
    pdf.set_font("DejaVu", "", 7)
    pdf.set_text_color(51, 65, 85)
    pdf.cell(gw, 4, "Terreno + k=4/3 (cinza)  •  Linha de Visada LoS (verde/vermelho)  •  1ª Zona de Fresnel (azul)", align="C")
    pdf.set_text_color(15, 23, 42)
    pdf.set_y(y0 + h + 4)


def build_link_pdf(
    name: str,
    meta: dict[str, Any],
    params: dict[str, Any],
    result: dict[str, Any],
    profile: list[dict[str, Any]] | None = None,
    tx_antenna_name: str | None = None,
    rx_antenna_name: str | None = None,
    map_img: Image.Image | None = None,
) -> bytes:
    """Gera PDF completo de enlace ponto-a-ponto com perfil vetorial + 1ª Fresnel em PT-BR (P2)."""
    pdf = _new_pdf("Relatório de Enlace Ponto-a-Ponto", name)

    if map_img is not None:
        _embed_pil_image(pdf, map_img, max_w_mm=182.0, max_h_mm=64.0)

    pdf.set_font("DejaVu", "B", 10)
    pdf.cell(0, 6, "Perfil de Elevação e 1ª Zona de Fresnel", new_x="LMARGIN", new_y="NEXT")
    _draw_vector_profile_chart(pdf, profile or result.get("profile") or [])

    tx_ant_lbl = tx_antenna_name or params.get("tx_antenna_type") or "Padrão"
    rx_ant_lbl = rx_antenna_name or params.get("rx_antenna_type") or "Padrão"
    tx_atten = float(result.get("tx_antenna_atten_db", 0.0))
    rx_atten = float(result.get("rx_antenna_atten_db", 0.0))

    rows_sta = [
        ("Estação TX", f"{meta.get('tx_name') or 'TX'} ({meta['tx_lat']:.5f}°, {meta['tx_lon']:.5f}°) • Altura {params.get('tx_antenna_height_m', 9)} m • Solo {result.get('ground_tx_m', 0):.1f} m"),
        ("Estação RX", f"{meta.get('rx_name') or 'RX'} ({meta['rx_lat']:.5f}°, {meta['rx_lon']:.5f}°) • Altura {params.get('rx_antenna_height_m', 9)} m • Solo {result.get('ground_rx_m', 0):.1f} m"),
        ("Antena TX / RX", f"TX: {tx_ant_lbl} (aten. -{tx_atten:.2f} dB)  •  RX: {rx_ant_lbl} (aten. -{rx_atten:.2f} dB)"),
        ("Distância / Azimute", f"{result['distance_km']:.3f} km  •  Azimute TX→RX: {result['azimuth_tx_tn']:.1f}° TN  •  Tilt TX: {result['tilt_tx_deg']:.2f}°"),
    ]
    _draw_kv_table(pdf, "Estações e Geometria do Enlace", rows_sta)

    rows_rf = [
        ("Frequência / Potência", f"{result['freq_mhz']} MHz  •  TX {result['tx_power_dbm']:.2f} dBm  •  EIRP {result['eirp_w']:.3f} W ({result['eirp_dbm']:.1f} dBm)"),
        ("Sinal Recebido (RX)", f"{result['received_dbm']:.2f} dBm  ({result['received_uv']:.2f} μV em 50 Ω)  •  Campo: {result.get('field_strength_dbuvm', 0):.1f} dBμV/m"),
        ("Margem de Desvanecimento", f"{result['fade_margin_db']:+.2f} dB  (Sensibilidade: {result['rx_sensitivity_dbm']:.2f} dBm • Ganho do Sistema: {result['system_gain_db']:.2f} dB)"),
        ("Perdas de Propagação", f"Espaço Livre: {result['fspl_db']:.2f} dB • Obstrução: {result['terrain_loss_db']:.2f} dB • Estatística: {result['statistical_loss_db']:.2f} dB • Total: {result['total_path_loss_db']:.2f} dB"),
        ("Visada e 1ª Fresnel", f"LoS: {'Livre' if result.get('los_clear') else 'Obstruída'}  •  Folga mín.: {result.get('min_clearance_m', 0):.1f} m ({result.get('min_clearance_pct', 0):.0f}%)"),
    ]
    if params.get("clutter_enabled") or result.get("clutter_enabled"):
        cl_loss = float(result.get("clutter_loss_db", 0.0))
        tx_lbl = result.get("clutter_tx_label") or f"classe {result.get('clutter_tx_class', 0)}"
        rx_lbl = result.get("clutter_rx_label") or f"classe {result.get('clutter_rx_class', 0)}"
        rows_rf.append((
            "Clutter (ESA WorldCover 2021, 10 m)",
            f"+{cl_loss:.2f} dB  (TX: {tx_lbl}  •  RX: {rx_lbl})",
        ))
    _draw_kv_table(pdf, "Balanço de Enlace RF", rows_rf)

    verdict = result.get("field_verdict")
    if not isinstance(verdict, dict):
        from .link_verdict import verdict_from_link_result
        verdict = verdict_from_link_result(result)
    status = verdict.get("status")
    color = {"bom": (22, 128, 61), "marginal": (180, 120, 10), "ruim": (185, 28, 28)}.get(status, (15, 23, 42))
    pdf.set_font("DejaVu", "B", 10)
    pdf.set_text_color(15, 23, 42)
    pdf.cell(0, 6.5, "Veredito de Viabilidade em Campo", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("DejaVu", "B", 9.5)
    pdf.set_text_color(*color)
    pdf.cell(0, 6, str(verdict.get("label", "")), new_x="LMARGIN", new_y="NEXT")
    pdf.set_text_color(15, 23, 42)
    pdf.set_font("DejaVu", "", 8.5)
    pdf.multi_cell(0, 5, str(verdict.get("summary", "")), new_x="LMARGIN", new_y="NEXT")
    factor_parts: list[str] = []
    for f in verdict.get("factors") or []:
        val = f.get("value")
        if isinstance(val, bool):
            val_txt = "Livre" if val else "Obstruída"
        elif val is None:
            val_txt = "não avaliada" if f.get("key") == "fresnel_clearance_pct" else "—"
        else:
            val_txt = f"{val}"
        unit = f.get("unit") or ""
        factor_parts.append(f"{f.get('label', '')}: {val_txt}{(' ' + unit) if unit else ''}")
    pdf.set_font("DejaVu", "", 8)
    pdf.multi_cell(0, 4.6, "Fatores avaliados — " + "  •  ".join(factor_parts), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(2)
    return bytes(pdf.output())
