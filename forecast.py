"""14-day probabilistic forecast of Ginge Brook daily max stage at Steventon.

  ./venv/bin/python forecast.py            # tops up gauge data, then forecasts
  ./venv/bin/python forecast.py --no-update

1. top up the EA level + rain archives to now
2. run the operational GR6J model through yesterday (last complete day)
3. correct it to what the brook is actually doing: the model's error over the last 3 days and
   today's readings so far, with gains fitted on 2006-18 for low and higher flow (hindcast.py)
4. drive it forward with 82 rainfall scenarios: ECMWF ENS (51) + NOAA GEFS (31), via Open-Meteo
5. add the model's own error (from the 2019-26 replay) so the spread is honest
Outputs: results/forecast.png, results/forecast.csv
"""
import json
import sys
from datetime import date, timedelta
from pathlib import Path

import matplotlib
import numpy as np
import pandas as pd
import requests

matplotlib.use("Agg")
import matplotlib.dates as mdates  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402

import hydromodel as hm  # noqa: E402
from common import RECORD, THRESH_ALERT, THRESH_PROPERTY, load_daily, load_hourly  # noqa: E402
from hindcast import LEAD, error_correction, error_features, low_flow, today_so_far  # noqa: E402

ROOT = Path(__file__).parent
RES = ROOT / "results"
LAT, LON = 51.575, -1.36          # middle of the catchment (Ginge / the Hendreds)
RNG = np.random.default_rng(0)


def open_meteo():
    det = requests.get("https://api.open-meteo.com/v1/forecast", timeout=60, params={
        "latitude": LAT, "longitude": LON, "timezone": "UTC", "past_days": 60, "forecast_days": 16,
        "daily": "precipitation_sum,et0_fao_evapotranspiration"}).json()["daily"]
    det = pd.DataFrame(det).set_index("time")
    det.index = pd.to_datetime(det.index)
    ens = requests.get("https://ensemble-api.open-meteo.com/v1/ensemble", timeout=60, params={
        "latitude": LAT, "longitude": LON, "timezone": "UTC", "forecast_days": 16,
        "daily": "precipitation_sum", "models": "ecmwf_ifs025,gfs05"}).json()["daily"]
    ens = pd.DataFrame(ens).set_index("time")
    ens.index = pd.to_datetime(ens.index)
    return det, ens


def make_forecast(update=True):
    """Everything the chart, CSV and website need, as one dict."""
    if update:
        try:
            import fetch_data
            fetch_data.update_recent()
        except Exception as e:  # noqa: BLE001 - forecast from what we have rather than not at all
            print(f"WARNING: data top-up failed, using cached data: {e}")

    pj = json.loads((RES / "params.json").read_text())
    params = np.array([pj["operational"]["params"][n] for n in hm.NAMES])
    det, ens = open_meteo()

    H = load_hourly()
    D = load_daily()["2006-01-01":]
    today = pd.Timestamp(date.today())
    origin = today - timedelta(days=1)                       # last complete day
    D = D[:origin]
    D["et0"] = D["et0"].fillna(det["et0_fao_evapotranspiration"]).fillna(D["et0"].mean())
    D["rain_filled"] = D["rain_filled"].fillna(det["precipitation_sum"]).fillna(0.0)
    P = D["rain_filled"].to_numpy(float)
    E = D["et0"].to_numpy(float)
    obs = D["lmax"].to_numpy(float)

    sim, *_ = hm.run(params, P, E)
    # today's highest reading so far, and the hour it runs to
    lvl = H["level"]
    latest_t = lvl.last_valid_index()
    today_obs = lvl[today:]
    today_max = float(today_obs.max()) if today_obs.notna().any() else np.nan
    use_now = not np.isnan(today_max)
    now_hist = today_so_far(lvl, D.index, sim, latest_t.hour) if use_now else None
    _, gains, model_rmse = error_correction(sim, obs, D.index, now_err=now_hist)
    W = gains["low" if low_flow(obs, D.index)[-1] else "high"]
    x0 = error_features(sim, obs, D.index)[-1]

    fdays = pd.date_range(today, periods=LEAD, freq="D")
    E_f = det["et0_fao_evapotranspiration"].reindex(fdays).fillna(D["et0"][-30:].mean()).to_numpy()
    members = [c for c in ens.columns if c.startswith("precipitation_sum")]
    R = ens.reindex(fdays)[members]
    R = R.loc[:, R.notna().sum() >= LEAD - 1].fillna(0.0)     # ECMWF ends at day 15
    runs, corrs = [], []
    for c in R.columns:
        h, *_ = hm.run(params, np.concatenate([P, R[c].to_numpy()]), np.concatenate([E, E_f]))
        x = np.append(x0, today_max - h[-LEAD]) if use_now else x0
        corr = np.zeros(LEAD) if np.isnan(x).any() else W @ x
        runs.append(h[-LEAD:] + corr)
        corrs.append(corr)
    runs, corrs = np.array(runs), np.array(corrs)
    # weather spread x model error: 25 error draws per rain scenario
    draws = (runs[:, None, :] + RNG.normal(0, 1, (runs.shape[0], 25, LEAD)) * model_rmse).reshape(-1, LEAD)
    # today's peak can't be lower than what the gauge has already shown today
    if use_now:
        draws[:, 0] = np.maximum(draws[:, 0], today_max)

    q = np.percentile(draws, [10, 25, 50, 75, 90], axis=0)
    days = pd.DataFrame({
        "date": fdays, "p10": q[0], "p25": q[1], "median": q[2], "p75": q[3], "p90": q[4],
        "prob_above_1.02m": (draws > THRESH_ALERT).mean(axis=0),
        "prob_above_1.32m": (draws > THRESH_PROPERTY).mean(axis=0),
        "rain_p10_mm": R.quantile(0.1, axis=1).to_numpy(),
        "rain_median_mm": R.median(axis=1).to_numpy(), "rain_p90_mm": R.quantile(0.9, axis=1).to_numpy(),
    })
    return {
        "issued_utc": pd.Timestamp.now(tz="UTC"), "today": today, "origin": origin,
        "latest_time_utc": latest_t, "latest_level": float(lvl[latest_t]), "today_max": today_max,
        "correction_m": float(np.median(corrs[:, 0])), "correction_by_day_m": np.median(corrs, axis=0),
        "days": days, "n_rain_scenarios": int(R.shape[1]),
        "hourly": lvl[today - timedelta(days=30):],
        "rain_daily_obs": H["rain"].resample("1D").sum(min_count=20)[today - timedelta(days=30):origin],
        "level_daily_obs": lvl.resample("1D").max()[today - timedelta(days=30):origin],
    }


def write_csv(f, path):
    f["days"].assign(date=f["days"]["date"].dt.date).round(3).to_csv(path, index=False)


def plot_png(f, path, past_days=30):
    days, today = f["days"], f["today"]
    q = days[["p10", "p25", "median", "p75", "p90"]].to_numpy().T
    past = f["hourly"][today - timedelta(days=past_days):]
    fig, (ax, axr) = plt.subplots(2, 1, figsize=(12, 7.5), sharex=True, gridspec_kw={"height_ratios": [3, 1]})
    ax.plot(past.index, past, color="k", lw=1, label="observed (hourly)")
    x = days["date"] + timedelta(hours=12)
    ax.fill_between(x, q[0], q[4], color="tab:blue", alpha=.18, label="80% range")
    ax.fill_between(x, q[1], q[3], color="tab:blue", alpha=.35, label="50% range")
    ax.plot(x, q[2], color="tab:blue", lw=2, marker="o", ms=3, label="median forecast (daily max)")
    ax.axvline(today, color="gray", ls=":")
    top = max(1.4, float(np.nanmax(q[4])) + 0.05, float(past.max()) + 0.05)
    ax.set_ylim(0.35, top)
    for y, col, lab in [(THRESH_ALERT, "orange", "1.02 m  low-lying land / flood alert"),
                        (THRESH_PROPERTY, "red", "1.32 m  property flooding possible"),
                        (RECORD, "darkred", "1.67 m  record (Nov 2024)")]:
        if y < top:
            ax.axhline(y, color=col, ls="--", lw=1)
            ax.text(x.iloc[-1], y + 0.01, lab, color=col, fontsize=8, ha="right")
    ax.set_ylabel("Ginge Brook at Steventon (m)")
    ax.set_title(f"Ginge Brook {len(days)}-day forecast, issued {today:%a %d %b %Y}   "
                 f"(peak chance >1.02 m: {days['prob_above_1.02m'].max():.0%}, "
                 f">1.32 m: {days['prob_above_1.32m'].max():.0%})")
    ax.legend(loc="center left", fontsize=8)
    ax.grid(alpha=.3)
    rain_obs = f["rain_daily_obs"][today - timedelta(days=past_days):]
    axr.bar(rain_obs.index + timedelta(hours=12), rain_obs, width=0.8, color="k", alpha=.6, label="observed (gauges)")
    axr.bar(x, days["rain_p90_mm"], width=0.8, color="tab:blue", alpha=.3, label="forecast 90th pct")
    axr.bar(x, days["rain_median_mm"], width=0.8, color="tab:blue", label="forecast median")
    axr.set_ylabel("rain mm/day"); axr.legend(fontsize=8, loc="upper left")
    axr.xaxis.set_major_formatter(mdates.DateFormatter("%d %b"))
    fig.tight_layout(); fig.savefig(path, dpi=110)
    plt.close(fig)


def main():
    f = make_forecast(update="--no-update" not in sys.argv)
    write_csv(f, RES / "forecast.csv")
    plot_png(f, RES / "forecast.png")
    print(f"origin {f['origin'].date()}  latest {f['latest_level']:.3f} m at {f['latest_time_utc']}  "
          f"model correction {f['correction_m']:+.3f} m")
    print(f["days"].round(3).to_string(index=False))


if __name__ == "__main__":
    main()
