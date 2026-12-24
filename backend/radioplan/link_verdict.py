"""Veredito objetivo de viabilidade em campo do enlace (Polimento UX 1 — U1).

Fonte única de verdade para API, frontend e PDF. Não altera fórmulas RF.
"""
from __future__ import annotations

import math
from typing import Any

LABELS = {
    "bom": "Bom para campo",
    "marginal": "Margem apertada / Marginal para campo",
    "ruim": "Ruim / Inviável para campo",
}
FRESNEL_NOT_EVALUATED = "Folga da 1ª zona de Fresnel não avaliada (sem perfil de terreno)"


def _num(v: Any) -> float | None:
    if v is None or isinstance(v, bool):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _fmt_db(v: float | None, signed: bool = False) -> str:
    if v is None:
        return "—"
    return f"{v:+.2f}" if signed else f"{v:.2f}"


def _factor(key: str, label: str, value: Any, unit: str, status: str, detail: str = "") -> dict[str, Any]:
    return {"key": key, "label": label, "value": value, "unit": unit, "status": status, "detail": detail}


def compute_field_verdict(
    rx_margin_db: float | None,
    worst_fresnel_clearance_ratio: float | None,
    *,
    rx_power_dbm: float | None = None,
    rx_threshold_dbm: float | None = None,
    los_clear: bool | None = None,
) -> dict[str, Any]:
    """Classifica o enlace em bom / marginal / ruim pelos limiares aprovados (U1).

    - ruim: margem < 0 OU (margem < 3 e folga avaliada e folga < 0.0)
    - marginal: não ruim E (margem < 10 OU folga None OU folga < 0.6)
    - bom: margem >= 10 E folga avaliada E folga >= 0.6
    """
    margin = _num(rx_margin_db)
    fres = _num(worst_fresnel_clearance_ratio)
    rx_dbm = _num(rx_power_dbm)
    sens = _num(rx_threshold_dbm)

    # Margem ausente/inválida: tratar de forma conservadora como abaixo de zero (ruim).
    m = margin if margin is not None else -math.inf

    if m < 0.0 or (m < 3.0 and fres is not None and fres < 0.0):
        status = "ruim"
    elif m < 10.0 or fres is None or fres < 0.6:
        status = "marginal"
    else:
        status = "bom"

    if m < 0.0:
        m_status = "ruim"
    elif m < 10.0:
        m_status = "atencao"
    else:
        m_status = "ok"

    if fres is None:
        f_status = "nao_avaliado"
    elif fres < 0.0:
        f_status = "ruim"
    elif fres < 0.6:
        f_status = "atencao"
    else:
        f_status = "ok"

    fres_pct = None if fres is None else round(fres * 100.0, 1)
    factors: list[dict[str, Any]] = [
        _factor("fade_margin_db", "Margem de desvanecimento", None if margin is None else round(margin, 2), "dB", m_status,
                "Limiares: < 0 dB ruim; < 10 dB marginal; >= 10 dB bom (se Fresnel >= 60%)."),
        _factor("rx_power_dbm", "Sinal RX", None if rx_dbm is None else round(rx_dbm, 2), "dBm", m_status),
        _factor("rx_threshold_dbm", "Sensibilidade RX", None if sens is None else round(sens, 2), "dBm", "info"),
        _factor(
            "fresnel_clearance_pct",
            "Folga mínima da 1ª zona de Fresnel",
            fres_pct,
            "%",
            f_status,
            FRESNEL_NOT_EVALUATED if fres is None else "Limiares: < 0% obstruída; < 60% marginal; >= 60% ok.",
        ),
    ]
    if los_clear is not None:
        factors.append(_factor("los_clear", "Linha de visada (LoS)", bool(los_clear), "", "ok" if los_clear else "atencao",
                               "Livre" if los_clear else "Obstruída"))

    fres_txt = "não avaliada (sem perfil de terreno)" if fres_pct is None else f"{fres_pct:.0f}%"
    summary = (
        f"{LABELS[status]}: margem de desvanecimento {_fmt_db(margin, signed=True)} dB; "
        f"sinal RX {_fmt_db(rx_dbm)} dBm vs sensibilidade {_fmt_db(sens)} dBm; "
        f"folga mínima da 1ª zona de Fresnel {fres_txt}."
    )
    if margin is None:
        summary += " Margem de desvanecimento indisponível: classificado como ruim por segurança."

    return {
        "status": status,
        "label": LABELS[status],
        "summary": summary,
        "factors": factors,
    }


def verdict_from_link_result(result: dict[str, Any]) -> dict[str, Any]:
    """Calcula o veredito a partir do resultado serializado do enlace (ratio = min_clearance_pct / 100)."""
    pct = _num(result.get("min_clearance_pct"))
    ratio = None if pct is None else pct / 100.0
    los = result.get("los_clear")
    return compute_field_verdict(
        _num(result.get("fade_margin_db")),
        ratio,
        rx_power_dbm=_num(result.get("received_dbm")),
        rx_threshold_dbm=_num(result.get("rx_sensitivity_dbm")),
        los_clear=los if isinstance(los, bool) else None,
    )


def attach_field_verdict(result: dict[str, Any]) -> dict[str, Any]:
    """Anexa field_verdict (recalculado sempre, inclusive em enlaces legados)."""
    result["field_verdict"] = verdict_from_link_result(result)
    return result
