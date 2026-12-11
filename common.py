"""Shared loading and cleaning of the downloaded series."""
from pathlib import Path

import numpy as np
import pandas as pd

DATA = Path(__file__).parent / "data"

# Gauge work / sensor faults spotted by eye (level swings with no rain)
BAD_LEVEL = [("2025-07-26", "2025-08-11 23:59")]

THRESH_ALERT = 1.02      # top of normal range: low-lying land, flood alerts
THRESH_PROPERTY = 1.32   # EA: property flooding possible above this level
RECORD = 1.674           # 24 Nov 2024


def _read(name):
    s = pd.read_csv(DATA / name, index_col=0, parse_dates=True)["value"]
    s.index = s.index.tz_convert(None) if s.index.tz is not None else s.index
    return s


def load_hourly():
    lvl = _read("level_steventon_hourly.csv")
    lvl = lvl.where((lvl > 0.38) & (lvl < 1.9))
    for a, b in BAD_LEVEL:
        lvl[a:b] = np.nan
    wi = _read("rain_west_ilsley_hourly.csv")
    ab = _read("rain_abingdon_hourly.csv")
    # implausible single-hour dumps (accumulated tips released at once)
    wi = wi.where(wi < 60)
    ab = ab.where(ab < 60)
    df = pd.DataFrame({"level": lvl, "rain_wi": wi, "rain_ab": ab})
    # catchment rain: mean of the two gauges, falling back to whichever is working
    df["rain"] = df[["rain_wi", "rain_ab"]].mean(axis=1, skipna=True)
    df.loc[df[["rain_wi", "rain_ab"]].isna().all(axis=1), "rain"] = np.nan
    return df


def load_daily():
    H = load_hourly()
    D = pd.DataFrame({
        "lmax": H["level"].resample("1D").max(),
        "lmin": H["level"].resample("1D").min(),
        "lmean": H["level"].resample("1D").mean(),
        "rain": H["rain"].resample("1D").sum(min_count=20),
        "rain_wi": H["rain_wi"].resample("1D").sum(min_count=20),
        "rain_ab": H["rain_ab"].resample("1D").sum(min_count=20),
        "rain_maxh": H["rain"].resample("1D").max(),
    })
    nlev = H["level"].resample("1D").count()
    D.loc[nlev < 18, ["lmax", "lmin", "lmean"]] = np.nan
    era = pd.read_csv(DATA / "era5_daily.csv", index_col=0, parse_dates=True)
    D = D.join(era.rename(columns={"precipitation_sum": "era5_rain", "et0_fao_evapotranspiration": "et0",
                                   "temperature_2m_mean": "t2m"}), how="left")
    # fill gauge gaps with ERA5 so the water balance never breaks
    D["rain_filled"] = D["rain"].fillna(D["era5_rain"])
    gw = _read("gw_betterton_daily.csv")
    D["gw_betterton"] = gw.reindex(D.index)
    return D
