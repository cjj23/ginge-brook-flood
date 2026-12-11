"""Draw the catchment map for the website from the LiDAR routing grid built by catchment.py.

Writes (both committed, so the website build never needs the LiDAR data):
  assets/catchment_map.svg   inline SVG: catchment outline, LiDAR-derived valleys, villages, gauges
  assets/catchment-relief.png  shaded relief (black/white with transparency, works on light and dark pages)
"""
import json
from collections import deque
from pathlib import Path

import matplotlib
import numpy as np
from matplotlib import image as mpimg

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

import catchment as C  # noqa: E402

ROOT = Path(__file__).parent
ASSETS = ROOT / "assets"
ASSETS.mkdir(exist_ok=True)
BB = (438600, 450400, 182000, 193000)            # E0, E1, N0, N1 of the map
SVG_W = 720
S = SVG_W / (BB[1] - BB[0])
SVG_H = round((BB[3] - BB[2]) * S)
CLASSES = [(0.4, 3, "s1"), (3, 12, "s2"), (12, 1e9, "s3")]    # km2 drained -> line weight
LABEL_OFF = {  # village label offsets (dx, dy, anchor) in px, set by eye to avoid collisions
    "Steventon": (8, -6, "start"), "Milton": (8, 4, "start"), "East Hendred": (8, 4, "start"),
    "West Hendred": (-6, -8, "end"), "Ardington": (-6, -8, "end"), "East Lockinge": (-6, 14, "end"),
    "West Ginge": (0, -9, "middle"), "East Ginge": (7, 14, "start"), "Wantage": (8, 4, "start"),
    "Harwell": (8, 4, "start"), "Chilton": (8, 4, "start"), "West Ilsley": (8, 4, "start"),
}


def X(e):
    return (e - BB[0]) * S


def Y(n):
    return (BB[3] - n) * S


def grid_window(a):
    r0, c0 = C.rc(BB[0], BB[3])
    r1, c1 = C.rc(BB[1], BB[2])
    return a[r0:r1, c0:c1], r0, c0


def main():
    z = C.load_dem()
    z = np.where(np.isnan(z), np.nanmin(z), z)
    cache = C.ROOT / "data" / "routing20.npz"
    if cache.exists():
        acc, recv = np.load(cache)["acc"], np.load(cache)["recv"]
    else:
        f = C.priority_flood(z)
        recv = C.d8_receivers(f)
        acc = C.accumulate(f, recv)
        np.savez_compressed(cache, acc=acc, recv=recv)
    recv = recv.ravel()
    info = json.loads((ROOT / "results" / "catchment.json").read_text())
    orow, ocol = C.rc(*info["outlet_bng"])
    outlet = orow * z.shape[1] + ocol

    # catchment mask by walking upstream from the outlet
    order = np.argsort(recv, kind="stable")
    starts = np.searchsorted(recv[order], np.arange(z.size))
    ends = np.searchsorted(recv[order], np.arange(z.size), side="right")
    mask = np.zeros(z.size, bool)
    mask[outlet] = True
    q = deque([outlet])
    while q:
        j = q.popleft()
        for i in order[starts[j]:ends[j]]:
            if not mask[i]:
                mask[i] = True
                q.append(i)
    print("catchment cells", mask.sum(), "area km2", mask.sum() * C.CELL ** 2 / 1e6)

    # valley network: cells draining > 0.4 km2, traced downstream from each head
    km2 = acc.ravel() * C.CELL ** 2 / 1e6
    stream = mask & (km2 > CLASSES[0][0])
    has_up = np.zeros(z.size, bool)
    idx = np.nonzero(stream)[0]
    tgt = recv[idx]
    ok = tgt >= 0
    has_up[tgt[ok][stream[tgt[ok]]]] = True
    heads = idx[~has_up[idx]]
    seen = np.zeros(z.size, bool)
    paths = {c[2]: [] for c in CLASSES}

    def cls(i):
        for lo, hi, name in CLASSES:
            if lo < km2[i] <= hi:
                return name
        return CLASSES[-1][2]

    def pt(i):
        r, c = divmod(i, z.shape[1])
        return X(C.E0 + (c + 0.5) * C.CELL), Y(C.N1 - (r + 0.5) * C.CELL)

    for h in heads[np.argsort(-km2[heads])]:
        i, cur, line = h, cls(h), [pt(h)]
        while True:
            seen[i] = True
            j = recv[i]
            if j < 0 or not mask[j] or i == outlet:
                break
            line.append(pt(j))
            if cls(j) != cur:
                paths[cur].append(line)
                cur, line = cls(j), [pt(j)]
            if seen[j]:
                break
            i = j
        if len(line) > 1:
            paths[cur].append(line)

    def d(line, step=3):
        pts = line[::step] + ([line[-1]] if (len(line) - 1) % step else [])
        return "M" + " L".join(f"{x:.1f},{y:.1f}" for x, y in pts)

    # outline from the GeoJSON (WGS84) -> BNG
    from rasterio.warp import transform
    gj = json.loads((ROOT / "results" / "catchment.geojson").read_text())
    ring = gj["features"][0]["geometry"]["coordinates"][0]
    es, ns = transform("EPSG:4326", "EPSG:27700", [p[0] for p in ring], [p[1] for p in ring])
    outline = "M" + " L".join(f"{X(e):.1f},{Y(n):.1f}" for e, n in zip(es, ns)) + " Z"

    # relief + contours over the map window
    zw, r0, c0 = grid_window(z)
    gy, gx = np.gradient(zw * 3.0, C.CELL)           # 3x vertical exaggeration: the vale is gentle
    slope = np.arctan(np.hypot(gx, gy))
    aspect = np.arctan2(-gx, gy)
    az, alt = np.radians(315), np.radians(40)
    shade = np.sin(alt) * np.cos(slope) + np.cos(alt) * np.sin(slope) * np.cos(az - aspect)
    shade = np.clip(shade, 0, 1)
    flat = np.sin(alt)
    rgba = np.zeros(zw.shape + (4,))
    dark = shade < flat
    rgba[dark, 3] = np.clip((flat - shade[dark]) / flat, 0, 1) * 0.55
    rgba[~dark, :3] = 1
    rgba[~dark, 3] = np.clip((shade[~dark] - flat) / (1 - flat), 0, 1) * 0.5
    mpimg.imsave(ASSETS / "catchment-relief.png", rgba)

    ys = BB[3] - (np.arange(zw.shape[0]) + 0.5) * C.CELL
    xs = BB[0] + (np.arange(zw.shape[1]) + 0.5) * C.CELL
    cs = plt.contour(xs, ys, zw, levels=[100, 150, 200])
    contours = []
    for lev, segs in zip(cs.levels, cs.allsegs):
        for seg in segs:
            if len(seg) > 20:
                contours.append((lev, "M" + " L".join(f"{X(e):.1f},{Y(n):.1f}" for e, n in seg[::2])))
    plt.close("all")

    places = json.loads((ROOT / "assets" / "places.json").read_text())
    pmap = {k: v for k, v in places.items() if k in LABEL_OFF}
    gauges = [("Steventon river gauge", C.GAUGE, "circle", (10, -10, "start")),
              ("Betterton borehole", C.GW["Betterton BH"], "diamond", (-11, 5, "end")),
              ("West Ilsley rain gauge", C.RAIN_GAUGES["West Ilsley"], "square", (-10, 4, "end"))]

    s = [f'<svg class="map" viewBox="0 0 {SVG_W} {SVG_H}" role="img" aria-labelledby="map-title map-desc">',
         '<title id="map-title">Map of the Ginge Brook catchment above Steventon</title>',
         f'<desc id="map-desc">The catchment covers {info["area_km2"]} square kilometres. It runs about 8 km from the '
         'chalk downs south of Ginge and the Hendreds, where the ground reaches 239 m, north across the vale to the '
         'Steventon gauge at 63 m. The Betterton groundwater borehole is inside the catchment; the West Ilsley rain '
         'gauge is just outside its southern edge.</desc>',
         '<defs><clipPath id="map-clip"><rect width="100%" height="100%"/></clipPath></defs>',
         '<g clip-path="url(#map-clip)">',
         f'<rect class="map-bg" width="{SVG_W}" height="{SVG_H}"/>',
         f'<image href="catchment-relief.png" x="0" y="0" width="{SVG_W}" height="{SVG_H}" preserveAspectRatio="none"/>']
    for lev, pd_ in contours:
        s.append(f'<path class="contour c{lev:.0f}" d="{pd_}"/>')
    s.append(f'<path class="map-out" fill-rule="evenodd" d="M0,0 H{SVG_W} V{SVG_H} H0 Z {outline}"/>')
    s.append(f'<path class="catch" d="{outline}"/>')
    for _, _, name in CLASSES:
        s.append(f'<path class="stream {name}" d="{" ".join(d(p) for p in paths[name])}"/>')
    for name, (e, n) in pmap.items():
        dx, dy, anc = LABEL_OFF[name]
        s.append(f'<circle class="village" cx="{X(e):.1f}" cy="{Y(n):.1f}" r="3"/>')
        s.append(f'<text class="vlabel" x="{X(e) + dx:.1f}" y="{Y(n) + dy:.1f}" text-anchor="{anc}">{name}</text>')
    for name, (e, n), shape, (dx, dy, anc) in gauges:
        x, y = X(e), Y(n)
        if shape == "circle":
            s.append(f'<circle class="mk" cx="{x:.1f}" cy="{y:.1f}" r="7"/>')
        elif shape == "diamond":
            s.append(f'<path class="mk" d="M{x:.1f},{y - 8:.1f} L{x + 8:.1f},{y:.1f} L{x:.1f},{y + 8:.1f} L{x - 8:.1f},{y:.1f} Z"/>')
        else:
            s.append(f'<rect class="mk" x="{x - 6:.1f}" y="{y - 6:.1f}" width="12" height="12" rx="2"/>')
        s.append(f'<text class="mlabel" x="{x + dx:.1f}" y="{y + dy:.1f}" text-anchor="{anc}">{name}</text>')
    # brook name along the main stem, scale bar, north arrow
    s.append(f'<text class="brook-label" x="{X(445500):.1f}" y="{Y(190150):.1f}">Ginge Brook</text>')
    s.append(f'<text class="area-label" x="{X(440300):.1f}" y="{Y(183250):.1f}">The Downs (chalk)</text>')
    s.append(f'<text class="area-label" x="{X(440600):.1f}" y="{Y(190900):.1f}">The Vale</text>')
    sb_x, sb_y = 16, SVG_H - 20
    s.append(f'<g class="scale"><rect x="{sb_x - 6}" y="{sb_y - 22}" width="{2000 * S + 30:.0f}" height="34" rx="6" class="map-chip"/>'
             f'<path d="M{sb_x},{sb_y} H{sb_x + 2000 * S:.1f} M{sb_x},{sb_y - 5} V{sb_y + 3} M{sb_x + 1000 * S:.1f},{sb_y - 3} V{sb_y + 3} '
             f'M{sb_x + 2000 * S:.1f},{sb_y - 5} V{sb_y + 3}"/>'
             f'<text x="{sb_x + 2000 * S + 6:.1f}" y="{sb_y + 4}">2 km</text></g>')
    s.append(f'<g class="north"><path d="M{SVG_W - 26},{44} L{SVG_W - 18},{20} L{SVG_W - 10},{44} L{SVG_W - 18},{38} Z"/>'
             f'<text x="{SVG_W - 18}" y="{60}" text-anchor="middle">N</text></g>')
    s.append("</g></svg>")
    (ASSETS / "catchment_map.svg").write_text("\n".join(s))
    print("map written", {k: len(v) for k, v in paths.items()}, "contours", len(contours))


if __name__ == "__main__":
    main()
