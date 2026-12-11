"""Delineate the Ginge Brook catchment upstream of the Steventon gauge (1796TH).

DEM: Environment Agency LiDAR composite DTM (bare earth, open data), fetched at 10 m
via the EA WCS and reduced to a 20 m routing grid. Depressions are filled with priority-flood
(+epsilon so flats still drain), flow follows D8 steepest descent, the gauge is
snapped to the biggest flow-accumulation cell nearby, and every cell that drains
to it is the catchment.

Outputs: results/catchment.geojson, results/catchment_map.png, results/catchment.json
"""
import heapq
import time
import json
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import rasterio
import requests
from scipy import ndimage
from rasterio.crs import CRS
from rasterio.features import shapes
from rasterio.transform import from_origin
from rasterio.warp import transform_geom

ROOT = Path(__file__).parent
RES = ROOT / "results"
RES.mkdir(exist_ok=True)

WCS = ("https://environment.data.gov.uk/spatialdata/lidar-composite-digital-terrain-model-dtm-2m/wcs"
       "?service=WCS&version=2.0.1&request=GetCoverage"
       "&CoverageId=09ea3b37-df3a-4e8b-ac69-fb0842227b04__Lidar_Composite_Elevation_DTM_2m"
       "&format=image/tiff&subset=E({e0},{e1})&subset=N({n0},{n1})&SCALEFACTOR=0.2")
BNG = CRS.from_epsg(27700)
CELL = 20.0          # routing grid: 10 m LiDAR, 2x2 block minimum (keeps narrow channels)
TILE = 4000
E0, E1, N0, N1 = 432000, 460000, 172000, 197000
GAUGE = (446925, 191595)          # Steventon, 1796TH
RAIN_GAUGES = {"West Ilsley": (445642, 182926), "Abingdon": (449352, 195226)}
GW = {"Betterton BH": (443885, 186595), "Knollend Down BH": (445400, 182970)}


def load_dem():
    """EA LiDAR composite DTM (2 m, bare earth) fetched at 10 m via WCS, mosaicked."""
    cache = ROOT / "data" / "dem_lidar10.npy"
    if cache.exists():
        z10 = np.load(cache)
    else:
        tiles = ROOT / "data" / "lidar"
        tiles.mkdir(exist_ok=True)
        z10 = np.full((int((N1 - N0) / 10), int((E1 - E0) / 10)), np.nan, dtype="float32")
        for e in range(E0, E1, TILE):
            for n in range(N0, N1, TILE):
                f = tiles / f"dtm_{e}_{n}.tif"
                if not f.exists():
                    url = WCS.format(e0=e, e1=min(e + TILE, E1), n0=n, n1=min(n + TILE, N1))
                    for wait in (2, 10, 30, 60, 120, 120):
                        time.sleep(wait)
                        r = requests.get(url, timeout=180)
                        if r.status_code != 429:
                            break
                    r.raise_for_status()
                    f.write_bytes(r.content)
                with rasterio.open(f) as src:
                    a = src.read(1).astype("float32")
                    a[(a < -100) | (a > 2000)] = np.nan
                    r0 = int((N1 - src.transform.f) / 10)
                    c0 = int((src.transform.c - E0) / 10)
                    z10[r0:r0 + a.shape[0], c0:c0 + a.shape[1]] = a
        np.save(cache, z10)
    # fill LiDAR gaps with the nearest valid value
    if np.isnan(z10).any():
        idx = ndimage.distance_transform_edt(np.isnan(z10), return_distances=False, return_indices=True)
        z10 = z10[tuple(idx)]
    k = int(CELL / 10)
    nr, nc = z10.shape[0] // k, z10.shape[1] // k
    return z10[:nr * k, :nc * k].reshape(nr, k, nc, k).min(axis=(1, 3))


NBR = [(-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1)]


def priority_flood(z):
    """Barnes et al. (2014) priority-flood with epsilon: no sinks, flats get a gradient."""
    nr, nc = z.shape
    filled = z.astype("float64").copy()
    done = np.zeros(z.shape, bool)
    pq = []
    for r in range(nr):
        for c in (0, nc - 1):
            heapq.heappush(pq, (filled[r, c], r, c)); done[r, c] = True
    for c in range(1, nc - 1):
        for r in (0, nr - 1):
            heapq.heappush(pq, (filled[r, c], r, c)); done[r, c] = True
    eps = 1e-5
    while pq:
        h, r, c = heapq.heappop(pq)
        for dr, dc in NBR:
            rr, cc = r + dr, c + dc
            if 0 <= rr < nr and 0 <= cc < nc and not done[rr, cc]:
                done[rr, cc] = True
                if filled[rr, cc] <= h:
                    filled[rr, cc] = h + eps
                heapq.heappush(pq, (filled[rr, cc], rr, cc))
    return filled


def d8_receivers(f):
    nr, nc = f.shape
    best = np.zeros(f.shape)
    recv = np.full(f.shape, -1, dtype=np.int64)
    idx = np.arange(nr * nc).reshape(nr, nc)
    pad = np.pad(f, 1, constant_values=np.inf)
    pidx = np.pad(idx, 1, constant_values=-1)
    for dr, dc in NBR:
        dist = CELL * (np.sqrt(2) if dr and dc else 1)
        nb = pad[1 + dr:1 + dr + nr, 1 + dc:1 + dc + nc]
        slope = (f - nb) / dist
        better = slope > best
        best[better] = slope[better]
        recv[better] = pidx[1 + dr:1 + dr + nr, 1 + dc:1 + dc + nc][better]
    return recv


def accumulate(f, recv):
    order = np.argsort(-f, axis=None)
    acc = np.ones(f.size)
    rflat = recv.ravel()
    for i in order:
        j = rflat[i]
        if j >= 0:
            acc[j] += acc[i]
    return acc.reshape(f.shape)


def rc(e, n):
    return int((N1 - n) // CELL), int((e - E0) // CELL)


def main():
    z = load_dem()
    z = np.where(np.isnan(z), np.nanmin(z), z)
    f = priority_flood(z)
    recv = d8_receivers(f)
    acc = accumulate(f, recv)

    # snap gauge to the nearest main-stem cell (> 10 km2) within 400 m. The EA's listed
    # coordinates sit ~230 m off the LiDAR channel, beside a 3 km2 side drain.
    gr, gc = rc(*GAUGE)
    k = int(400 / CELL)
    sub = acc[gr - k:gr + k + 1, gc - k:gc + k + 1] * CELL * CELL / 1e6
    big = np.argwhere(sub > 10)
    dr, dc = big[np.hypot(big[:, 0] - k, big[:, 1] - k).argmin()]
    orow, ocol = gr - k + dr, gc - k + dc
    outlet = orow * z.shape[1] + ocol

    # upstream trace: visit cells from low to high; a cell is in if its receiver is
    rflat = recv.ravel()
    mask = np.zeros(z.size, bool)
    mask[outlet] = True
    for i in np.argsort(f, axis=None):
        j = rflat[i]
        if j >= 0 and mask[j]:
            mask[i] = True
    mask = mask.reshape(z.shape)

    area_km2 = mask.sum() * CELL * CELL / 1e6
    elev = z[mask]
    rows, cols = np.nonzero(mask)
    info = {
        "area_km2": round(area_km2, 1),
        "outlet_bng": [E0 + (ocol + 0.5) * CELL, N1 - (orow + 0.5) * CELL],
        "elev_min_m": round(float(elev.min()), 1),
        "elev_max_m": round(float(elev.max()), 1),
        "elev_median_m": round(float(np.median(elev)), 1),
        "frac_above_120m": round(float((elev > 120).mean()), 2),
        "north_extent": float(N1 - rows.min() * CELL),
        "south_extent": float(N1 - (rows.max() + 1) * CELL),
        "west_extent": float(E0 + cols.min() * CELL),
        "east_extent": float(E0 + (cols.max() + 1) * CELL),
    }
    for name, (e, n) in {**RAIN_GAUGES, **GW}.items():
        r, c = rc(e, n)
        info[f"{name}_inside"] = bool(mask[r, c])
        info[f"{name}_elev_m"] = round(float(z[r, c]), 1)
    (RES / "catchment.json").write_text(json.dumps(info, indent=2))
    print(json.dumps(info, indent=2))

    # boundary polygon -> GeoJSON (WGS84)
    tr = from_origin(E0, N1, CELL, CELL)
    polys = [g for g, v in shapes(mask.astype("uint8"), mask=mask, transform=tr) if v == 1]
    polys = sorted(polys, key=lambda g: len(g["coordinates"][0]), reverse=True)
    gj = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"name": "Ginge Brook to Steventon", "area_km2": info["area_km2"]},
         "geometry": transform_geom(BNG, "EPSG:4326", polys[0])}]}
    (RES / "catchment.geojson").write_text(json.dumps(gj))

    # map
    fig, ax = plt.subplots(figsize=(9, 8))
    ext = [E0 / 1000, E1 / 1000, N0 / 1000, N1 / 1000]
    ax.imshow(z, extent=ext, cmap="terrain", vmin=40, vmax=260)
    ls = np.gradient(z)
    ax.imshow(-(ls[0] + ls[1]), extent=ext, cmap="gray", alpha=0.25)
    streams = np.ma.masked_where(acc * CELL * CELL / 1e6 < 0.5, np.log(acc))
    ax.imshow(streams, extent=ext, cmap="Blues", vmin=7, vmax=12, alpha=0.9)
    ax.contour(mask, levels=[0.5], extent=ext, colors="red", linewidths=1.8, origin="upper")
    ax.plot(GAUGE[0] / 1000, GAUGE[1] / 1000, "r^", ms=10, label="Steventon gauge")
    for name, (e, n) in RAIN_GAUGES.items():
        ax.plot(e / 1000, n / 1000, "bs", ms=8)
        ax.annotate(name + " rain", (e / 1000, n / 1000), xytext=(4, 4), textcoords="offset points", fontsize=8)
    for name, (e, n) in GW.items():
        ax.plot(e / 1000, n / 1000, "ko", ms=6)
        ax.annotate(name, (e / 1000, n / 1000), xytext=(4, -10), textcoords="offset points", fontsize=8)
    ax.set_xlim(436, 456); ax.set_ylim(178, 196)
    ax.set_xlabel("Easting (km, OSGB)"); ax.set_ylabel("Northing (km, OSGB)")
    ax.set_title(f"Ginge Brook catchment to Steventon ≈ {area_km2:.1f} km² (EA LiDAR DTM)")
    ax.legend(loc="lower left")
    fig.tight_layout()
    fig.savefig(RES / "catchment_map.png", dpi=130)


if __name__ == "__main__":
    main()
