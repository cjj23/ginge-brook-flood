"""Exploratory analysis: how does Ginge Brook at Steventon respond to rain?

1. cross-correlation of hourly rain with hourly level rise (response lag)
2. storm events: rain total vs peak rise, split by how high the base level was
3. base level vs chalk groundwater (Betterton borehole)
4. which antecedent-rain window best explains the daily max level
Charts -> results/, numbers -> results/analysis.json
"""
import json
from pathlib import Path

import matplotlib
import numpy as np
import pandas as pd

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

from common import load_hourly, load_daily  # noqa: E402

RES = Path(__file__).parent / "results"
out = {}

H = load_hourly()
lvl, rain = H["level"], H["rain"]

# ---- 1. lag: cross-correlation of rain with level rise --------------------------------
rise = lvl.diff()
lags = np.arange(0, 49)
xc = {}
for name in ["rain_wi", "rain_ab", "rain"]:
    r = H[name]
    xc[name] = [rise.corr(r.shift(k)) for k in lags]
fig, ax = plt.subplots(figsize=(8, 4))
for name, lab in [("rain_wi", "West Ilsley"), ("rain_ab", "Abingdon"), ("rain", "mean of both")]:
    ax.plot(lags, xc[name], label=lab)
ax.set_xlabel("hours after rain"); ax.set_ylabel("corr(rain, hourly level rise)")
ax.set_title("How long after rain does the brook rise?"); ax.legend(); ax.grid(alpha=.3)
fig.tight_layout(); fig.savefig(RES / "lag_xcorr.png", dpi=110)
out["xcorr_peak_lag_h"] = {k: int(lags[int(np.nanargmax(v))]) for k, v in xc.items()}
out["xcorr_peak"] = {k: round(float(np.nanmax(v)), 3) for k, v in xc.items()}

# ---- 2. storm events -------------------------------------------------------------------
wet = (rain > 0.2).astype(int)
# a storm = wet hours separated by < 12 dry hours
gap = wet.rolling(12, min_periods=1).max().shift(-11).fillna(0)
storm_id = (gap.diff() == 1).cumsum().where(gap == 1)
events = []
for sid, idx in storm_id.dropna().groupby(storm_id.dropna()).groups.items():
    t0, t1 = idx.min(), idx.max()
    r = rain[t0:t1]
    tot = r.sum()
    if tot < 8:
        continue
    base = lvl[t0 - pd.Timedelta("3h"):t0].mean()
    win = lvl[t0:t1 + pd.Timedelta("48h")]
    if win.isna().mean() > 0.2 or np.isnan(base):
        continue
    tp = win.idxmax()
    centroid = t0 + pd.Timedelta(hours=float((r * np.arange(len(r))).sum() / tot))
    events.append(dict(start=t0, rain_mm=tot, max_1h=r.max(), hours=len(r), base=base,
                       peak=win.max(), rise=win.max() - base,
                       lag_h=(tp - centroid) / pd.Timedelta("1h"),
                       month=t0.month))
ev = pd.DataFrame(events)
ev.to_csv(RES / "storm_events.csv", index=False)
ev_big = ev[ev.rise > 0.05]
out["n_events_8mm"] = int(len(ev))
out["lag_centroid_to_peak_h_median"] = round(float(ev_big.lag_h.median()), 1)
out["lag_centroid_to_peak_h_iqr"] = [round(float(x), 1) for x in ev_big.lag_h.quantile([.25, .75])]

fig, ax = plt.subplots(1, 2, figsize=(13, 5))
sc = ax[0].scatter(ev.rain_mm, ev.rise, c=ev.base, cmap="viridis", s=18, vmin=0.5, vmax=1.1)
plt.colorbar(sc, ax=ax[0], label="level before storm (m)")
ax[0].set_xlabel("storm rainfall (mm, mean of 2 gauges)"); ax[0].set_ylabel("peak rise above pre-storm level (m)")
ax[0].set_title("Same rain, bigger rise when the brook is already high")
ax[0].set_xlim(0, 80); ax[0].grid(alpha=.3)
ax[1].hist(ev_big.lag_h.clip(-5, 48), bins=40)
ax[1].set_xlabel("hours from rain centroid to peak"); ax[1].set_title("Response lag (storms with >5 cm rise)")
fig.tight_layout(); fig.savefig(RES / "storm_response.png", dpi=110)

# rise per mm, by wetness tercile
ev["per_mm"] = ev.rise / ev.rain_mm
ev["wet_class"] = pd.cut(ev.base, [0, 0.6, 0.8, 2], labels=["base<0.6m", "0.6-0.8m", "base>0.8m"])
out["rise_cm_per_10mm_by_base"] = (ev.groupby("wet_class", observed=True).per_mm.median() * 1000).round(1).to_dict()

# ---- 3 & 4: daily ------------------------------------------------------------------------
D = load_daily()
d = D.dropna(subset=["lmax", "lmin"])
gw = D["gw_betterton"].interpolate(limit=20)
ok = d.index.intersection(gw.dropna().index)
out["corr_dailymin_vs_gw"] = round(float(d.loc[ok, "lmin"].corr(gw[ok])), 3)
out["corr_dailymax_vs_gw"] = round(float(d.loc[ok, "lmax"].corr(gw[ok])), 3)

fig, ax = plt.subplots(figsize=(7, 5))
ax.scatter(gw[ok], d.loc[ok, "lmin"], s=2, alpha=.3, label="daily min")
ax.scatter(gw[ok], d.loc[ok, "lmax"], s=2, alpha=.3, c="r", label="daily max")
ax.set_xlabel("Betterton chalk groundwater (mAOD)"); ax.set_ylabel("Ginge Brook stage (m)")
ax.set_title(f"Base level follows groundwater (r = {out['corr_dailymin_vs_gw']})"); ax.legend(markerscale=5)
ax.axhline(1.02, color="orange", lw=.8); ax.axhline(1.32, color="red", lw=.8)
fig.tight_layout(); fig.savefig(RES / "level_vs_groundwater.png", dpi=110)

# antecedent windows: plain rain and rain minus reference ET
eff = (D["rain"] - D["et0"]).clip(lower=None)
wins = [1, 2, 3, 7, 14, 30, 60, 90, 120, 180, 270, 365]
rows = []
for w in wins:
    pr = D["rain"].rolling(w, min_periods=int(w * .8)).sum()
    pe = eff.rolling(w, min_periods=int(w * .8)).sum()
    rows.append(dict(window_days=w,
                     r_rain_vs_max=d["lmax"].corr(pr), r_rain_vs_min=d["lmin"].corr(pr),
                     r_effrain_vs_max=d["lmax"].corr(pe), r_effrain_vs_min=d["lmin"].corr(pe)))
aw = pd.DataFrame(rows).round(3)
aw.to_csv(RES / "antecedent_windows.csv", index=False)
out["antecedent_windows"] = aw.to_dict(orient="records")
fig, ax = plt.subplots(figsize=(8, 4))
for c, lab in [("r_rain_vs_max", "rain → daily max"), ("r_effrain_vs_max", "rain−ET → daily max"),
               ("r_effrain_vs_min", "rain−ET → daily min (base)")]:
    ax.plot(aw.window_days, aw[c], "o-", label=lab)
ax.set_xscale("log"); ax.set_xticks(wins); ax.set_xticklabels(wins)
ax.set_xlabel("rain summed over previous N days"); ax.set_ylabel("correlation with stage")
ax.set_title("The brook remembers months of rain, not days"); ax.legend(); ax.grid(alpha=.3)
fig.tight_layout(); fig.savefig(RES / "antecedent_windows.png", dpi=110)

(RES / "analysis.json").write_text(json.dumps(out, indent=2, default=str))
print(json.dumps(out, indent=2, default=str))
