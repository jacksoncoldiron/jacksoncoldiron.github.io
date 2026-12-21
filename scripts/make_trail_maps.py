"""
Draw the small topo-style maps on the Backpacking tab.

    pip install numpy scipy matplotlib pillow
    python3 scripts/make_trail_maps.py [slug ...]

Reads  data/trails/<slug>.json   {"legs": [[[lng, lat], ...], ...one per day],
                                  "points": [[name, lng, lat, kind, side?], ...]}
       kind = start | end | camp | pass, side = left | right | up | down (label position)
Writes media/trails/<slug>.webp  and prints distance + climb per day, measured on the elevation model.

Elevation: Terrain Tiles on AWS (terrarium encoding; SRTM, 3DEP, LINZ and others), cached in the system temp folder.
"""
import io
import json
import math
import sys
import tempfile
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.patheffects as pe
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.colors import LinearSegmentedColormap, LightSource, to_rgb
from PIL import Image
from scipy import ndimage as ndi

ROOT = Path(__file__).resolve().parent.parent
CACHE = Path(tempfile.gettempdir()) / "terrarium-tiles"
ASPECT = 4 / 3
LAND = LinearSegmentedColormap.from_list("land", ["#DDE8DC", "#E9EEDF", "#F6EFE2", "#F3E6E0", "#EDE4EE", "#FBFAFD"])
WATER, CONTOUR, ROUTE, INK = "#BFDDE6", "#A08A78", "#B4504C", "#1E2A3A"
FONT = ["Jost", "Futura", "Avenir Next", "DejaVu Sans"]


def merc(lng, lat, n):
    s = math.sin(math.radians(lat))
    return (lng + 180) / 360 * n, (0.5 - math.log((1 + s) / (1 - s)) / (4 * math.pi)) * n


def tile(z, x, y):
    f = CACHE / f"{z}-{x}-{y}.png"
    if not f.exists():
        CACHE.mkdir(exist_ok=True)
        url = f"https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png"
        f.write_bytes(urllib.request.urlopen(url, timeout=30).read())
    a = np.asarray(Image.open(io.BytesIO(f.read_bytes())).convert("RGB")).astype(float)
    return a[..., 0] * 256 + a[..., 1] + a[..., 2] / 256 - 32768


def climb(px, dem, m_per_px):
    """Ascent, descent and high point along pixel coords: sample every 30 m, smooth, ignore wiggles under 6 m."""
    p = np.array(px)
    d = np.r_[0, np.cumsum(np.hypot(*np.diff(p, axis=0).T))] * m_per_px
    s = np.arange(0, d[-1], 30)
    z = ndi.map_coordinates(dem, [np.interp(s, d, p[:, 1]) - .5, np.interp(s, d, p[:, 0]) - .5], order=1)
    z = ndi.uniform_filter1d(z, 7, mode="nearest")
    up = down = 0
    ref = z[0]
    for v in z:
        if abs(v - ref) >= 6:
            up, down, ref = up + max(v - ref, 0), down + max(ref - v, 0), v
    return round(up), round(down), round(z.max())


def draw(slug):
    d = json.loads((ROOT / "data/trails" / f"{slug}.json").read_text())
    pts = np.array([p for leg in d["legs"] for p in leg])
    span = max(np.ptp(pts[:, 0]) * math.cos(math.radians(pts[:, 1].mean())), np.ptp(pts[:, 1]))
    z = 14 if span < .15 else 13 if span < .3 else 12
    n = 256 * 2 ** z
    g = np.array([merc(*p, n) for p in pts])
    (x0, y0), (x1, y1) = g.min(0), g.max(0)
    w, h = (x1 - x0) * 1.24, (y1 - y0) * 1.3
    w, h = max(w, h * ASPECT), max(h, w / ASPECT)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    X0, Y0, X1, Y1 = (int(v) for v in (cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2))
    tx, ty = range(X0 // 256, X1 // 256 + 1), range(Y0 // 256, Y1 // 256 + 1)
    with ThreadPoolExecutor(8) as ex:
        T = list(ex.map(lambda t: tile(z, *t), [(x, y) for y in ty for x in tx]))
    dem = np.vstack([np.hstack(T[i * len(tx):(i + 1) * len(tx)]) for i in range(len(ty))])
    dem = dem[Y0 - ty[0] * 256:Y1 - ty[0] * 256, X0 - tx[0] * 256:X1 - tx[0] * 256]
    dem = ndi.median_filter(dem, 5)                     # drop single-pixel spikes
    H, W = dem.shape
    mpp = 40075016.7 * math.cos(math.radians(pts[:, 1].mean())) / n

    def px(lng, lat):
        return tuple(np.subtract(merc(lng, lat, n), (X0, Y0)))

    # water = sea level, or large dead-flat patches (lakes)
    flat = (ndi.maximum_filter(dem, 3) - ndi.minimum_filter(dem, 3)) < .15
    lab, k = ndi.label(flat)
    size = ndi.sum(flat, lab, range(k + 1))
    water = ndi.binary_dilation((size > 60000 / mpp ** 2)[lab] & flat) | (dem <= 0.5)
    if dem.min() <= 0.5:                                # coast: keep only the main landmass
        lab, k = ndi.label(ndi.binary_opening(dem > 4, iterations=3))
        main = lab == 1 + np.argmax(ndi.sum(lab > 0, lab, range(1, k + 1)))
        water = ~ndi.binary_dilation(main, iterations=4) | (dem <= 0.5)
        dem = np.where(water, 0, dem)
    sm = ndi.gaussian_filter(dem, 1.6)

    fig = plt.figure(figsize=(8, 8 * H / W), dpi=150)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.axis("off")
    land = dem[~water]
    norm = plt.Normalize(np.percentile(land, 1), np.percentile(land, 99.5))
    rgb = LAND(norm(sm))[..., :3]
    shade = LightSource(315, 45).hillshade(sm, vert_exag=1.3, dx=mpp, dy=mpp)[..., None]
    rgb = np.clip(rgb * (.70 + .42 * shade), 0, 1)
    rgb[water] = to_rgb(WATER)
    ax.imshow(rgb, extent=(0, W, H, 0), interpolation="bilinear")
    relief = np.ptp(land)
    step = next((s for s in (20, 25, 50) if relief / s <= 34), 100)
    lines = np.ma.array(sm, mask=water)
    lv = np.arange(math.floor(land.min() / step) * step, land.max(), step)
    xs, ys = np.arange(W) + .5, np.arange(H) + .5
    ax.contour(xs, ys, lines, levels=lv, colors=CONTOUR, linewidths=.35, alpha=.55)
    ax.contour(xs, ys, lines, levels=lv[::5], colors=CONTOUR, linewidths=.85, alpha=.75)

    tot = np.zeros(2)
    for i, leg in enumerate(d["legs"], 1):
        q = np.array([px(*p) for p in leg])
        km = np.hypot(*np.diff(q, axis=0).T).sum() * mpp / 1000
        up, down, hi = climb(q, dem, mpp)
        tot += km, up
        print(f"{slug} day {i}: {km:.1f} km  +{up} m  -{down} m  high {hi} m")
        line = dict(solid_capstyle="round", solid_joinstyle="round")
        ax.plot(*q.T, color="white", lw=5.2, alpha=.9, zorder=3, **line)
        ax.plot(*q.T, color=ROUTE, lw=2.6, zorder=4, **line)
    print(f"{slug} TOTAL {tot[0]:.1f} km  +{tot[1]:.0f} m   contours every {step} m")

    style = {"start": ("o", "#3F726E", 95), "end": ("s", INK, 75), "camp": ("^", INK, 95), "pass": ("o", "white", 42)}
    halo = [pe.withStroke(linewidth=3.4, foreground="white", alpha=.92)]
    offset = {"right": (9, 0, "left", "center"), "left": (-9, 0, "right", "center"),
              "up": (0, 9, "center", "bottom"), "down": (0, -9, "center", "top")}
    for name, lng, lat, kind, *side in d["points"]:
        x, y = px(lng, lat)
        m, c, s = style[kind]
        ax.scatter(x, y, marker=m, s=s, color=c, edgecolor=INK if kind == "pass" else "white", linewidth=1.3, zorder=6)
        dx, dy, ha, va = offset[side[0] if side else ("left" if x > W * .72 else "right")]
        ax.annotate(name, (x, y), (dx, dy), textcoords="offset points", ha=ha, va=va, fontsize=14,
                    fontfamily=FONT, fontweight="medium", color=INK, path_effects=halo, zorder=7)

    km = next(k for k in (10, 5, 2, 1) if k * 1000 / mpp < W * .24)   # scale bar
    L, bx, by = km * 1000 / mpp, W * .04, H * .945
    ax.plot([bx, bx + L], [by, by], color="white", lw=5.5, zorder=8)
    ax.plot([bx, bx + L], [by, by], color=INK, lw=2.2, zorder=9)
    ax.text(bx + L / 2, by - H * .015, f"{km} km", ha="center", va="bottom", fontsize=12, color=INK,
            path_effects=halo, zorder=9, fontfamily=FONT)
    ax.set_xlim(0, W)
    ax.set_ylim(H, 0)
    buf = io.BytesIO()
    fig.savefig(buf, dpi=150)
    plt.close(fig)
    out = ROOT / "media/trails" / f"{slug}.webp"
    out.parent.mkdir(exist_ok=True)
    Image.open(buf).convert("RGB").save(out, "WEBP", quality=84, method=6)


if __name__ == "__main__":
    for s in sys.argv[1:] or sorted(p.stem for p in (ROOT / "data/trails").glob("*.json")):
        draw(s)
