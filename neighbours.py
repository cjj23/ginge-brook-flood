"""Test the "storms hit harder when groundwater is high" finding on two neighbouring
chalk streams that have real flow gauges (flat-V weirs), so no fitted rating is needed:

  Mill Brook at Blewbury (EA 2020TH, NRFA 39146, 2.0 km2)
  Letcombe Brook at Letcombe Bassett (EA 1761TH, NRFA 39061, 4.0 km2)

For every storm: peak level rise, peak flow rise, and the quickflow volume (flow above the
pre-storm flow over the next 48 h) as a share of the rain that fell on the catchment.
Grouped by Betterton chalk groundwater level, like the Ginge Brook analysis.
Also reads each weir's stage-flow relation to see how much level a unit of extra flow adds.
"""
import json
from pathlib import Path

import matplotlib
import numpy as np
import pandas as pd

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

from common import load_hourly  # noqa: E402
from fetch_data import get_csv  # noqa: E402

ROOT = Path(__file__).parent
DATA, RES = ROOT / "data", ROOT / "results"
STATIONS = {
    "blewbury": dict(name="Mill Brook at Blewbury", area_km2=2.0,
                     flow="41e8d62c-acc8-43a2-96ab-d9c90422df69-flow-i-900-m3s-qualified",
                     level="41e8d62c-acc8-43a2-96ab-d9c90422df69-level-i-900-m-qualified"),
    "letcombe": dict(name="Letcombe Brook at Letcombe Bassett", area_km2=4.0,
                     flow="94374942-acad-4197-87d8-ab4315077b08-flow-i-900-m3s-qualified",
                     level="94374942-acad-4197-87d8-ab4315077b08-level-i-900-m-qualified"),
}
GW_BANDS = [0, 103, 105.5, 120]
GW_LABELS = ["low (<103 m)", "mid", "high (>105.5 m)"]


def hourly_series(key, kind, measure):
    out = DATA / f"{key}_{kind}_hourly.csv"
    if out.exists():
        s = pd.read_csv(out, index_col=0, parse_dates=True)["value"]
        return s
    parts = []
    for y in range(2007, 2027):
        df = get_csv(measure, f"{y}-01-01", f"{y + 1}-01-01")
        print(key, kind, y, len(df), flush=True)
        parts.append(df)
    df = pd.concat(parts)
    df["dateTime"] = pd.to_datetime(df["dateTime"], utc=True)
    df = df[df["quality"].fillna("") != "Rejected"]
    s = df.set_index("dateTime")["value"].astype(float).sort_index()
    s = s[~s.index.duplicated()].resample("1h").mean()
    s.index = s.index.tz_convert(None)
    s.rename("value").to_csv(out)
    return s


def storms(rain):
    wet = (rain > 0.2).astype(int)
    gap = wet.rolling(12, min_periods=1).max().shift(-11).fillna(0)
    sid = (gap.diff() == 1).cumsum().where(gap == 1)
    for _, idx in sid.dropna().groupby(sid.dropna()).groups.items():
        t0, t1 = idx.min(), idx.max()
        r = rain[t0:t1]
        if r.sum() >= 8:
            yield t0, t1, float(r.sum())


def main():
    H = load_hourly()
    rain = H["rain"]
    gw = pd.read_csv(DATA / "gw_betterton_daily.csv", index_col=0, parse_dates=True)["value"]
    gw.index = gw.index.tz_convert(None)
    gw = gw.interpolate(limit=30)
    result = {}
    fig, axes = plt.subplots(1, 3, figsize=(16, 4.6))
    for key, st in STATIONS.items():
        q = hourly_series(key, "flow", st["flow"])
        h = hourly_series(key, "level", st["level"])
        rows = []
        for t0, t1, P in storms(rain):
            qb = q[t0 - pd.Timedelta("3h"):t0].mean()
            hb = h[t0 - pd.Timedelta("3h"):t0].mean()
            qw = q[t0:t1 + pd.Timedelta("48h")]
            hw = h[t0:t1 + pd.Timedelta("48h")]
            if np.isnan(qb) or np.isnan(hb) or qw.isna().mean() > .2 or hw.isna().mean() > .2:
                continue
            quick_m3 = float(np.clip(qw - qb, 0, None).sum() * 3600)          # hourly m3/s -> m3
            rain_m3 = P / 1000 * st["area_km2"] * 1e6
            rows.append(dict(t0=t0, P=P, q_base=qb, gw=gw.asof(t0.normalize()),
                             dq_peak=float(qw.max() - qb), dh_peak=float(hw.max() - hb),
                             quick_pct=100 * quick_m3 / rain_m3))
        ev = pd.DataFrame(rows).dropna(subset=["gw"])
        ev["band"] = pd.cut(ev.gw, GW_BANDS, labels=GW_LABELS)
        g = ev.groupby("band", observed=True)
        tab = pd.DataFrame({
            "storms": g.size(),
            "base_flow_l_s": g.q_base.median() * 1000,
            "level_rise_cm_per_10mm": g.apply(lambda x: np.median(x.dh_peak / x.P) * 1000, include_groups=False),
            "peak_flow_rise_l_s_per_10mm": g.apply(lambda x: np.median(x.dq_peak / x.P) * 1e4, include_groups=False),
            "quickflow_pct_of_rain": g.quick_pct.median(),
        }).round(2)
        lo, hi = tab.iloc[0], tab.iloc[-1]
        # how much level does extra flow add, low vs high flows? (from the weir's own rating)
        pair = pd.DataFrame({"q": q, "h": h}).dropna()
        pair = pair[pair.q > 0]
        bins = np.quantile(pair.q, [0.05, 0.25, 0.5, 0.75, 0.95, 0.995])
        slope = []
        for a_, b_ in zip(bins[:-1], bins[1:]):
            m = pair[(pair.q >= a_) & (pair.q < b_)]
            slope.append(np.polyfit(m.q, m.h, 1)[0] / 1000 * 100)     # cm per l/s
        result[key] = {
            "name": st["name"], "table": tab.reset_index().to_dict(orient="records"),
            "ratio_high_vs_low": {
                "level_rise": round(float(hi.level_rise_cm_per_10mm / lo.level_rise_cm_per_10mm), 2),
                "peak_flow_rise": round(float(hi.peak_flow_rise_l_s_per_10mm / lo.peak_flow_rise_l_s_per_10mm), 2),
                "quickflow_share": round(float(hi.quickflow_pct_of_rain / lo.quickflow_pct_of_rain), 2)},
            "level_cm_added_per_l_s": {"low_flows": round(float(slope[0]), 3), "high_flows": round(float(slope[-1]), 3)},
        }
        print(f"\n{st['name']}\n{tab.to_string()}\nhigh/low ratios {result[key]['ratio_high_vs_low']}\n"
              f"cm of level per extra l/s: low flows {slope[0]:.3f}, high flows {slope[-1]:.3f}")
        for ax_, col, lab in zip(axes, ["level_rise_cm_per_10mm", "peak_flow_rise_l_s_per_10mm", "quickflow_pct_of_rain"],
                                 ["level rise (cm per 10 mm rain)", "peak flow rise (l/s per 10 mm rain)",
                                  "quick runoff (% of the rain)"]):
            ax_.plot(range(len(tab)), tab[col] / tab[col].iloc[0], "o-", label=st["name"])
            ax_.set_title(lab + "\nrelative to low groundwater"); ax_.set_xticks(range(len(tab)))
            ax_.set_xticklabels(["low GW", "mid GW", "high GW"]); ax_.grid(alpha=.3)
    for ax_ in axes:
        ax_.axhline(1, color="gray", lw=.8)
    axes[0].legend(fontsize=8)
    fig.tight_layout(); fig.savefig(RES / "neighbours_check.png", dpi=110)
    (RES / "neighbours_check.json").write_text(json.dumps(result, indent=1, default=str))


if __name__ == "__main__":
    main()
