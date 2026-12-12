"""Build the public website (site/) from a fresh forecast.

  ./venv/bin/python build_site.py               # top up data, forecast, write site/
  ./venv/bin/python build_site.py --no-update   # use cached data
  ./venv/bin/python build_site.py --record      # also append the forecast to history/forecasts.csv

Writes site/index.html (static, no external requests), site/forecast.json,
site/forecast.csv and site/forecast-14-day.png. Run by .github/workflows/forecast.yml.
"""
import argparse
import shutil
import html
import json
import math
from datetime import timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

import forecast as fc
from about import about_html
from common import THRESH_ALERT, THRESH_PROPERTY, load_daily

ROOT = Path(__file__).parent
SITE = ROOT / "site"
UK = ZoneInfo("Europe/London")
SHOW = 5          # days on the page
PAST = 3          # days of observed history on the charts
REPO = "https://github.com/cjj23/ginge-brook-flood"
EA_STATION = "https://check-for-flooding.service.gov.uk/station/7082"
NORMAL_LOW = 0.52

e = html.escape


# ---- wording ---------------------------------------------------------------------------
def pct(p):
    if p < 0.01:
        return "<1%"
    if p > 0.99:
        return ">99%"
    return f"{round(p * 100)}%"


def uk(ts):
    ts = pd.Timestamp(ts)
    ts = ts.tz_localize("UTC") if ts.tzinfo is None else ts
    return ts.tz_convert(UK)


def day_name(d, today, long=False, medium=False):
    d = pd.Timestamp(d).normalize()
    if d == today:
        return "Today"
    if d == today + timedelta(days=1):
        return "Tomorrow"
    if medium:
        return d.strftime("%a %-d %b")
    return d.strftime("%A %-d %B") if long else d.strftime("%a %-d")


def level_status(v):
    if v < NORMAL_LOW:
        return "low", "Low"
    if v < THRESH_ALERT:
        return "normal", "Normal"
    if v < THRESH_PROPERTY:
        return "high", "High: flooding of low-lying land possible"
    return "very-high", "Very high: property flooding possible"


def outlook(row):
    """(status key, icon, label) for one forecast day."""
    if row["prob_above_1.32m"] >= 0.10:
        return "critical", "▲", "Property flooding possible"
    if row["prob_above_1.02m"] >= 0.50:
        return "serious", "!", "Low-lying land flooding likely"
    if row["prob_above_1.02m"] >= 0.10:
        return "warning", "!", "Low-lying land flooding possible"
    return "good", "✓", "No flooding expected"


def chip(key, icon, label):
    return (f'<span class="chip"><span class="chip-icon s-{key}" aria-hidden="true">{e(icon)}</span>'
            f'{e(label)}</span>')


# ---- charts (inline SVG) ------------------------------------------------------------------
W = 720


def _x_scale(today, ml, mr, W, past):
    t0, t1 = today - timedelta(days=past), today + timedelta(days=SHOW)
    span = (t1 - t0).total_seconds()
    return t0, t1, lambda t: ml + (pd.Timestamp(t) - t0).total_seconds() / span * (W - ml - mr)


def _day_axis(today, X, y, past, short=False):
    out = []
    for i in range(-past, SHOW):
        d = today + timedelta(days=i)
        name = "Today" if i == 0 else d.strftime("%a %-d") if short else day_name(d, today)
        out.append(f'<text class="tick" x="{X(d + timedelta(hours=12)):.1f}" y="{y}" text-anchor="middle">'
                   f'{e(name)}</text>')
    return out


def _hits(today, X, top, bottom, past):
    out = []
    for i in range(-past, SHOW):
        n = i + PAST                                   # index into the tooltip list
        d = today + timedelta(days=i)
        x0, x1 = X(d), X(d + timedelta(days=1))
        out.append(f'<rect class="hit" data-i="{n}" x="{x0:.1f}" y="{top}" width="{x1 - x0:.1f}" '
                   f'height="{bottom - top}" tabindex="0" focusable="true"/>')
    return out


def level_svg(f, W=720, past=PAST, cls="wide"):
    H, ml, mr, mt, mb = (300, 46, 14, 14, 28) if cls == "wide" else (280, 40, 8, 14, 30)
    today = f["today"]
    t0, t1, X = _x_scale(today, ml, mr, W, past)
    days = f["days"].iloc[:SHOW]
    hourly = f["hourly"][t0:]
    lo = float(np.nanmin([hourly.min(), days["p10"].min()]))
    hi = float(np.nanmax([hourly.max(), days["p90"].max()]))
    ymin = math.floor((lo - 0.04) * 10) / 10
    ymax = max(THRESH_ALERT + 0.06, hi + 0.04)
    if hi > THRESH_PROPERTY - 0.15:
        ymax = max(ymax, THRESH_PROPERTY + 0.06)
    ymax = math.ceil(ymax * 10) / 10
    Y = lambda v: mt + (ymax - v) / (ymax - ymin) * (H - mt - mb)  # noqa: E731
    step = 0.1 if ymax - ymin <= 0.8 else 0.2
    s = [f'<svg class="chart {cls}" viewBox="0 0 {W} {H}" role="group" aria-labelledby="lvl-title">',
         f'<rect class="fc-zone" x="{X(today):.1f}" y="{mt}" width="{X(t1) - X(today):.1f}" height="{H - mt - mb}"/>',
         f'<text class="zone-label" x="{X(today) + 6:.1f}" y="{mt + 14}">Forecast</text>']
    v = math.ceil(ymin / step) * step
    while v <= ymax + 1e-9:
        s.append(f'<line class="grid" x1="{ml}" x2="{W - mr}" y1="{Y(v):.1f}" y2="{Y(v):.1f}"/>')
        s.append(f'<text class="tick num" x="{ml - 6}" y="{Y(v) + 4:.1f}" text-anchor="end">{v:.1f}</text>')
        v += step
    # threshold reference lines: over the bands, under the data lines
    for val, name in [(THRESH_ALERT, "flood alert level"), (THRESH_PROPERTY, "property flooding possible")]:
        if ymin < val < ymax:
            s.append(f'<line class="ref" x1="{ml}" x2="{W - mr}" y1="{Y(val):.1f}" y2="{Y(val):.1f}"/>')
            s.append(f'<text class="ref-label" x="{W - mr - 4}" y="{Y(val) - 5:.1f}" text-anchor="end">'
                     f'{val:.2f} m {e(name)}</text>')
    xs = [X(d + timedelta(hours=12)) for d in days["date"]]
    for lo_c, hi_c in [("p10", "p90"), ("p25", "p75")]:
        pts = [f"{x:.1f},{Y(v):.1f}" for x, v in zip(xs, days[hi_c])] + \
              [f"{x:.1f},{Y(v):.1f}" for x, v in zip(xs[::-1], days[lo_c][::-1])]
        s.append(f'<polygon class="band" points="{" ".join(pts)}"/>')
    # observed hourly line, broken at gaps
    d_, pen = [], False
    for t, val in hourly.items():
        if np.isnan(val):
            pen = False
            continue
        d_.append(f'{"L" if pen else "M"}{X(t):.1f},{Y(val):.1f}')
        pen = True
    s.append(f'<path class="obs-line" d="{" ".join(d_)}"/>')
    # observed daily peaks, like-for-like with the forecast dots, and a join to today's forecast
    peaks = []
    for i in range(-past, 0):
        d = today + timedelta(days=i)
        v = f["level_daily_obs"].get(d, np.nan)
        if not np.isnan(v):
            peaks.append((d, X(d + timedelta(hours=12)), float(v)))
    if peaks and peaks[-1][0] == today - timedelta(days=1):
        s.append(f'<path class="fc-join" d="M{peaks[-1][1]:.1f},{Y(peaks[-1][2]):.1f} '
                 f'L{xs[0]:.1f},{Y(days["median"].iloc[0]):.1f}"/>')
    for _, x, v in peaks:
        s.append(f'<circle class="obs-dot" cx="{x:.1f}" cy="{Y(v):.1f}" r="4.5"/>')
    s.append(f'<path class="fc-line" d="M{" L".join(f"{x:.1f},{Y(v):.1f}" for x, v in zip(xs, days["median"]))}"/>')
    for x, val in zip(xs, days["median"]):
        s.append(f'<circle class="fc-dot" cx="{x:.1f}" cy="{Y(val):.1f}" r="4.5"/>')
    # one direct label: the highest expected peak
    k = int(np.argmax(days["median"].to_numpy()))
    s.append(f'<text class="value-label" x="{xs[k]:.1f}" y="{Y(days["median"].iloc[k]) - 11:.1f}" '
             f'text-anchor="middle">{days["median"].iloc[k]:.2f} m</text>')
    s.append(f'<line class="axis" x1="{ml}" x2="{W - mr}" y1="{H - mb}" y2="{H - mb}"/>')
    s += _day_axis(today, X, H - mb + 20, past, short=cls != "wide")
    s += _hits(today, X, mt, H - mb, past)
    s.append("</svg>")
    return "\n".join(s)


def _col(x, w, ytop, ybase, r=4):
    h = ybase - ytop
    if h <= 0.5:
        return ""
    r = min(r, h, w / 2)
    x0, x1 = x - w / 2, x + w / 2
    return (f"M{x0:.1f},{ybase:.1f} L{x0:.1f},{ytop + r:.1f} Q{x0:.1f},{ytop:.1f} {x0 + r:.1f},{ytop:.1f} "
            f"L{x1 - r:.1f},{ytop:.1f} Q{x1:.1f},{ytop:.1f} {x1:.1f},{ytop + r:.1f} L{x1:.1f},{ybase:.1f} Z")


def rain_svg(f, W=720, past=PAST, cls="wide"):
    H, ml, mr, mt, mb = (170, 46, 14, 14, 28) if cls == "wide" else (180, 40, 8, 14, 30)
    today = f["today"]
    t0, t1, X = _x_scale(today, ml, mr, W, past)
    days = f["days"].iloc[:SHOW]
    obs_rain = f["rain_daily_obs"][t0:today - timedelta(days=1)].fillna(0)
    top = max(4.0, float(days["rain_p90_mm"].max()), float(obs_rain.max() if len(obs_rain) else 0)) * 1.12
    step = 2 if top <= 10 else 5 if top <= 30 else 10
    ymax = math.ceil(top / step) * step
    Y = lambda v: mt + (ymax - v) / ymax * (H - mt - mb)  # noqa: E731
    s = [f'<svg class="chart {cls}" viewBox="0 0 {W} {H}" role="group" aria-labelledby="rain-title">',
         f'<rect class="fc-zone" x="{X(today):.1f}" y="{mt}" width="{X(t1) - X(today):.1f}" height="{H - mt - mb}"/>']
    v = 0
    while v <= ymax + 1e-9:
        s.append(f'<line class="grid" x1="{ml}" x2="{W - mr}" y1="{Y(v):.1f}" y2="{Y(v):.1f}"/>')
        s.append(f'<text class="tick num" x="{ml - 6}" y="{Y(v) + 4:.1f}" text-anchor="end">{v:g}</text>')
        v += step
    base = Y(0)
    for d, val in obs_rain.items():
        s.append(f'<path class="obs-bar" d="{_col(X(d + timedelta(hours=12)), 22, Y(val), base)}"/>')
    for _, r in days.iterrows():
        x = X(r["date"] + timedelta(hours=12))
        s.append(f'<path class="fc-bar-wet" d="{_col(x, 22, Y(r["rain_p90_mm"]), base)}"/>')
        s.append(f'<path class="fc-bar" d="{_col(x, 22, Y(r["rain_median_mm"]), base)}"/>')
    s.append(f'<line class="axis" x1="{ml}" x2="{W - mr}" y1="{base:.1f}" y2="{base:.1f}"/>')
    s += _day_axis(today, X, H - mb + 20, past, short=cls != "wide")
    s += _hits(today, X, mt, H - mb, past)
    s.append("</svg>")
    return "\n".join(s)


# ---- page --------------------------------------------------------------------------------
def tooltips(f):
    today = f["today"]
    tips = []
    for i in range(-PAST, 0):
        d = today + timedelta(days=i)
        lv = f["level_daily_obs"].get(d, np.nan)
        rn = f["rain_daily_obs"].get(d, np.nan)
        tips.append({"day": day_name(d, today, long=True) + " (observed)", "rows": [
            [f"{lv:.2f} m" if not np.isnan(lv) else "no data", "peak level", "obs"],
            [f"{rn:.1f} mm" if not np.isnan(rn) else "no data", "rain", "obs"]]})
    for _, r in f["days"].iloc[:SHOW].iterrows():
        tips.append({"day": day_name(r["date"], today, long=True), "rows": [
            [f"{r['median']:.2f} m", "expected peak", "fc"],
            [f"{r['p25']:.2f}–{r['p75']:.2f} m", "likely range", ""],
            [f"{r['p90']:.2f} m", "could reach (1 in 10)", ""],
            [pct(r["prob_above_1.02m"]), "chance above 1.02 m", ""],
            [f"{r['rain_median_mm']:.1f} mm", f"rain (wetter case {r['rain_p90_mm']:.1f} mm)", "fc"]]})
    return tips


def accuracy():
    try:
        s = json.loads((ROOT / "results" / "realcheck_scores.json").read_text())["ecmwf_real"]["rmse_m"]
        return [round(x * 100) for x in s[:SHOW]]
    except Exception:  # noqa: BLE001
        return None


CSS = """
:root{color-scheme:light;--plane:#f9f9f9;--surface:#fff;--ink:#191919;--ink2:#666;--grid:#e7e7e7;--axis:#c2c2c2;
--border:rgba(11,11,11,.10);--fc:#257de0;--obs:#f47230;--link:#1757ac;--good:#0aac23;--warning:#fbb315;
--serious:#f18a59;--critical:#dc3c3d;--notice:#fff8e5;--focus:#1757ac;--s3:#00b894;--water:#1b64be;--mapbg:#f3f3f1}
@media (prefers-color-scheme:dark){:root{color-scheme:dark;--plane:#0b0b0b;--surface:#191919;--ink:#efefef;
--ink2:#9c9c9c;--grid:#303030;--axis:#474747;--border:rgba(255,255,255,.10);--fc:#338ced;--obs:#e76624;
--link:#84b9f3;--notice:#2a2412;--focus:#84b9f3;--s3:#00a888;--water:#519ced;--mapbg:#202020}}
*{box-sizing:border-box}
body{margin:0;background:var(--plane);color:var(--ink);font:16px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif}
a{color:var(--link)}
:focus-visible{outline:3px solid var(--focus);outline-offset:2px}
.skip{position:absolute;left:-999px}.skip:focus{left:8px;top:8px;background:var(--surface);padding:8px;z-index:9}
.wrap{max-width:780px;margin:0 auto;padding:20px 16px 48px}
header h1{font-size:1.6rem;line-height:1.2;margin:8px 0 4px}
header p{margin:0;color:var(--ink2)}
.card{background:var(--surface);border:1px solid var(--border);border-radius:12px;padding:16px 18px;margin:16px 0}
.notice{background:var(--notice);border:1px solid var(--border);border-radius:12px;padding:12px 16px;margin:16px 0}
.notice p{margin:0}
.stale{border-left:4px solid var(--critical)}
h2{font-size:1.2rem;margin:0 0 8px}
.now{display:flex;flex-wrap:wrap;align-items:baseline;gap:4px 16px}
.hero{font-size:3.2rem;font-weight:600;line-height:1}
.muted{color:var(--ink2)}
.chip{display:inline-flex;align-items:center;gap:6px;font-weight:600}
.chip-icon{display:inline-grid;place-items:center;width:20px;height:20px;border-radius:50%;font-size:12px;
font-weight:700;color:#fff;flex:none}
.s-good{background:var(--good)}.s-warning{background:var(--warning);color:#0b0b0b}
.s-serious{background:var(--serious);color:#0b0b0b}.s-critical{background:var(--critical)}
.s-low,.s-normal{background:var(--good)}.s-high{background:var(--serious);color:#0b0b0b}.s-very-high{background:var(--critical)}
.headline{font-size:1.05rem;margin:4px 0 12px}
figure{margin:12px 0 4px;position:relative}
figcaption{font-weight:600;margin-bottom:2px}
.legend{display:flex;flex-wrap:wrap;gap:4px 16px;font-size:.85rem;color:var(--ink2);margin:2px 0 4px;padding:0;list-style:none}
.legend li{display:flex;align-items:center;gap:6px}
.k{display:inline-block;flex:none}
.k-line{width:18px;height:0;border-top:2px solid}.k-dash{width:18px;height:0;border-top:1.5px dashed var(--ink2)}
.k-box{width:12px;height:12px;border-radius:3px}.k-dot{width:10px;height:10px;border-radius:50%}
.k-fc{border-color:var(--fc);background:var(--fc)}.k-obs{border-color:var(--obs);background:var(--obs)}
.k-band{background:color-mix(in srgb,var(--fc) 22%,transparent)}.k-wet{background:color-mix(in srgb,var(--fc) 28%,transparent)}
.k-line.k-fc,.k-line.k-obs{background:none}
svg.chart{width:100%;height:auto;display:block;overflow:visible}
.fc-zone{fill:var(--plane)}
.zone-label{fill:var(--ink2);font-size:12px}
.grid{stroke:var(--grid);stroke-width:1}
.axis{stroke:var(--axis);stroke-width:1}
.tick{fill:var(--ink2);font-size:12px}.num{font-variant-numeric:tabular-nums}
.ref{stroke:var(--ink2);stroke-width:1.5;stroke-dasharray:6 4}
.ref-label{fill:var(--ink2);font-size:12px;paint-order:stroke;stroke:var(--surface);stroke-width:4px}
.band{fill:var(--fc);fill-opacity:.11}
.obs-line{fill:none;stroke:var(--obs);stroke-width:2;stroke-linejoin:round;stroke-linecap:round}
.fc-line{fill:none;stroke:var(--fc);stroke-width:2;stroke-linejoin:round;stroke-linecap:round}
.fc-dot{fill:var(--fc);stroke:var(--surface);stroke-width:2}
.obs-dot{fill:var(--obs);stroke:var(--surface);stroke-width:2}
.fc-join{fill:none;stroke:var(--fc);stroke-width:2;stroke-dasharray:3 4;stroke-linecap:round}
.value-label{fill:var(--ink);font-size:12px;font-weight:600;paint-order:stroke;stroke:var(--surface);stroke-width:4px}
.obs-bar{fill:var(--obs)}.fc-bar{fill:var(--fc)}.fc-bar-wet{fill:var(--fc);fill-opacity:.28}
.hit{fill:transparent;cursor:default}.hit.on{fill:var(--ink);fill-opacity:.05}
.hit:focus-visible{outline:none;fill:var(--ink);fill-opacity:.08;stroke:var(--focus);stroke-width:2}
.tip{position:absolute;z-index:5;pointer-events:none;background:var(--surface);color:var(--ink);
border:1px solid var(--border);border-radius:8px;box-shadow:0 4px 16px rgba(0,0,0,.15);padding:8px 10px;
font-size:.85rem;min-width:180px;max-width:260px}
.tt-day{color:var(--ink2);margin-bottom:4px}
.tt-row{display:flex;align-items:center;gap:6px;white-space:nowrap}
.tt-key{width:12px;height:0;border-top:2px solid;flex:none}.tt-key.fc{border-color:var(--fc)}.tt-key.obs{border-color:var(--obs)}
.tt-row strong{font-variant-numeric:tabular-nums}
.tablewrap{overflow-x:auto;margin-top:12px}
table{border-collapse:collapse;width:100%;font-size:.92rem}
caption{text-align:left;font-weight:600;margin-bottom:6px}
th,td{padding:8px 10px;border-bottom:1px solid var(--grid);text-align:left;vertical-align:top}
thead th{color:var(--ink2);font-weight:600;font-size:.82rem}
td.num{font-variant-numeric:tabular-nums;white-space:nowrap}
th[scope=row]{white-space:nowrap}
td .chip{min-width:9.5em;align-items:flex-start}
.small{font-size:.88rem}
footer{color:var(--ink2);font-size:.85rem;margin-top:24px}
@media (forced-colors:active){.obs-line,.fc-line,.fc-join{stroke:CanvasText}.obs-dot{fill:CanvasText}.band,.fc-bar-wet{fill:GrayText}
.obs-bar,.fc-bar,.fc-dot{fill:CanvasText}.chip-icon{forced-color-adjust:none}}
.chart.narrow{display:none}
.narrow .tick,.narrow .zone-label,.narrow .ref-label,.narrow .end-label{font-size:14px}.narrow .value-label{font-size:15px}
@media (max-width:560px){
 .chart.wide{display:none}.chart.narrow{display:block}
 .hero{font-size:2.8rem}
 .cardwrap{overflow:visible}
 table.cards,.cards tbody,.cards tr,.cards th,.cards td{display:block}
 .cards thead{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0)}
 .cards tr{border-bottom:1px solid var(--grid);padding:10px 0}
 .cards th[scope=row]{border:0;padding:0 0 4px;font-size:1rem}
 .cards td{border:0;padding:2px 0;display:flex;justify-content:space-between;gap:12px;white-space:normal}
 .cards td::before{content:attr(data-label);color:var(--ink2)}
 .cards caption{display:block}
 .cards td[data-label=Outlook]::before{content:none}
 .plain th,.plain td{padding:6px 6px}
 table.plain td.num{white-space:normal}
 table.monthly td.num,table.bert td.num{white-space:nowrap}table.bert th[scope=row]{min-width:0}
 table.monthly td.barcell{min-width:70px;width:auto}
 table.plain thead th{font-size:.78rem}
}
@media print{.tip,.hit{display:none}}
.nav{display:flex;gap:4px;margin:0 0 6px;font-size:.92rem}
.nav a{padding:4px 10px;border-radius:999px;text-decoration:none;color:var(--ink2)}
.nav a:hover{background:var(--grid);color:var(--ink)}
.nav a[aria-current=page]{background:var(--surface);color:var(--ink);font-weight:600;border:1px solid var(--border)}
.sr-only{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap}
.prose p,.prose li{max-width:68ch}.prose h3{font-size:1rem;margin:18px 0 6px}
.prose ul,.prose ol{padding-left:1.3em}.prose li{margin:4px 0}
.points{list-style:none;padding:0!important}.points li{margin:0 0 10px}
details.card>summary{cursor:pointer;list-style:none;display:flex;align-items:center;gap:10px}
details.card>summary::-webkit-details-marker{display:none}
details.card>summary::before{content:"";flex:none;width:8px;height:8px;border-right:2px solid var(--ink2);
border-bottom:2px solid var(--ink2);transform:rotate(-45deg);transition:transform .15s;margin:0 4px 0 2px}
details.card[open]>summary::before{transform:rotate(45deg)}
details.card>summary h2{margin:0}
details.card[open]>summary{margin-bottom:10px}
details.inner>summary{cursor:pointer;color:var(--link);margin:8px 0}
.box{background:var(--plane);border:1px solid var(--border);border-radius:10px;padding:4px 16px 8px;margin:16px 0}
@media (min-width:561px){table.plain td.num{white-space:nowrap}}
table.plain th[scope=row]{white-space:normal;min-width:8em}
.acc-line{fill:none;stroke-width:2;stroke-linejoin:round}.acc-line.fc{stroke:var(--fc)}.acc-line.s3{stroke:var(--s3)}
.acc-line.base{stroke:var(--ink2)}.acc-line.dash{stroke-dasharray:6 4}
.acc-dot{stroke:var(--surface);stroke-width:2}.acc-dot.fc{fill:var(--fc)}.acc-dot.s3{fill:var(--s3)}.acc-dot.base{fill:var(--ink2)}
.end-label{fill:var(--ink);font-size:12px}
.monthly td,.monthly th{padding:5px 10px}.monthly caption{font-weight:400;color:var(--ink2);font-size:.85rem}
.barcell{width:45%;min-width:140px;vertical-align:middle}
.mbar{position:relative;display:block;height:12px}
.mbar span{position:absolute;left:0;top:0;bottom:0;background:var(--obs);border-radius:0 4px 4px 0;max-width:100%}
.mbar i{position:absolute;top:-4px;bottom:-4px;border-left:1.5px dashed var(--ink2)}
@media (forced-colors:active){.mbar span{background:CanvasText}}
.k-s3{border-color:var(--s3)}.k-ink{border-color:var(--ink)}.k-water{border-color:var(--water)}
.k-thin{width:18px;height:0;border-top:1px solid var(--ink2);opacity:.6}
.mk-key{font-size:.9rem;color:var(--ink)}
.mapfig{margin:4px 0 12px}
svg.map{width:100%;height:auto;display:block;border-radius:10px;border:1px solid var(--border)}
.map-bg{fill:var(--mapbg)}.map-out{fill:var(--surface);fill-opacity:.6}
.catch{fill:none;stroke:var(--ink);stroke-width:2;stroke-linejoin:round}
.contour{fill:none;stroke:var(--ink2);stroke-opacity:.45;stroke-width:.8}
.stream{fill:none;stroke:var(--water);stroke-linecap:round;stroke-linejoin:round}
.stream.s1{stroke-width:1.2;stroke-opacity:.75}.stream.s2{stroke-width:2}.stream.s3{stroke-width:3.2}
.village{fill:var(--ink2)}
.vlabel,.mlabel,.brook-label,.area-label{paint-order:stroke;stroke:var(--surface);stroke-width:4px;stroke-linejoin:round}
.vlabel{font-size:13px;fill:var(--ink)}.mlabel{font-size:13px;font-weight:600;fill:var(--ink)}
.mk{fill:var(--ink);stroke:var(--surface);stroke-width:2}
.brook-label{font-size:14px;font-style:italic;font-weight:600;fill:var(--water)}
.area-label{font-size:12px;letter-spacing:.08em;text-transform:uppercase;fill:var(--ink2)}
.map-chip{fill:var(--surface);fill-opacity:.85}.scale path{stroke:var(--ink);stroke-width:1.5;fill:none}
.scale text,.north text{font-size:12px;fill:var(--ink)}.north path{fill:var(--ink)}.north text{font-weight:700}
@media (max-width:560px){.vlabel,.mlabel{font-size:17px}.area-label{font-size:15px}.brook-label{font-size:18px}}
@media (forced-colors:active){.acc-line,.stream,.catch{stroke:CanvasText}.acc-dot,.mk{fill:CanvasText}}
"""

JS = """
(function(){
  const tips = JSON.parse(document.getElementById('tipdata').textContent);
  const tip = document.getElementById('tip');
  const hits = Array.from(document.querySelectorAll('.hit'));
  function show(el){
    const d = tips[+el.dataset.i]; if(!d) return;
    tip.replaceChildren();
    const h = document.createElement('div'); h.className = 'tt-day'; h.textContent = d.day; tip.append(h);
    for (const [v, l, key] of d.rows){
      const r = document.createElement('div'); r.className = 'tt-row';
      const k = document.createElement('span'); k.className = 'tt-key ' + key;
      if(!key) k.style.visibility = 'hidden';
      const b = document.createElement('strong'); b.textContent = v;
      const s = document.createElement('span'); s.textContent = l;
      r.append(k, b, s); tip.append(r);
    }
    hits.forEach(x => x.classList.toggle('on', x.dataset.i === el.dataset.i));
    const fig = el.closest('figure'); fig.append(tip); tip.hidden = false;
    const fr = fig.getBoundingClientRect(), er = el.getBoundingClientRect();
    let left = er.right - fr.left + 8;
    if (left + tip.offsetWidth > fr.width) left = er.left - fr.left - tip.offsetWidth - 8;
    tip.style.left = Math.max(0, left) + 'px';
    tip.style.top = Math.max(0, er.top - fr.top + 8) + 'px';
  }
  function hide(){ tip.hidden = true; hits.forEach(x => x.classList.remove('on')); }
  hits.forEach(el => {
    el.addEventListener('pointerenter', () => show(el));
    el.addEventListener('focus', () => show(el));
    el.addEventListener('pointerleave', hide);
    el.addEventListener('blur', hide);
  });
  document.addEventListener('keydown', ev => { if (ev.key === 'Escape') hide(); });
})();
"""


FOOTER = """<footer>
<p>Contains Environment Agency flood and river level data, licensed under the Open Government Licence v3.0.
Weather forecast data by <a href="https://open-meteo.com/">Open-Meteo.com</a> (CC BY 4.0) from ECMWF and NOAA.
Not affiliated with or endorsed by the Environment Agency.</p>
</footer>"""


def nav(active):
    links = [("forecast", "./", "Forecast"), ("about", "about.html", "How it works")]
    items = "".join(f'<a href="{href}"{' aria-current="page"' if key == active else ""}>{label}</a>'
                    for key, href, label in links)
    return f'<nav class="nav" aria-label="Site">{items}</nav>'


SEASON_NOTE_UNTIL = pd.Timestamp("2027-05-31")   # link to the dated December 2026 explainer until then


def season_line(f):
    """How today's level compares with the same dates (+-7 days) in every earlier year of record."""
    try:
        D = load_daily()
        today = pd.Timestamp(f["today"])
        cur = float(f["hourly"][today - timedelta(days=1):].min())
        vals = []
        for k in range(1, 40):
            t = today - pd.DateOffset(years=k)
            v = D["lmin"][t - timedelta(days=7):t + timedelta(days=7)].mean()
            if not np.isnan(v):
                vals.append(v)
        n = len(vals)
        if n < 8 or np.isnan(cur):
            return ""
        lower = sum(v < cur for v in vals)
        if lower == 0:
            txt = f"That is low for the time of year: lower than at this point in any of the last {n} years."
        elif lower <= 0.2 * n:
            txt = f"That is low for the time of year: lower than at this point in {n - lower} of the last {n} years."
        elif lower >= 0.8 * n:
            txt = f"That is high for the time of year: higher than at this point in {lower} of the last {n} years."
        else:
            txt = "That is about normal for the time of year."
        link = (' <a href="about.html#season">Why it was so low in December 2026</a>.'
                if lower <= 0.2 * n and today <= SEASON_NOTE_UNTIL else "")
        return f'<p class="small">{e(txt)}{link}</p>'
    except Exception as ex:  # noqa: BLE001
        print("season line skipped:", ex)
        return ""


def page(f):
    today = f["today"]
    days = f["days"].iloc[:SHOW]
    issued = uk(f["issued_utc"])
    latest_t = uk(f["latest_time_utc"])
    age_h = (f["issued_utc"] - pd.Timestamp(f["latest_time_utc"]).tz_localize("UTC")).total_seconds() / 3600
    skey, slabel = level_status(f["latest_level"])
    k = int(np.argmax(days["median"].to_numpy()))
    peak = days.iloc[k]
    p_alert = 1 - np.prod(1 - days["prob_above_1.02m"].to_numpy())   # rough chance on any day
    p_alert = max(p_alert, days["prob_above_1.02m"].max())
    p_alert = min(p_alert, 1.0)
    p_prop = max(days["prob_above_1.32m"].max(), 0)
    worst = max((outlook(r) for _, r in days.iterrows()),
                key=lambda o: ["good", "warning", "serious", "critical"].index(o[0]))
    acc = accuracy()

    rows = []
    for _, r in days.iterrows():
        ok, oi, ol = outlook(r)
        rows.append(
            f'<tr role="row"><th scope="row" role="rowheader">{e(day_name(r["date"], today, medium=True))}</th>'
            f'<td role="cell" data-label="Peak" class="num">{r["median"]:.2f} m</td>'
            f'<td role="cell" data-label="Likely range" class="num">{r["p25"]:.2f}–{r["p75"]:.2f} m</td>'
            f'<td role="cell" data-label="High case" class="num">{r["p90"]:.2f} m</td>'
            f'<td role="cell" data-label="Chance &gt; 1.02 m" class="num">{pct(r["prob_above_1.02m"])}</td>'
            f'<td role="cell" data-label="Chance &gt; 1.32 m" class="num">{pct(r["prob_above_1.32m"])}</td>'
            f'<td role="cell" data-label="Rain" class="num"><span>{r["rain_median_mm"]:.1f} mm '
            f'<span class="muted">(up to {r["rain_p90_mm"]:.0f} mm)</span></span></td>'
            f'<td role="cell" data-label="Outlook">{chip(ok, oi, ol)}</td></tr>')

    stale = ""
    if age_h > 6:
        stale = (f'<div class="notice stale" role="alert"><p><strong>Gauge data is delayed.</strong> The latest '
                 f'reading is {age_h:.0f} hours old, so this forecast may be out of date.</p></div>')

    acc_txt = ""
    if acc:
        acc_txt = (f"Tested against 2024–2026 using the rain forecasts issued at the time, the forecast peak "
                   f"level was typically within about ±{acc[0]} cm for today/tomorrow and ±{acc[-1]} cm "
                   f"five days ahead. It tends to under-estimate the very highest floods by 0.1–0.2 m.")

    lvl_desc = (f"Observed level for the last {PAST} days and forecast daily peak for the next {SHOW}. "
                f"Highest expected peak {peak['median']:.2f} metres on {day_name(peak['date'], today, long=True)}. "
                f"Values for every day are in the table below.")

    return f"""<!doctype html>
<html lang="en-GB">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Ginge Brook at Steventon – 5-day level forecast</title>
<meta name="description" content="Unofficial 5-day forecast of the Ginge Brook level at Steventon, from rainfall forecasts.">
<style>{CSS}</style>
</head>
<body>
<a class="skip" href="#main">Skip to forecast</a>
<div class="wrap">
<header>
{nav("forecast")}
<h1>Ginge Brook at Steventon</h1>
<p>River level forecast for the next {SHOW} days · updated {e(issued.strftime("%H:%M, %a %-d %b %Y"))} (UK time)</p>
</header>
<div class="notice" role="note"><p><strong>Unofficial and experimental.</strong> This is a hobby model, not an
Environment Agency service. For official flood warnings use
<a href="{EA_STATION}">Check for flooding</a> or call Floodline on <a href="tel:03459881188">0345 988 1188</a>.</p></div>
{stale}
<main id="main">
<section class="card" aria-labelledby="now-h">
<h2 id="now-h">Right now</h2>
<div class="now">
<span class="hero">{f["latest_level"]:.2f} m</span>
{chip(skey, "✓" if skey in ("low", "normal") else "!", slabel)}
</div>
<p class="muted small">Steventon gauge, {e(latest_t.strftime("%H:%M, %a %-d %b"))}. Normal range 0.52–1.02 m.
Flooding of low-lying land is possible above 1.02 m, property flooding above 1.32 m. Record: 1.67 m (24 Nov 2024).</p>
{season_line(f)}
</section>

<section class="card" aria-labelledby="fc-h">
<h2 id="fc-h">Next {SHOW} days</h2>
<p class="headline">{chip(*worst)}<br>
Highest expected level <strong>{peak["median"]:.2f} m</strong> on {e(day_name(peak["date"], today, long=True))}
(likely {peak["p25"]:.2f}–{peak["p75"]:.2f} m). Chance of going above 1.02 m: <strong>{pct(p_alert)}</strong>;
above 1.32 m: <strong>{pct(p_prop)}</strong>.</p>

<figure>
<figcaption id="lvl-title">Brook level (metres)</figcaption>
<ul class="legend">
<li><span class="k k-line k-obs"></span>Observed, hour by hour</li>
<li><span class="k k-dot k-obs"></span>Observed daily peak</li>
<li><span class="k k-line k-fc"></span>Forecast daily peak</li>
<li><span class="k k-box k-band"></span>Likely range (darker 50%, lighter 80%)</li>
<li><span class="k k-dash"></span>Flood levels</li>
</ul>
<p class="sr-desc" hidden>{e(lvl_desc)}</p>
{level_svg(f)}
{level_svg(f, 400, 1, "narrow")}
<p class="muted small">The dots are each day's highest level, so the forecast for today sits above the hourly line:
it is the highest the brook is expected to reach at any time today.</p>
</figure>

<figure>
<figcaption id="rain-title">Rain over the catchment (mm per day)</figcaption>
<ul class="legend">
<li><span class="k k-box k-obs"></span>Observed</li>
<li><span class="k k-box k-fc"></span>Forecast (middle estimate)</li>
<li><span class="k k-box k-wet"></span>Wetter case (1 in 10)</li>
</ul>
{rain_svg(f)}
{rain_svg(f, 400, 1, "narrow")}
</figure>
<div class="tip" id="tip" hidden></div>

<div class="tablewrap cardwrap" role="region" aria-labelledby="tbl-cap" tabindex="0">
<table class="cards" role="table">
<caption id="tbl-cap">Daily peak level forecast</caption>
<thead role="rowgroup"><tr role="row"><th scope="col" role="columnheader">Day</th>
<th scope="col" role="columnheader">Peak</th><th scope="col" role="columnheader">Likely range</th>
<th scope="col" role="columnheader">High case</th><th scope="col" role="columnheader">Chance &gt;&nbsp;1.02&nbsp;m</th>
<th scope="col" role="columnheader">Chance &gt;&nbsp;1.32&nbsp;m</th><th scope="col" role="columnheader">Rain</th>
<th scope="col" role="columnheader">Outlook</th></tr></thead>
<tbody role="rowgroup">
{"".join(rows)}
</tbody>
</table>
</div>
<p class="muted small">Peak is the middle estimate of the day's highest level. Likely range covers half the outcomes;
high case is a 1-in-10 chance of going higher. Rain is the middle estimate, with a 1-in-10 wetter case.</p>
</section>

<section class="card small" aria-labelledby="how-h">
<h2 id="how-h">How this works</h2>
<p>The Ginge Brook drains 31.5 km² of chalk downland and clay vale above Steventon. Its level mostly follows how full
the chalk groundwater is, which builds up over months, plus quick rises a few hours after heavy rain. The same rain
lifts it about twice as much when the groundwater is already high.
<a href="about.html">Read how the forecast works</a>, including a map of the catchment.</p>
<p>A standard hydrological model (GR6J), tuned on 20 years of gauge records, is run forward with
{f["n_rain_scenarios"]} rainfall forecasts (ECMWF and NOAA ensembles) and corrected each day to what the gauge is
actually reading. The spread of results gives the ranges and chances shown. {e(acc_txt)}</p>
<p>Rain forecasts lose skill after about five days, so treat days 4–5 as a guide.
Extra: <a href="forecast-14-day.png">14-day outlook chart</a> ·
<a href="forecast.csv">forecast data (CSV)</a> · <a href="forecast.json">JSON</a> ·
<a href="{REPO}">source code</a>.</p>
</section>
</main>
{FOOTER}
</div>
<script type="application/json" id="tipdata">{json.dumps(tooltips(f))}</script>
<script>{JS}</script>
</body>
</html>
"""


def to_json(f):
    d = f["days"].copy()
    d["date"] = d["date"].dt.strftime("%Y-%m-%d")
    return {
        "station": "Ginge Brook at Steventon (EA 1796TH)",
        "issued_utc": f["issued_utc"].isoformat(),
        "latest_reading": {"time_utc": pd.Timestamp(f["latest_time_utc"]).tz_localize("UTC").isoformat(),
                           "level_m": round(f["latest_level"], 3)},
        "thresholds_m": {"top_of_normal_range": THRESH_ALERT, "property_flooding_possible": THRESH_PROPERTY},
        "days": json.loads(d.round(3).to_json(orient="records")),
    }


def record(f):
    hist = ROOT / "history" / "forecasts.csv"
    hist.parent.mkdir(exist_ok=True)
    d = f["days"].copy()
    d.insert(0, "lead_days", range(len(d)))
    d.insert(0, "issued_utc", f["issued_utc"].strftime("%Y-%m-%dT%H:%MZ"))
    d.insert(2, "latest_level_m", round(f["latest_level"], 3))
    d["date"] = d["date"].dt.strftime("%Y-%m-%d")
    d.round(3).to_csv(hist, mode="a", header=not hist.exists(), index=False)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-update", action="store_true")
    ap.add_argument("--record", action="store_true")
    a = ap.parse_args()
    f = fc.make_forecast(update=not a.no_update)
    SITE.mkdir(exist_ok=True)
    (SITE / "index.html").write_text(page(f), encoding="utf-8")
    (SITE / "forecast.json").write_text(json.dumps(to_json(f), indent=1))
    fc.write_csv(f, SITE / "forecast.csv")
    fc.plot_png(f, SITE / "forecast-14-day.png")
    (SITE / "about.html").write_text(about_html(CSS, nav("about"), FOOTER, f["n_rain_scenarios"]), encoding="utf-8")
    for a_ in ("catchment-relief.png",):
        if (ROOT / "assets" / a_).exists():
            shutil.copy(ROOT / "assets" / a_, SITE / a_)
    (SITE / ".nojekyll").write_text("")
    if a.record:
        record(f)
    print(f"site built: latest {f['latest_level']:.3f} m, peak next {SHOW} days "
          f"{f['days']['median'][:SHOW].max():.2f} m")


if __name__ == "__main__":
    main()
