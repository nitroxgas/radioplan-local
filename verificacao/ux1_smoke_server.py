"""Servidor temporário isolado para smoke UX1 (dados + DEM sintético em diretório temporário)."""
import os
from pathlib import Path

import numpy as np
import tifffile
import uvicorn

from radioplan.api import create_app


def main() -> None:
    tmp_root = Path(os.environ["UX1_SMOKE_TMP"])
    dem = tmp_root / "dem_cache"
    dem.mkdir(parents=True, exist_ok=True)
    tifffile.imwrite(str(dem / "Copernicus_DSM_COG_10_S28_00_W049_00_DEM.tif"), np.full((100, 100), 120.0, dtype=np.float32))
    app = create_app(db_path=tmp_root / "ux1.db", cache_dir=dem, coverages_dir=tmp_root / "coverages", offline=True)
    uvicorn.run(app, host="127.0.0.1", port=8765, log_level="warning")


if __name__ == "__main__":
    main()
