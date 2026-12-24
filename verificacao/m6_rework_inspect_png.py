import sys, json
from PIL import Image
import numpy as np
for p in sys.argv[1:]:
    im = Image.open(p).convert("RGBA")
    a = np.asarray(im).astype(int)
    h, w = a.shape[:2]
    fh = 92
    m = a[: h - fh, :, :]
    rgb = m[:, :, :3]
    lum = rgb.mean(axis=2)
    dark = float(((rgb < 12).all(axis=2) & (m[:, :, 3] > 247)).mean())
    transp = float((m[:, :, 3] < 8).mean())
    q = (rgb // 8).reshape(-1, 3)
    distinct = len(np.unique(q, axis=0))
    # marcadores TX: pixels vermelhos #dc2626 (220,38,38) na área do mapa
    red = (np.abs(rgb[:, :, 0] - 220) < 25) & (np.abs(rgb[:, :, 1] - 38) < 30) & (np.abs(rgb[:, :, 2] - 38) < 30)
    # componentes simples: contar colunas com vermelho agrupadas
    cols = np.where(red.any(axis=0))[0]
    clusters = 0
    if len(cols):
        clusters = 1 + int((np.diff(cols) > 40).sum())
    footer = a[h - fh :, :, :3]
    print(json.dumps({"file": p, "size": [w, h], "mapArea": [w, h - fh], "distinctColorsQuant8": int(distinct),
        "darkFrac": round(dark, 4), "transparentFrac": round(transp, 4), "meanLum": round(float(lum.mean()), 1),
        "redMarkerPixels": int(red.sum()), "redMarkerClustersX": clusters,
        "isFallbackGrid1000x712": [w, h] == [1000, 712], "footerMean": [round(float(x), 1) for x in footer.reshape(-1, 3).mean(axis=0)]}))
