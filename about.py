"""The 'How it works' page: a short explanation, then detail sections the reader can open.

Numbers come from the analysis outputs in results/ so the page stays in step with the model.
"""
import html
import json
from pathlib import Path

from diagram import CSS as DIAGRAM_CSS, model_diagram

ROOT = Path(__file__).parent
RES = ROOT / "results"
e = html.escape


def _j(name, default=None):
    try:
        return json.loads((RES / name).read_text())
    except Exception:  # noqa: BLE001
        return default or {}


def accuracy_svg(rc, cls="wide"):
    """Typical error (RMSE, cm) of the forecast daily peak by lead day, three ways."""
    wide = cls == "wide"
    series = [("ecmwf_real", "With the rain forecast at the time" if wide else "Forecast rain", "fc", False),
              ("perfect_rain", "With the rain that actually fell" if wide else "Actual rain", "s3", False),
              ("persistence", "Assume no change" if wide else "No change", "base", True)]
    vals = {k: [v * 100 for v in rc[k]["rmse_m"]] for k, *_ in series}
    n = len(vals["ecmwf_real"])
    W, H, ml, mr, mt, mb = (640, 260, 40, 196, 12, 40) if wide else (400, 260, 30, 96, 12, 44)
    ymax = max(10, -(-max(max(v) for v in vals.values()) // 2) * 2)
    X = lambda i: ml + i * (W - ml - mr) / (n - 1)  # noqa: E731
    Y = lambda v: mt + (ymax - v) / ymax * (H - mt - mb)  # noqa: E731
    s = [f'<svg class="chart {cls}" viewBox="0 0 {W} {H}" role="img" aria-labelledby="acc-cap" aria-describedby="acc-desc">']
    for v in range(0, int(ymax) + 1, 2):
        s.append(f'<line class="grid" x1="{ml}" x2="{W - mr}" y1="{Y(v):.1f}" y2="{Y(v):.1f}"/>')
        s.append(f'<text class="tick num" x="{ml - 6}" y="{Y(v) + 4:.1f}" text-anchor="end">{v}</text>')
    s.append(f'<line class="axis" x1="{ml}" x2="{W - mr}" y1="{Y(0):.1f}" y2="{Y(0):.1f}"/>')
    for i in range(n):
        s.append(f'<text class="tick" x="{X(i):.1f}" y="{H - mb + 18}" text-anchor="middle">{i + 1}</text>')
    s.append(f'<text class="tick" x="{(ml + W - mr) / 2:.1f}" y="{H - 4}" text-anchor="middle">days ahead</text>')
    ends = []
    for key, label, cls, dashed in series:
        v = vals[key]
        pts = " L".join(f"{X(i):.1f},{Y(x):.1f}" for i, x in enumerate(v))
        s.append(f'<path class="acc-line {cls}{" dash" if dashed else ""}" d="M{pts}"/>')
        for i, x in enumerate(v):
            s.append(f'<circle class="acc-dot {cls}" cx="{X(i):.1f}" cy="{Y(x):.1f}" r="4.5" tabindex="-1">'
                     f'<title>{e(label)}: about {x:.1f} cm typical error, {i + 1} day{"s" if i else ""} ahead</title></circle>')
        ends.append([Y(v[-1]), label, v[-1]])
    ends.sort()
    for k in range(1, len(ends)):                       # keep end labels at least 16 px apart
        ends[k][0] = max(ends[k][0], ends[k - 1][0] + (16 if wide else 19))
    for y, label, v in ends:
        s.append(f'<text class="end-label" x="{X(n - 1) + 10:.1f}" y="{y + 4:.1f}">{e(label)}</text>')
    s.append("</svg>")
    return "\n".join(s)


def season_section(sc):
    """Dated explainer: why the brook was so low in early December 2026 (from season.py)."""
    if not sc:
        return ""
    w3, w6, w12 = sc["windows"]["3mo"], sc["windows"]["6mo"], sc["windows"]["12mo"]
    lv, gw = sc["level"], sc["groundwater"]
    top = max(200, max(m["pct_normal"] for m in sc["monthly"]))
    rows = "".join(
        f'<tr><th scope="row">{e(m["month"])}</th><td class="num">{m["rain_mm"]:.0f} mm</td>'
        f'<td class="num">{m["pct_normal"]}%</td>'
        f'<td class="barcell" aria-hidden="true"><span class="mbar"><span style="width:{100 * m["pct_normal"] / top:.1f}%"></span>'
        f'<i style="left:{100 * 100 / top:.1f}%"></i></span></td></tr>'
        for m in sc["monthly"])
    nl = lv["next_lowest"]
    asof = pd_date(sc["as_of"])
    return f"""<details class="card prose" id="season">
<summary><h2>Why the brook was so low in {asof}</h2></summary>
<p>In the first ten days of December 2026 the brook's daily low averaged {lv["m"]:.2f} m. That was the lowest for the
time of year in the {lv["years"]} years of records. The next lowest were {nl[0]["year"]} ({nl[0]["m"]:.2f} m) and
{nl[1]["year"]} ({nl[1]["m"]:.2f} m), and the average is {lv["average_m"]:.2f} m. Groundwater in the Betterton
borehole was the {ordinal(gw["rank_lowest"])} lowest for the date.</p>
<h3>Autumn was not especially dry</h3>
<p>September to November brought {w3["gauge_mm"]} mm at the local rain gauges, {w3["gauge_pct_avg"]}% of their average
since 2008. The ERA5 estimate for the catchment, which goes back further, puts it at {w3["era5_pct_normal"]}% of the
1991–2020 normal. October was wet.</p>
<h3>The dry spell was spring and summer</h3>
<div class="tablewrap"><table class="plain monthly">
<caption>Rain each month over the catchment, compared with the 1991–2020 normal</caption>
<thead><tr><th scope="col">Month</th><th scope="col">Rain</th><th scope="col">Normal = 100%</th>
<th scope="col"><span class="sr-only">Bar</span></th></tr></thead>
<tbody>{rows}</tbody></table></div>
<p class="muted small">ERA5 reanalysis for the catchment, from Open-Meteo. The dashed line marks a normal month.</p>
<p>The winter of 2025–26 was wet, so the chalk started 2026 well filled. Then April had a quarter of its normal rain
and July almost none. Over June to November the local gauges caught {w6["gauge_mm"]} mm, {w6["gauge_pct_avg"]}% of
average, the {ordinal(w6["gauge_rank_driest"])} driest of {w6["gauge_years"]} years. Plants and evaporation use
far more water in summer. Rain minus that potential evaporation came to {w6["effective_mm"]} mm, against a normal
{w6["effective_normal_mm"]} mm: the {ordinal(w6["effective_rank_driest"])} driest since 1981.</p>
<h3>Why a normal autumn has not lifted it</h3>
<p>After a dry summer the soil is short of water. Autumn rain goes first into wetting the soil back up, and plants
use some of it. Only once the soil is wet through does water drain down into the chalk. Hydrologists call that
recharge. The chalk then feeds the springs over the following weeks and months. So the brook follows the recharge,
not the autumn rain directly. This year the soil started very dry, so recharge started late. Most of October's rain
went into the soil, not the chalk.</p>
<p>The brook should start to rise as recharge gets going, but from an unusually low starting point.</p>
<p class="muted small">Figures to {asof}, from <code>season.py</code> in the repository.</p>
</details>
"""


def ordinal(n):
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def pd_date(iso):
    from datetime import date
    d = date.fromisoformat(iso)
    return d.strftime("%B %Y") if d.day > 25 else f"early {d.strftime('%B %Y')}" if d.day <= 10 else d.strftime("%B %Y")


def _short_date(iso):
    from datetime import date
    d = date.fromisoformat(iso)
    return f"{d:%a} {d.day} {d:%b}"


def _list(xs):
    return ", ".join(xs[:-1]) + " and " + xs[-1]


def storm_bert_html(sb):
    """Storm Bert replay (stormbert.py): forecast, high case and the rain miss."""
    rows = sb.get("rows", [])
    if not rows:
        return ""
    m = lambda key: _list([f"{r[key]:.2f} m" for r in rows])  # noqa: E731
    hc = _list([f"{r['correlated']['high_case_m']:.2f} m" for r in rows])
    hc_lo = _list([f"{r['independent']['high_case_m']:.2f} m" for r in rows])
    p_prop = _list([f"{r['correlated']['p_above_property'] * 100:.0f}%" for r in rows])
    days = _list([str(r["days_before"]) for r in rows])
    first, last = rows[0], rows[-1]
    over = [r for r in rows if r["forecast_m"] > 1.32]
    over_txt = ("none passed" if not over else "only the last passed" if over == [last]
                else f"{len(over)} passed")
    share = sb.get("share_big_forecasts_with_175pct_rain", 0.05)
    measures = [
        ("Forecast peak", lambda r: f'{r["forecast_m"]:.2f} m'),
        ("High case (1 in 10)", lambda r: f'{r["correlated"]["high_case_m"]:.2f} m'),
        ("Chance above 1.32 m", lambda r: f'{r["correlated"]["p_above_property"] * 100:.0f}%'),
        ("Rain forecast to the 24th", lambda r: f'{r["rain_forecast_to_peak_mm"]:.0f} mm'),
        ("Rain that fell", lambda r: f'{r["rain_fell_to_peak_mm"]:.0f} mm'),
        ("Model run with the rain that fell", lambda r: f'{r["with_actual_rain_m"]:.2f} m'),
    ]
    head = "".join(f'<th scope="col">{r["days_before"]} day{"s" if r["days_before"] > 1 else ""} before'
                   f'<br><span class="muted">{_short_date(r["issued"])}</span></th>' for r in rows)
    tbl = "".join(f'<tr><th scope="row">{name}</th>' + "".join(f'<td class="num">{fn(r)}</td>' for r in rows)
                  + "</tr>" for name, fn in measures)
    return f"""<p>The record {sb.get("observed_m", 1.67):.2f} m daily peak came on 24 November 2024. Forecasts issued
{days} days before gave peaks of {m("forecast_m")}. All three were well above the 1.02 m alert level, but {over_txt}
the 1.32 m property level.</p>
<p><strong>The high case</strong>, the level only 1 in 10 futures go above, would have been about {hc}. The chance of
passing 1.32 m would have been about {p_prop}. So the forecast page would have shown a real chance of property
flooding five days ahead, but even its high case stayed below the record.</p>
<p><strong>The shortfall was almost all in the rain forecast.</strong> For the five days to the 24th, ECMWF forecast
about {first["rain_forecast_to_peak_mm"]:.0f} mm and {first["rain_fell_to_peak_mm"]:.0f} mm fell. Even the day before,
it forecast {last["rain_forecast_to_peak_mm"]:.0f} mm for the 24th, and {last["rain_fell_to_peak_mm"]:.0f} mm fell.
Run with the rain that actually fell, the model gives {m("with_actual_rain_m")}, close to what happened. When ECMWF has
forecast a wet week of this size, this much more rain than forecast has fallen about 1 time in
{1 / share:.0f}.</p>
<div class="tablewrap"><table class="plain bert">
<caption class="sr-only">Storm Bert: forecasts for 24 November 2024, by when they were issued</caption>
<thead><tr><td></td>{head}</tr></thead>
<tbody>{tbl}</tbody></table></div>
<p class="muted small">The ensemble rain forecasts from 2024 are no longer available, so the high case is rebuilt. The
forecast rain is scaled up and down by how far out ECMWF's forecasts of a similar size have been since 2024. The
model's own error is then added, as in the live forecast. If each day's rain error is instead treated as unrelated to
the next day's, the high case comes out lower: {hc_lo}. Rain is counted to the end of the 24th. From
stormbert.py.</p>"""


def about_html(css, nav, footer, n_rain=82):
    cat = _j("catchment.json")
    an = _j("analysis.json")
    rc = _j("realcheck_scores.json")
    sb = _j("storm_bert.json", {}) or {}
    nb = _j("neighbours_check.json")
    par = _j("params.json")
    op = par.get("operational", {}).get("params", par.get("operational", {}))
    map_svg = (ROOT / "assets" / "catchment_map.svg").read_text() if (ROOT / "assets" / "catchment_map.svg").exists() else ""
    area = cat.get("area_km2", 31.5)
    real = [round(x * 100, 1) for x in rc.get("ecmwf_real", {}).get("rmse_m", [])]
    hit = rc.get("ecmwf_real", {}).get("alert_hit_rate", [])
    far = rc.get("ecmwf_real", {}).get("alert_false_alarm_ratio", [])
    rise_base = an.get("rise_cm_per_10mm_by_base", {})
    st = {r["band"]: r for r in nb.get("steventon", {}).get("table", [])}

    def band_row(site, col, fmt="{:.1f}"):
        t = nb.get(site, {}).get("table", [])
        return [fmt.format(r[col]) for r in t]

    acc_rows = "".join(
        f'<tr><th scope="row">{i + 1}</th>'
        f'<td class="num">{rc["ecmwf_real"]["rmse_m"][i] * 100:.1f} cm</td>'
        f'<td class="num">{rc["perfect_rain"]["rmse_m"][i] * 100:.1f} cm</td>'
        f'<td class="num">{rc["persistence"]["rmse_m"][i] * 100:.1f} cm</td>'
        f'<td class="num">{hit[i] * 100:.0f}%</td><td class="num">{far[i] * 100:.0f}%</td></tr>'
        for i in range(len(real))) if real else ""

    ratio = lambda s, k: nb.get(s, {}).get("ratio_high_vs_low", {}).get(k, float("nan"))  # noqa: E731
    bl_q, lc_q = band_row("blewbury", "quickflow_pct_of_rain"), band_row("letcombe", "quickflow_pct_of_rain")
    st_rise = [f'{st[b]["cm_per_10mm"]:.1f}' for b in st] if st else ["4.7", "5.1", "9.7"]
    bert_html = storm_bert_html(sb)

    def bert_hc(i):
        rows = sb.get("rows", [])
        return f'{rows[i]["correlated"]["high_case_m"]:.2f} m' if rows else "1.56 m"

    return f"""<!doctype html>
<html lang="en-GB">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>How the Ginge Brook forecast works</title>
<meta name="description" content="How the unofficial Ginge Brook flood forecast for Steventon works: the catchment, the chalk groundwater, the model and how accurate it is.">
<style>{css}{DIAGRAM_CSS}</style>
</head>
<body>
<a class="skip" href="#main">Skip to content</a>
<div class="wrap">
<header>
{nav}
<h1>How the forecast works</h1>
<p>The Ginge Brook at Steventon: where its water comes from, and how the forecast is made.</p>
</header>
<main id="main">

<section class="card prose" aria-labelledby="short-h">
<h2 id="short-h">The short version</h2>
<ul class="points">
<li><strong>Where the water comes from.</strong> The Ginge Brook drains {area} km² (about {area / 2.59:.0f} square
miles). That land runs from the top of the Downs above Ginge and the Hendreds, at 239 m, down to the river gauge at
Steventon, at 63 m.</li>
<li><strong>What sets the level.</strong> More than half of that land is chalk downland. Rain soaks into chalk rather
than running off. It comes out weeks or months later through springs at the foot of the Downs. So the brook mostly
follows how full the chalk is. That is why it creeps up through a wet winter and falls slowly through spring.
(<a href="#season">Why it was so low in December 2026</a>.)</li>
<li><strong>Storms on top.</strong> A heavy burst of rain adds a quick rise, which peaks about
{an.get("lag_centroid_to_peak_h_median", 9):.0f} hours after the middle of the storm. The same storm lifts the brook
about twice as much when the chalk is full as when it is low.</li>
<li><strong>The model.</strong> The model is a standard hydrology model called GR6J. It keeps a running account of the
water stored in the soil, in the chalk and in the channels. It was tuned on 18 years of local rainfall and river level
records. In the years it was not tuned on, it explains about 86% of the ups and downs in daily level.</li>
<li><strong>The forecast.</strong> Every 6 hours, {n_rain} computer weather forecasts of the rain for the next 16 days
are each run through the model. The spread of the answers gives the ranges and chances on the forecast page.</li>
<li><strong>How good it is.</strong> The forecast was tested with the real weather forecasts issued in 2024–2026. Its
predicted daily peak was typically within about {real[0] if real else 3.5:.0f} cm the next day, and about
{real[-1] if real else 7.7:.0f} cm a week ahead. Its biggest misses come when the rain forecast is wrong. The day
before Storm Bert's record 1.67 m in November 2024, the weather forecast had only about half the rain that fell, so it
forecast 1.46 m, with a high case of {bert_hc(-1)}. (<a href="#accuracy">More on Storm Bert</a>.)</li>
</ul>
<figure class="dgfig">
<figcaption>How rain becomes the brook level</figcaption>
{model_diagram(op)}
<p class="muted small">Solid arrows carry water. Dashed arrows change the level without carrying water. The tanks are
not real places: they are running totals the model keeps of how much water is held in the soil and the chalk.</p>
</figure>
<p class="muted small">Open any section below for the detail.</p>
</section>

<details class="card prose" id="catchment">
<summary><h2>The catchment</h2></summary>
<figure class="mapfig">
{map_svg}
<ul class="legend map-legend" aria-label="Map key">
<li><span class="k k-line k-ink"></span>Catchment boundary</li>
<li><span class="k k-line k-water"></span>Valleys and brook (thicker = more land drains to it)</li>
<li><span class="k k-thin"></span>Height contours: 100, 150 and 200 m</li>
<li><span class="mk-key">●</span>River gauge <span class="mk-key">◆</span>Borehole <span class="mk-key">■</span>Rain gauge</li>
</ul>
</figure>
<p>The catchment is all the land whose rain drains to the Steventon gauge. It was worked out from the Environment
Agency's LiDAR survey of the ground surface, measured from the air at 2 m resolution and resampled to 20 m squares.
Each square sends its water to its steepest downhill neighbour. Every square whose water ends up at the gauge is
inside the catchment.</p>
<ul>
<li><strong>Size:</strong> {area} km², about 9 km from south to north and up to 9 km wide.</li>
<li><strong>Height:</strong> {cat.get("elev_min_m", 62.6):.0f} m at the gauge, {cat.get("elev_max_m", 238.6):.0f} m at
the top, half of it above {cat.get("elev_median_m", 122.6):.0f} m. About {cat.get("frac_above_120m", .56) * 100:.0f}% is
above 120 m, which is roughly the chalk downland.</li>
<li><strong>Valleys:</strong> The lines on the map are the valleys the ground would channel water along. On the Downs
most are dry valleys, which only carry water after very long spells of rain. The flowing brook starts at springs along
the foot of the Downs.</li>
<li><strong>Underground:</strong> Water in the chalk does not follow the surface watershed exactly. Some of it seeps to
or from neighbouring catchments. The model has a term for that.</li>
<li><strong>Rainfall:</strong> The West Ilsley rain gauge is just outside the southern edge. The model uses the average
of West Ilsley and Abingdon, 4 km north of Steventon. Each gauge on its own matches the brook about equally well.</li>
</ul>
<p>Knowing the area matters because it links rainfall to river flow. One millimetre of rain on {area} km² is
{area * 1000:,.0f} cubic metres of water. It also lets the model be checked against neighbouring catchments.</p>
</details>

<details class="card prose" id="groundwater">
<summary><h2>Chalk, soil and groundwater</h2></summary>
<p>The Environment Agency measures the groundwater in a borehole at Betterton, inside the catchment. The brook's daily
low level tracks that groundwater closely (correlation {an.get("corr_dailymin_vs_gw", .863):.2f}). The total rain over
the previous six months predicts the day's peak level far better than the previous day's rain does (correlation
{an["antecedent_windows"][9]["r_rain_vs_max"] if an.get("antecedent_windows") else .77:.2f} against
{an["antecedent_windows"][0]["r_rain_vs_max"] if an.get("antecedent_windows") else .24:.2f}).</p>
<p>So soil type matters less here than in many places. Chalk soils are thin and drain downwards quickly, so the
downland mostly acts as a slow sponge. Soil matters more in the clay vale around the Hendreds and Steventon, where
field drains and ditches carry rain off quickly. The model does not use soil maps. It learns how much water the ground
holds from the records: about {op.get("X1", 130):.0f} mm in the soil store.</p>
</details>

{season_section(_j("season_context.json"))}
<details class="card prose" id="storms">
<summary><h2>Why the same rain lifts the brook more when it is already high</h2></summary>
<p>At Steventon, each 10 mm of rain lifts the brook:</p>
<div class="tablewrap"><table class="plain">
<caption class="sr-only">Rise in brook level per 10 mm of rain, by how high the groundwater was</caption>
<thead><tr><th scope="col">Groundwater at Betterton</th><th scope="col">Low</th><th scope="col">Middle</th>
<th scope="col">High</th></tr></thead>
<tbody>
<tr><th scope="row">Rise per 10 mm of rain</th>{"".join(f'<td class="num">{v} cm</td>' for v in st_rise)}</tr>
<tr><th scope="row">By starting level (below 0.6 m / 0.6–0.8 m / above 0.8 m)</th>
<td class="num">{rise_base.get("base<0.6m", 4.4)} cm</td><td class="num">{rise_base.get("0.6-0.8m", 6.0)} cm</td>
<td class="num">{rise_base.get("base>0.8m", 11.2)} cm</td></tr>
</tbody></table></div>
<p>Median of {sum(int(st[b]["n"]) for b in st) if st else 544} storms of 8 mm or more, 2007–2026. The effect holds within
winters alone, so it is not just summer against winter.</p>
<h3>What it is not</h3>
<ul>
<li><strong>Not just the first few millimetres being soaked up.</strong> If dry ground absorbed the start of each storm
and then let the rest through, the extra rise would appear only after a set amount of rain. It does not. In every
condition the rise starts with the first millimetre. Each millimetre simply counts for more when groundwater is
high.</li>
<li><strong>Not a faster route.</strong> The peak arrives about 10–13 hours after the rain whatever the conditions.
So the extra water is coming from the same nearby places, just more of it.</li>
</ul>
<h3>Checked on two neighbouring streams with flow gauges</h3>
<p>Mill Brook at Blewbury and Letcombe Brook at Letcombe Bassett are small chalk spring streams nearby. Both have
weirs that measure flow as well as level. The same storms were grouped the same way:</p>
<div class="tablewrap"><table class="plain">
<caption class="sr-only">How much bigger the storm response is with high groundwater than with low groundwater</caption>
<thead><tr><th scope="col">High groundwater compared with low</th><th scope="col">Blewbury</th>
<th scope="col">Letcombe</th></tr></thead>
<tbody>
<tr><th scope="row">Extra peak flow per 10 mm of rain</th><td class="num">{ratio("blewbury", "peak_flow_rise"):.1f}×</td>
<td class="num">{ratio("letcombe", "peak_flow_rise"):.1f}×</td></tr>
<tr><th scope="row">Share of the rain that runs off within 2 days</th>
<td class="num">{ratio("blewbury", "quickflow_share"):.1f}× ({bl_q[0]}% → {bl_q[-1]}%)</td>
<td class="num">{ratio("letcombe", "quickflow_share"):.1f}× ({lc_q[0]}% → {lc_q[-1]}%)</td></tr>
<tr><th scope="row">Level rise per 10 mm of rain</th><td class="num">{ratio("blewbury", "level_rise"):.1f}×</td>
<td class="num">{ratio("letcombe", "level_rise"):.1f}×</td></tr>
</tbody></table></div>
<p>So with measured flow, the effect is real. When groundwater is high, the same storm sends about twice as much
water quickly down the stream. The likely reasons:</p>
<ul>
<li><strong>The wet strip along the valley floor grows.</strong> When the chalk is full, the water table reaches the
surface along the valley bottoms and around the springs. Rain falling there cannot soak in, so it runs straight to the
stream. The higher the groundwater, the wider that strip.</li>
<li><strong>Springs react faster.</strong> When the water table rises into the upper chalk, which is more cracked and
fissured, water moves through it far more quickly. So the springs respond to a storm within hours.</li>
<li><strong>Drains switch on.</strong> In the clay vale, field drains and ditches only run once the clay is
saturated.</li>
</ul>
<h3>Why level and flow tell slightly different stories</h3>
<p>At the two weirs, the level rise does <em>not</em> get bigger. Their V-shaped notch widens with depth. At high flows,
each extra centimetre of depth carries {nb.get("blewbury", {}).get("level_cm_added_per_l_s", {}).get("low_flows", .072) / max(nb.get("blewbury", {}).get("level_cm_added_per_l_s", {}).get("high_flows", .035), 1e-6):.0f}–{nb.get("letcombe", {}).get("level_cm_added_per_l_s", {}).get("low_flows", .082) / max(nb.get("letcombe", {}).get("level_cm_added_per_l_s", {}).get("high_flows", .026), 1e-6):.0f}
times as much flow as at low flows. That cancels out the extra water. At Steventon the level rise grows anyway. So
either Steventon gets a bigger boost in quick runoff than the small spring streams, or the channel near the gauge holds
water back more at high flows. A bigger boost is likely, because its catchment includes the clay vale and village
drainage. Bridges, culverts or weed growth could also hold water back. Without flow measurements at Steventon the two
can't be fully separated.</p>
<aside class="box">
<h3>How a flow gauge works</h3>
<p>Most river gauges, Steventon included, measure only the water level. They use a float in a pipe beside the river,
a pressure sensor on the bed, or a radar looking down. Turning level into flow needs a <em>rating</em>, a fixed
relationship between level and flow. There are two common ways to get one:</p>
<ul>
<li><strong>A structure of known shape.</strong> A weir or flume, like the flat-V weirs at Blewbury and Letcombe, makes
the flow depend only on the depth of water over its crest. A standard equation then converts depth into flow.</li>
<li><strong>Measuring a natural channel.</strong> Hydrologists measure the flow by hand at many different levels. They
wade in with a current meter or float an acoustic Doppler sensor across, measure the water speed across the river,
and multiply by the cross-section area. A curve through those spot measurements becomes the rating, and it is
re-checked as the channel changes.</li>
</ul>
<p>Some stations measure water speed continuously using ultrasound or electromagnetic sensors. Steventon has no
published rating, so the model learns its own level–flow curve from the records.</p>
</aside>
</details>

<details class="card prose" id="model">
<summary><h2>The model</h2></summary>
<p>GR6J comes from a family of rainfall–runoff models developed by INRAE, the French national research institute for
agriculture, food and the environment. Flood forecasters and researchers use them worldwide. It treats the catchment
as a few connected tanks (the diagram at the top of the page shows how they connect):</p>
<ol>
<li><strong>Soil tank</strong> (about {op.get("X1", 130):.0f} mm). Rain fills it and evaporation empties it. The fuller
it is, the more of each millimetre of rain passes on.</li>
<li><strong>Delay</strong> (about {op.get("X4", 1.66) * 24:.0f} hours). Water passing on is spread out in time, like
water draining through the ground to the stream.</li>
<li><strong>Fast tank</strong>. It drains over days and gives the storm rises.</li>
<li><strong>Slow tank</strong>. It stands in for the chalk groundwater and drains over weeks to months.</li>
<li><strong>Exchange</strong>. Water is gained from or lost to neighbouring chalk, depending on how full the tanks
are.</li>
</ol>
<p>Two additions turn flow into the level at Steventon. The first is a level–flow curve fitted to the records. The
second is a short extra rise after heavy rain, sized by how full the slow tank is, which captures the effect described
above.</p>
<p>The model's 13 settings were tuned on 2007–2018 and then tested on 2019–2026. On the test years it explained 86% of
the variation in daily peak level. Its typical error was about 6.5 cm. Left to run without corrections it reads about
9 cm too low at high levels, so the forecast corrects it each day against the latest gauge readings. For the live
forecast it was re-tuned on all the years.</p>
<p><strong>A second version for low levels.</strong> In December 2026 the forecasts ran too high. Part of that was rain
that was forecast but didn't fall. The rest was a fault in the model: when rain fell on a low brook, it made the brook
rise too much. The same fault showed up in earlier years, by about 4 to 5 cm the next day. A second version of the same
model, without the extra storm rise, does this much less. So when the brook is forecast to stay below 0.8 m, the
forecast is now the average of the two. The second version's share shrinks between 0.8 m and 1.0 m. Above that, only
the first version is used, because the second reads too low in big floods.</p>
</details>

<details class="card prose" id="forecast">
<summary><h2>How each forecast is made</h2></summary>
<ol>
<li>Fetch the latest 15-minute readings from the Steventon gauge and the West Ilsley and Abingdon rain gauges, from the
Environment Agency.</li>
<li>Run both versions of the model through the recorded rain up to today, so their tanks hold today's amount of
water.</li>
<li>Fetch {n_rain} rain forecasts for the next 16 days from Open-Meteo. 51 come from ECMWF, the European weather
centre, and 31 from NOAA, the US weather service. Each is a full run of a weather model started from slightly
different conditions, so together they show how sure or unsure the weather models are.</li>
<li>Run both versions forward with each one and combine them, as described under “The model”. Each combined run is repeated 25 times with a random error added, sized from how
far the model was out in past years. That gives {n_rain * 25:,} possible futures.</li>
<li>Correct for the model's recent error. If it has been reading 10 cm high over the last three days, the forecast is
lowered by most of that. How much depends on the level. When the brook is below 0.6 m it is fed by the chalk alone,
and an error lasts for weeks: about 9 cm of the 10 is still taken off a week ahead. At higher levels the error is
more often from one storm and clears as the storm water drains: about 8 cm is taken off a week ahead, 7 cm at two
weeks. The forecast also uses today's highest reading so far. Today's peak can't be lower than that, and it nudges
tomorrow's forecast a little too.</li>
<li>Summarise. The middle estimate is the median of all the futures, the likely range is the middle half, and the
high case is the level only 1 in 10 futures go above. The chances are the share of futures above each level.</li>
</ol>
<p><strong>The “1 in 10 wetter case” for rain</strong> is taken straight from the weather models. For each day, it is the
amount of rain that only 1 in 10 of the {n_rain} forecasts go above. The middle estimate is the median forecast. Each
day is worked out separately, so the wetter-case bars are not one single scenario. The weather models are often too
sure of themselves, especially for thundery showers, so the true spread is probably wider.</p>
<p>The forecast runs automatically four times a day on GitHub. Each morning's forecast is saved, so its accuracy can
be checked later.</p>
</details>

<details class="card prose" id="accuracy">
<summary><h2>How accurate it is</h2></summary>
<p>ECMWF keeps the forecasts it actually issued. The model was re-run from every day between February 2024 and November
2026, using the rain forecast available on that day. It was compared with what the gauge then recorded.</p>
<figure>
<figcaption id="acc-cap">Typical error in the forecast daily peak level (cm)</figcaption>
<ul class="legend">
<li><span class="k k-line k-fc"></span>With the rain forecast at the time</li>
<li><span class="k k-line k-s3"></span>With the rain that actually fell</li>
<li><span class="k k-dash"></span>Assume no change</li>
</ul>
<p id="acc-desc" class="sr-only">Typical error grows from about {real[0] if real else 3.5} cm one day ahead to about
{real[-1] if real else 7.7} cm seven days ahead. With perfect knowledge of the rain it would stay near 3 to 4 cm.
Assuming the level stays the same does worse throughout. Values are in the table below the chart.</p>
{accuracy_svg(rc) + accuracy_svg(rc, "narrow") if real else ""}
</figure>
<p>The gap between the blue and green lines is the cost of not knowing the rain in advance. The gap between blue and
grey is what the model adds over simply assuming no change.</p>
<p>Day 1 here is “today” on the forecast page: the day after the last full day of readings. This check leaves out
today's readings so far, which the live forecast uses. With them, the typical error for today on 2019–2026 drops from
about 3 cm to about 2.5 cm on the early-morning run and about 1.4 cm on the late-afternoon run.</p>
<details class="inner"><summary>Show the numbers</summary>
<div class="tablewrap"><table class="plain">
<caption class="sr-only">Forecast error and flood-alert detection by days ahead</caption>
<thead><tr><th scope="col">Days ahead</th><th scope="col">With forecast rain</th><th scope="col">With actual rain</th>
<th scope="col">No change</th><th scope="col">Days above 1.02 m caught</th><th scope="col">False alarms</th></tr></thead>
<tbody>{acc_rows}</tbody></table></div>
<p class="muted small">Typical error is the root-mean-square error of the daily peak. “Caught” is the share of days
above 1.02 m that were forecast above 1.02 m. “False alarms” is the share of forecasts above 1.02 m that did not
happen. Based on {rc.get("n_origins", 982)} forecast days including {rc.get("alert_days_in_period", 100)} days above
1.02 m.</p>
</details>
<h3>Storm Bert, November 2024</h3>
{bert_html}
</details>

<details class="card prose" id="limits">
<summary><h2>Limits</h2></summary>
<ul>
<li>This is an unofficial hobby model, not a flood warning service. Always check
<a href="https://check-for-flooding.service.gov.uk/station/7082">the Environment Agency</a>.</li>
<li>Rain forecasts lose most of their skill after about five days, and showers are hard to place.</li>
<li>It knows nothing about blocked culverts, surface water from roads, or local drainage problems.</li>
<li>It has no snow model. Snowmelt is rare here but would be missed.</li>
<li>If the gauge stops reporting, the forecast carries on from older data. The forecast page says when that
happens.</li>
<li>It is built on 2007–2026. Changes to the channel, abstraction or land use could shift the relationship.</li>
</ul>
</details>

<details class="card prose" id="data">
<summary><h2>Data, code and credits</h2></summary>
<ul>
<li>River level, rainfall and groundwater: Environment Agency Hydrology and flood-monitoring APIs (Open Government
Licence v3.0).</li>
<li>Terrain: Environment Agency LiDAR composite DTM, 2 m (Open Government Licence v3.0).</li>
<li>Weather forecasts and past weather: <a href="https://open-meteo.com/">Open-Meteo.com</a> (CC BY 4.0), with data
from ECMWF, NOAA and Copernicus ERA5.</li>
<li>Model: GR6J (Pushpalatha et al. 2011), from the GR family (Perrin et al. 2003), INRAE.</li>
<li>Code, analysis and the full method: <a href="https://github.com/cjj23/ginge-brook-flood">github.com/cjj23/ginge-brook-flood</a>.</li>
</ul>
</details>
</main>
{footer}
</div>
<script>
function openHash(){{const d=document.getElementById(location.hash.slice(1));
if(d&&d.tagName==='DETAILS'){{d.open=true;d.scrollIntoView();}}}}
window.addEventListener('hashchange',openHash);openHash();
</script>
</body>
</html>
"""
