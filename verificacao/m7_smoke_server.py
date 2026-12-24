"""Servidor temporário isolado para smoke M7 (Gate P7 CMD5)."""
import os
from pathlib import Path
import uvicorn
from radioplan.api import create_app


def main() -> None:
    tmp_root = Path(os.environ["M7_SMOKE_TMP"])
    app = create_app(
        db_path=tmp_root / "smoke.db",
        cache_dir=tmp_root / "dem_cache",
        clutter_cache_dir=tmp_root / "clutter_cache",
        population_cache_dir=tmp_root / "pop_cache",
        coverages_dir=tmp_root / "coverages",
        offline=False,
    )
    uvicorn.run(app, host="127.0.0.1", port=8765, log_level="warning")


if __name__ == "__main__":
    main()
