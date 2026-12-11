"""How unusual is this season? Rainfall, groundwater and brook level against other years.

  ./venv/bin/python season.py [YYYY-MM-DD]     # as-of date, default 2026-12-10

Writes results/season_context.json, used by the 'How it works' page. Rainfall against the
1991-2020 normal uses ERA5 for the catchment (Open-Meteo archive, back to 1980); totals from the
two local rain gauges are compared with 2008 onwards, the years they cover.
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import requests

from common import load_daily

ROOT = Path(__file__).parent
DATA, RES = ROOT / "data", ROOT / "results"


def era5_long(asof):
    f = DATA / "era5_daily_1980.csv"
    if f.exists():
        E = pd.read_csv(f, index_col=0, parse_dates=True)
        if E.index.max() >= asof:
            return E
    j = requests.get("https://archive-api.open-meteo.com/v1/archive", params={
        "latitude": 51.575, "longitude": -1.36, "start_date": "1980-01-01", "end_date": asof.date().isoformat(),
        "daily": "precipitation_sum,et0_fao_evapotranspiration", "timezone": "Europe/London"}, timeout=120).json()["daily"]
    E = pd.DataFrame({"rain": j["precipitation_sum"], "et0": j["et0_fao_evapotranspiration"]}, index=pd.to_datetime(j["time"]))
    E.to_csv(f)
    return E


def window_total(s, end, months):
    start = (end.to_period("M") - months + 1).to_timestamp()
    x = s[start:end]
    return float(x.sum()) if x.notna().mean() > .9 else np.nan


def main(asof):
    D = load_daily()
    E = era5_long(asof)
    last_month = (asof.to_period("M") - 1)                       # last complete month
    end = last_month.to_timestamp(how="end").normalize()
    out = {"as_of": asof.date().isoformat(), "last_complete_month": str(last_month)}

    # monthly rain for the last 12 complete months, ERA5 against its 1991-2020 normal
    M = E["rain"].resample("MS").sum()
    clim = M[(M.index.year >= 1991) & (M.index.year <= 2020)].groupby(M.index[(M.index.year >= 1991) & (M.index.year <= 2020)].month).mean()
    out["monthly"] = [{"month": t.strftime("%b %Y"), "rain_mm": round(float(M[t]), 0),
                       "pct_normal": round(float(100 * M[t] / clim[t.month]))}
                      for t in pd.date_range(end=last_month.to_timestamp(), periods=12, freq="MS")]

    # 3-, 6- and 12-month totals ending with the last complete month
    windows = {}
    for months in (3, 6, 12):
        ends = [end.replace(year=y) for y in range(1981, end.year + 1)]
        era = pd.Series({e.year: window_total(E["rain"], e, months) for e in ends})
        eff = pd.Series({e.year: window_total(E["rain"] - E["et0"], e, months) for e in ends})
        gau = pd.Series({e.year: window_total(D["rain"], e, months) for e in ends if e.year >= 2008})
        y = end.year
        windows[f"{months}mo"] = {
            "era5_mm": round(era[y]), "era5_pct_normal": round(100 * era[y] / era.loc[1991:2020].mean()),
            "era5_rank_driest": int((era.dropna() < era[y]).sum() + 1), "era5_years": int(era.notna().sum()),
            "gauge_mm": round(gau[y]), "gauge_pct_avg": round(100 * gau[y] / gau.drop(y).mean()),
            "gauge_rank_driest": int((gau.dropna() < gau[y]).sum() + 1), "gauge_years": int(gau.notna().sum()),
            "effective_mm": round(eff[y]), "effective_normal_mm": round(eff.loc[1991:2020].mean()),
            "effective_rank_driest": int((eff.dropna() < eff[y]).sum() + 1),
        }
    out["windows"] = windows

    # brook daily low and groundwater over the 10 days to the as-of date, every year
    lv, gw = {}, {}
    for y in range(2007, asof.year + 1):
        t1 = asof.replace(year=y)
        t0 = t1 - pd.Timedelta(days=9)
        lv[y] = D["lmin"][t0:t1].mean()
        gw[y] = D["gw_betterton"][t0:t1].mean()
    lv, gw = pd.Series(lv).dropna(), pd.Series(gw).dropna()
    y = asof.year
    out["level"] = {"m": round(float(lv[y]), 3), "rank_lowest": int((lv < lv[y]).sum() + 1), "years": len(lv),
                    "next_lowest": [{"year": int(k), "m": round(float(v), 3)} for k, v in lv.drop(y).nsmallest(2).items()],
                    "average_m": round(float(lv.drop(y).mean()), 2)}
    out["groundwater"] = {"maod": round(float(gw[y]), 2), "rank_lowest": int((gw < gw[y]).sum() + 1), "years": len(gw)}
    (RES / "season_context.json").write_text(json.dumps(out, indent=1))
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main(pd.Timestamp(sys.argv[1] if len(sys.argv) > 1 else "2026-12-10"))
