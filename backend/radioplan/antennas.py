"""Parser, validação, normalização e métricas de arquivos .ant (Radio Mobile) — Marco 5 (A1–A3)."""
from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Any

from .rf import make_antenna

MAX_ANT_BYTES = 512 * 1024  # 512 KB (A3)


def _compute_hpbw_circular(atten: list[float]) -> float:
    """Largura de feixe a -3 dB (HPBW) no plano horizontal circular 0..359° (A2)."""
    n = len(atten)
    if n == 0:
        return 360.0
    if max(atten) < 3.0:
        return 360.0
    peak = min(range(n), key=lambda i: atten[i])

    # Caminha sentido + até cruzar 3.0 dB
    cw = 180.0
    for step in range(1, n):
        a0 = atten[(peak + step - 1) % n]
        a1 = atten[(peak + step) % n]
        if a1 >= 3.0:
            frac = (3.0 - a0) / (a1 - a0) if a1 > a0 else 0.0
            cw = (step - 1) + max(0.0, min(1.0, frac))
            break

    # Caminha sentido - até cruzar 3.0 dB
    ccw = 180.0
    for step in range(1, n):
        a0 = atten[(peak - step + 1) % n]
        a1 = atten[(peak - step) % n]
        if a1 >= 3.0:
            frac = (3.0 - a0) / (a1 - a0) if a1 > a0 else 0.0
            ccw = (step - 1) + max(0.0, min(1.0, frac))
            break

    return round(min(360.0, cw + ccw), 2)


def _compute_hpbw_vertical(atten: list[float]) -> float:
    """Largura de feixe a -3 dB (HPBW) no plano vertical 0..180 (-90°..+90°) (A2)."""
    n = len(atten)
    if n == 0:
        return 180.0
    if max(atten) < 3.0:
        return 180.0
    peak = min(range(n), key=lambda i: atten[i])

    up = float((n - 1) - peak)
    for idx in range(peak + 1, n):
        a0 = atten[idx - 1]
        a1 = atten[idx]
        if a1 >= 3.0:
            frac = (3.0 - a0) / (a1 - a0) if a1 > a0 else 0.0
            up = (idx - 1 - peak) + max(0.0, min(1.0, frac))
            break

    down = float(peak)
    for idx in range(peak - 1, -1, -1):
        a0 = atten[idx + 1]
        a1 = atten[idx]
        if a1 >= 3.0:
            frac = (3.0 - a0) / (a1 - a0) if a1 > a0 else 0.0
            down = (peak - (idx + 1)) + max(0.0, min(1.0, frac))
            break

    return round(min(180.0, up + down), 2)


def parse_ant_bytes(raw: bytes, filename: str = "antena.ant") -> dict[str, Any]:
    """Valida e interpreta arquivo .ant no formato Radio Mobile (A1, A2, A3).

    Aceita estritamente:
      - 360 valores (rm_360): apenas plano H (0..359°)
      - 541 valores (rm_541): 360 H + 181 V (-90°..+90°)
      - 720 valores (rm_720): 360 H + 360 V (mapeado por v_181[elev+90] = v_360[elev % 360])
    """
    if len(raw) == 0:
        raise ValueError("arquivo .ant vazio")
    if len(raw) > MAX_ANT_BYTES:
        raise ValueError("arquivo .ant excede o limite máximo de 512 KB")
    if b"\x00" in raw:
        raise ValueError("arquivo binário inválido (contém bytes nulos)")

    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("latin-1")

    values: list[float] = []
    for line_no, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line.strip()
        if not line or line.startswith(";") or line.startswith("#"):
            continue
        # Remove comentário inline se houver
        for sep in (";", "#"):
            if sep in line:
                line = line.split(sep, 1)[0].strip()
        if not line:
            continue
        tokens = line.split()
        for tok in tokens:
            cleaned = tok.replace(",", ".")
            try:
                v = float(cleaned)
            except ValueError as exc:
                raise ValueError(f"valor numérico inválido na linha {line_no}: '{tok}'") from exc
            if not math.isfinite(v):
                raise ValueError(f"valor não finito (NaN/Inf) na linha {line_no}")
            if abs(v) > 1000.0:
                raise ValueError(f"valor fora do intervalo permitido (|val| > 1000 dB) na linha {line_no}: {v}")
            values.append(v)

    count = len(values)
    if count == 360:
        source_format = "rm_360"
    elif count == 541:
        source_format = "rm_541"
    elif count == 720:
        source_format = "rm_720"
    else:
        raise ValueError(
            f"contagem de valores não suportada ({count}); "
            "o formato Radio Mobile .ant aceita estritamente 360, 541 ou 720 valores"
        )

    warnings: list[str] = []
    has_pos = any(v > 0.0 for v in values)
    has_neg = any(v < 0.0 for v in values)
    if has_pos and has_neg:
        raise ValueError(
            "mistura de valores positivos e negativos no arquivo .ant; "
            "use apenas atenuação positiva (>= 0 dB) ou ganho relativo negativo (<= 0 dB)"
        )
    if has_neg:
        values = [-v for v in values]
        warnings.append("Valores negativos (ganho relativo dB) convertidos automaticamente para atenuação positiva.")

    h_raw = values[:360]
    v_raw: list[float] | None = None
    if source_format == "rm_541":
        v_raw = values[360:541]
    elif source_format == "rm_720":
        v_360 = values[360:720]
        # Mapeamento determinístico A1: elev em [-90, +90] -> v_181[elev + 90] = v_360[elev % 360]
        v_raw = [v_360[elev % 360] for elev in range(-90, 91)]

    # Normalização: mínimo em 0.0 dB por plano (A2)
    h_min = min(h_raw)
    if h_min > 1e-9:
        warnings.append(f"Plano horizontal normalizado subtraindo mínimo de {h_min:.2f} dB.")
    h_atten = [round(max(0.0, v - h_min), 4) for v in h_raw]

    v_atten: list[float] | None = None
    if v_raw is not None:
        v_min = min(v_raw)
        if v_min > 1e-9:
            warnings.append(f"Plano vertical normalizado subtraindo mínimo de {v_min:.2f} dB.")
        v_atten = [round(max(0.0, v - v_min), 4) for v in v_raw]

    peak_az = min(range(360), key=lambda i: h_atten[i])
    front_to_back_db = round(h_atten[(peak_az + 180) % 360], 4)
    hpbw_h_deg = _compute_hpbw_circular(h_atten)
    hpbw_v_deg = _compute_hpbw_vertical(v_atten) if v_atten is not None else None
    max_atten_db = round(max(max(h_atten), max(v_atten) if v_atten else 0.0), 4)

    safe_filename = re.split(r"[/\\]", (filename or "antena.ant").strip())[-1] or "antena.ant"

    return {
        "source_format": source_format,
        "h_atten_db": h_atten,
        "v_atten_db": v_atten,
        "hpbw_h_deg": hpbw_h_deg,
        "hpbw_v_deg": hpbw_v_deg,
        "front_to_back_db": front_to_back_db,
        "max_atten_db": max_atten_db,
        "warnings": warnings,
        "original_filename": safe_filename,
    }


def serialize_ant_text(
    h_atten_db: list[float],
    v_atten_db: list[float] | None = None,
    name: str = "",
) -> str:
    """Serializa em texto .ant compatível com Radio Mobile (round-trip 100% em parse_ant_bytes — A3)."""
    lines: list[str] = []
    if name:
        lines.append(f"; RadioPlan Local - {name}")
    for v in h_atten_db:
        lines.append(f"{float(v):.4f}")
    if v_atten_db is not None:
        for v in v_atten_db:
            lines.append(f"{float(v):.4f}")
    return "\n".join(lines) + "\n"


def builtin_antennas_payload() -> list[dict[str, Any]]:
    """Devolve os 4 padrões embutidos com arrays H (360) e V (181) para o visualizador 2D/3D (A6)."""
    specs = [
        ("omni", "Omni (Embutida)", "Antena omnidirecional padrão (360° horizontal).", 6.0),
        ("ellipse", "Ellipse / Setorial (Embutida)", "Padrão direcional suave (HPBW 120°).", 12.0),
        ("cardio", "Cardioide (Embutida)", "Padrão cardioide com nulo traseiro acentuado.", 9.0),
        ("yagi", "Yagi (Embutida)", "Antena diretiva Yagi (HPBW 50°, F/B 20 dB).", 14.0),
    ]
    out: list[dict[str, Any]] = []
    for key, label, desc, gain in specs:
        pat = make_antenna(key)
        h_atten = [round(max(0.0, -pat.horizontal_rel_db(float(az))), 4) for az in range(360)]
        v_atten = [round(max(0.0, -pat.vertical_rel_db(float(elev))), 4) for elev in range(-90, 91)]
        peak_az = min(range(360), key=lambda i: h_atten[i])
        out.append({
            "key": key,
            "name": label,
            "description": desc,
            "source_format": "builtin",
            "nominal_gain_dbi": gain,
            "h_atten_db": h_atten,
            "v_atten_db": v_atten,
            "hpbw_h_deg": _compute_hpbw_circular(h_atten),
            "hpbw_v_deg": _compute_hpbw_vertical(v_atten),
            "front_to_back_db": round(h_atten[(peak_az + 180) % 360], 4),
            "max_atten_db": round(max(max(h_atten), max(v_atten)), 4),
            "warnings": [],
        })
    return out
