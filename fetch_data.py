"""Download historic EA hydrology data for the Ginge Brook study.

Writes hourly CSVs into data/:
  level_steventon_hourly.csv       Ginge Brook stage at Steventon (1796TH), m
  rain_<name>_hourly.csv           tipping-bucket rainfall, mm/h
  gw_<name>_daily.csv              chalk groundwater level, mAOD
  era5_daily.csv                   ERA5 precip + FAO-56 reference ET at catchment centre
  stage_scale.json                 EA's typical range / highest recorded for the gauge
"""
import io
import json
import sys
import time
from datetime import date
from pathlib import Path

import pandas as pd
import requests

DATA = Path(__file__).parent / "data"
DATA.mkdir(exist_ok=True)
HYD = "https://environment.data.gov.uk/hydrology/id/measures"

SERIES = {
    # name: (measure id, start year, kind)
    "level_steventon": ("f138aa07-8c41-4254-89b0-0f2f0950ded3-level-i-900-m-qualified", 2006, "level"),
    "rain_west_ilsley": ("6d7fdbb7-fd33-44fe-a747-f89768f7b64b-rainfall-t-900-mm-qualified", 2006, "rain"),
    "rain_abingdon": ("fe3efb87-062c-4880-9dc3-7dd8f335a6d1-rainfall-t-900-mm-qualified", 2006, "rain"),
}
GROUNDWATER = {
    "gw_betterton": "c9ba1419-fc8d-4916-bb77-ac2fd09434b9-gw-logged-i-subdaily-mAOD-qualified",
    "gw_knollend_chalk": "d1ebecd9-1b92-43da-9b8e-997cd54d02a5_SU48_68B-gw-logged-i-subdaily-mAOD-qualified",
}
GROUNDWATER_DIPPED = {
    "gw_betterton": "c9ba1419-fc8d-4916-bb77-ac2fd09434b9-gw-dipped-i-mAOD-qualified",
    "gw_knollend_chalk": "d1ebecd9-1b92-43da-9b8e-997cd54d02a5_SU48_68B-gw-dipped-i-mAOD-qualified",
}


def get_csv(measure, start, end, limit=200000):
    url = f"{HYD}/{measure}/readings.csv"
    params = {"mineq-date": start, "max-date": end, "_limit": limit}
    for attempt in range(4):
        try:
            r = requests.get(url, params=params, timeout=180)
            r.raise_for_status()
            if not r.text.strip():
                return pd.DataFrame(columns=["dateTime", "value", "quality"])
            df = pd.read_csv(io.StringIO(r.text), usecols=["dateTime", "value", "quality"])
            return df
        except Exception as e:  # noqa: BLE001
            print(f"  retry {attempt + 1}: {e}", file=sys.stderr)
            time.sleep(5 * (attempt + 1))
    raise RuntimeError(f"failed {measure} {start}")


def fetch_15min(name, measure, start_year, kind):
    out = DATA / f"{name}_hourly.csv"
    if out.exists():
        print(f"{name}: cached")
        return
    parts = []
    this_year = date.today().year
    for y in range(start_year, this_year + 1):
        df = get_csv(measure, f"{y}-01-01", f"{y + 1}-01-01")
        print(f"{name} {y}: {len(df)} rows", flush=True)
        parts.append(df)
    df = pd.concat(parts)
    df["dateTime"] = pd.to_datetime(df["dateTime"], utc=True)
    df = df[df["quality"].fillna("") != "Rejected"]
    s = df.set_index("dateTime")["value"].astype(float).sort_index()
    s = s[~s.index.duplicated()]
    if kind == "rain":
        # hourly totals; an hour with fewer than 4 readings is left NaN
        cnt = s.resample("1h").count()
        hourly = s.resample("1h").sum().where(cnt >= 4)
    else:
        hourly = s.resample("1h").mean()
    hourly.rename("value").to_csv(out)
    print(f"{name}: wrote {len(hourly)} hours")


# real-time feed (same gauges, same datum) to fill the newest hours if the archive lags
FM = "https://environment.data.gov.uk/flood-monitoring/id/measures"
FM_IDS = {
    "level_steventon": "1796TH-level-stage-i-15_min-mASD",
    "rain_west_ilsley": "265038TP-rainfall-tipping_bucket_raingauge-t-15_min-mm",
    "rain_abingdon": "261021TP-rainfall-tipping_bucket_raingauge-t-15_min-mm",
}


def fm_readings(name, since):
    r = requests.get(f"{FM}/{FM_IDS[name]}/readings", timeout=60,
                     params={"since": since.strftime("%Y-%m-%dT%H:%M:%SZ"), "_sorted": "", "_limit": 10000})
    r.raise_for_status()
    items = r.json().get("items", [])
    if not items:
        return pd.Series(dtype=float)
    s = pd.Series({pd.Timestamp(i["dateTime"]): float(i["value"]) for i in items if "value" in i})
    return s.sort_index()


def update_recent():
    """Top up the hourly archives with the latest readings (for live forecasting)."""
    era = DATA / "era5_daily.csv"
    if not era.exists() or pd.read_csv(era)["date"].max() < (date.today() - pd.Timedelta("7D")).isoformat():
        era.unlink(missing_ok=True)
        fetch_era5()
    for name, (measure, _, kind) in SERIES.items():
        out = DATA / f"{name}_hourly.csv"
        old = pd.read_csv(out, index_col=0, parse_dates=True)["value"]
        start = old.index.max() - pd.Timedelta("2D")
        parts = []
        try:
            df = get_csv(measure, start.date().isoformat(), (date.today() + pd.Timedelta("1D")).isoformat())
            if not df.empty:
                df["dateTime"] = pd.to_datetime(df["dateTime"], utc=True)
                df = df[df["quality"].fillna("") != "Rejected"]
                parts.append(df.set_index("dateTime")["value"].astype(float))
        except Exception as e:  # noqa: BLE001
            print(f"{name}: archive API failed ({e}); trying real-time feed")
        try:
            parts.append(fm_readings(name, max(start, pd.Timestamp.now(tz="UTC") - pd.Timedelta("25D"))))
        except Exception as e:  # noqa: BLE001
            print(f"{name}: real-time feed failed ({e})")
        parts = [p for p in parts if len(p)]
        if not parts:
            continue
        s = parts[0]
        for p in parts[1:]:
            s = s.combine_first(p)       # archive values win, real-time fills the newest hours
        s = s.sort_index()
        s = s[~s.index.duplicated()]
        if kind == "rain":
            cnt = s.resample("1h").count()
            new = s.resample("1h").sum().where(cnt >= 4)
        else:
            new = s.resample("1h").mean()
        merged = pd.concat([old[old.index < new.index.min()], new])
        merged.rename("value").to_csv(out)
        print(f"{name}: archive now to {merged.index.max()}")


def fetch_groundwater():
    for name, measure in GROUNDWATER.items():
        out = DATA / f"{name}_daily.csv"
        if out.exists():
            continue
        parts = [get_csv(measure, "1990-01-01", "2030-01-01", 500000)]
        parts.append(get_csv(GROUNDWATER_DIPPED[name], "1970-01-01", "2030-01-01", 100000))
        df = pd.concat(parts)
        df["dateTime"] = pd.to_datetime(df["dateTime"], utc=True, format="mixed")
        s = df.set_index("dateTime")["value"].astype(float).sort_index()
        daily = s.resample("1D").mean()
        daily.rename("value").to_csv(out)
        print(f"{name}: {daily.notna().sum()} days")


def fetch_era5():
    out = DATA / "era5_daily.csv"
    if out.exists():
        return
    # centre of the chalk part of the catchment (around East/West Ginge)
    r = requests.get(
        "https://archive-api.open-meteo.com/v1/archive",
        params={
            "latitude": 51.575, "longitude": -1.36,
            "start_date": "2006-01-01", "end_date": date.today().isoformat(),
            "daily": "precipitation_sum,et0_fao_evapotranspiration,temperature_2m_mean,snowfall_sum",
            "timezone": "UTC",
        },
        timeout=120,
    )
    r.raise_for_status()
    d = r.json()["daily"]
    pd.DataFrame(d).rename(columns={"time": "date"}).to_csv(out, index=False)
    print("era5: ok")


def fetch_stage_scale():
    out = DATA / "stage_scale.json"
    r = requests.get("https://environment.data.gov.uk/flood-monitoring/id/stations/1796TH/stageScale", timeout=60)
    out.write_text(r.text)


if __name__ == "__main__":
    if "--update" in sys.argv:
        update_recent()
        sys.exit()
    fetch_stage_scale()
    fetch_era5()
    fetch_groundwater()
    for name, (measure, start, kind) in SERIES.items():
        fetch_15min(name, measure, start, kind)
