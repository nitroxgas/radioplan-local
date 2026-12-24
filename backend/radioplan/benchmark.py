"""Benchmark radial do RadioPlan Local (spawn-safe para Windows).

Mede 1 enlace ponto-a-ponto com cache quente e a grade radial 360 x 150 em
Florianópolis (single-core e paralelo com ProcessPoolExecutor).
"""
from __future__ import annotations

import math
import os
import statistics
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from .coords import destination_point
from .dem import DEFAULT_CACHE_DIR, DemClient, TileNotCachedError
from .rf import ItmPropagationEngine, LinkParams, Site

CENTER = Site(-27.59756544, -48.46360892, 12.0, name="BitDevsBase")
LINK_TX = Site(-27.627050, -48.512870, 9.0, name="Morro das Almas")
LINK_RX = Site(-27.597565, -48.463609, 9.0, name="BitDevsBase")
N_RADIALS = 360
N_POINTS = 150
MAX_RANGE_M = 25000.0
SINGLE_CORE_LIMIT_S = 60.0
TARGET_LINK_MS = 200.0

_engine: ItmPropagationEngine | None = None
_params: LinkParams | None = None


def _init_worker(cache_dir: str) -> None:
    global _engine, _params
    _engine = ItmPropagationEngine(DemClient(Path(cache_dir), offline=True))
    _params = LinkParams(step_m=30.0)


def _radial_task(azimuth_deg: float) -> int:
    assert _engine is not None and _params is not None
    ok = 0
    step = MAX_RANGE_M / N_POINTS
    for i in range(1, N_POINTS + 1):
        lat, lon = destination_point(CENTER.lat, CENTER.lon, azimuth_deg, i * step)
        try:
            _engine.compute_link(CENTER, Site(lat, lon, 3.0), _params)
            ok += 1
        except TileNotCachedError:
            pass
    return ok


def _grid_single() -> tuple[float, int]:
    t0 = time.perf_counter()
    ok = sum(_radial_task(float(a)) for a in range(N_RADIALS))
    return time.perf_counter() - t0, ok


def main(argv: list[str] | None = None) -> int:
    cache = DEFAULT_CACHE_DIR
    dem = DemClient(cache, offline=False)
    engine = ItmPropagationEngine(dem)
    params = LinkParams(step_m=10.0)
    try:
        engine.compute_link(LINK_TX, LINK_RX, params)  # aquece cache (pode baixar tile)
    except Exception as exc:  # noqa: BLE001
        print(f"ERRO ao preparar enlace: {exc}")
        return 2
    dem_off = DemClient(cache, offline=True)
    eng_off = ItmPropagationEngine(dem_off)
    times = []
    for _ in range(20):
        t0 = time.perf_counter()
        r = eng_off.compute_link(LINK_TX, LINK_RX, params)
        times.append((time.perf_counter() - t0) * 1000.0)
    med = statistics.median(times)
    print("== RadioPlan Local — benchmark Marco 1 ==")
    print(f"1 enlace (Morro das Almas -> BitDevsBase), cache quente, {len(times)} repetições:")
    print(f"  mediana {med:.2f} ms | mín {min(times):.2f} ms | máx {max(times):.2f} ms | meta < {TARGET_LINK_MS:.0f} ms: "
          f"{'OK' if med < TARGET_LINK_MS else 'FALHOU'}")
    print(f"  distância {r.distance_km:.3f} km, passo {r.precision_m:.2f} m, perda total {r.total_path_loss_db:.2f} dB, "
          f"HTTP nesta fase offline: {dem_off.http_requests}")

    _init_worker(str(cache))
    n_links = N_RADIALS * N_POINTS
    print(f"grade radial {N_RADIALS} x {N_POINTS} = {n_links} enlaces, raio {MAX_RANGE_M/1000:.0f} km, passo de perfil 30 m")

    # projeção antes de rodar tudo
    t0 = time.perf_counter()
    for a in range(0, N_RADIALS, 36):
        _radial_task(float(a))
    sample = time.perf_counter() - t0
    projected = sample * N_RADIALS / (N_RADIALS // 36)
    print(f"  amostra de {N_RADIALS // 36} radiais: {sample:.2f} s -> projeção single-core {projected:.1f} s")

    workers = max(1, os.cpu_count() or 1)
    tp0 = time.perf_counter()
    with ProcessPoolExecutor(max_workers=workers, initializer=_init_worker, initargs=(str(cache),)) as ex:
        ok_par = sum(ex.map(_radial_task, [float(a) for a in range(N_RADIALS)], chunksize=10))
    t_par = time.perf_counter() - tp0
    print(f"  paralelo ({workers} processos, inclui inicialização): {t_par:.2f} s, enlaces calculados {ok_par}/{n_links}")

    if projected <= SINGLE_CORE_LIMIT_S * 3:
        t_single, ok_single = _grid_single()
        print(f"  single-core: {t_single:.2f} s, enlaces calculados {ok_single}/{n_links}")
    else:
        t_single = projected
        print(f"  single-core: não executado (projeção {projected:.1f} s > {SINGLE_CORE_LIMIT_S*3:.0f} s); usando projeção")

    per_link_ms = t_single / n_links * 1000.0
    print(f"  custo médio por enlace (single-core): {per_link_ms:.2f} ms")
    print("== Recomendação para o Marco 2 ==")
    if t_par <= 10.0:
        rec = (f"grade {N_RADIALS}x{N_POINTS} leva {t_par:.1f} s em paralelo ({workers} processos): "
               "calcular coberturas sob demanda em processo worker, com cache de resultados.")
    elif t_par <= 60.0:
        rec = (f"grade leva {t_par:.1f} s em paralelo: rodar cobertura como tarefa em segundo plano com progresso, "
               "não dentro da requisição HTTP.")
    else:
        rec = (f"grade leva {t_par:.1f} s em paralelo: reduzir resolução padrão ou pré-calcular perfis radiais; "
               "usar tarefa em segundo plano.")
    if ok_par < n_links:
        rec += f" Atenção: {n_links - ok_par} pontos caíram em tiles fora do cache."
    print("  " + rec)
    return 0 if med < TARGET_LINK_MS else 1


if __name__ == "__main__":
    sys.exit(main())
