"""How good would 1-14 day forecasts have been? Replay the validation period (2019-now).

From every day t, forecast the next 14 days' daily max stage under four rain
assumptions and score them against what actually happened:

  perfect   - the rain that actually fell (best case: a flawless weather forecast)
  esp       - Ensemble Streamflow Prediction: the rain from the same dates in every
              other year (worst case: no weather forecast at all, just climate)
  dry       - no rain at all
  persist   - no model: tomorrow = today

Every model forecast is corrected with the model's error over the last 3 days, decaying
with lead time (k_L fitted on the calibration years). This "data assimilation" is what
lets a forecast start from what the brook is actually doing today.
"""
import json
from pathlib import Path

import matplotlib
import numpy as np
import pandas as pd

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

import hydromodel as hm  # noqa: E402
from common import THRESH_ALERT, THRESH_PROPERTY, load_daily  # noqa: E402

RES = Path(__file__).parent / "results"
LEAD = 14
VAL0 = pd.Timestamp("2019-01-01")
CAL1 = pd.Timestamp("2018-12-31")


def load():
    D = load_daily()["2006-01-01":]
    P = D["rain_filled"].to_numpy(float)
    E = D["et0"].fillna(D["et0"].mean()).to_numpy(float)
    obs = D["lmax"].to_numpy(float)
    pj = json.loads((RES / "params.json").read_text())
    params = np.array([pj[pj["best"]]["params"][n] for n in hm.NAMES])
    return D, P, E, obs, params, pj["best"]


def error_gains(sim, obs, idx):
    """k_L = regression of future error on current (3-day mean) error, calibration years only."""
    err = pd.Series(obs - sim, idx)
    e3 = err.rolling(3, min_periods=2).mean()
    cal = idx <= CAL1
    k = []
    for L in range(1, LEAD + 1):
        x, y = e3[cal].to_numpy(), err.shift(-L)[cal].to_numpy()
        m = ~np.isnan(x) & ~np.isnan(y)
        k.append(float(np.sum(x[m] * y[m]) / np.sum(x[m] ** 2)))
    return np.array(k), e3.to_numpy()


def forecast_from(t, rain_future, P, E, params):
    """Run the model to t+LEAD with rain_future replacing days t+1..t+LEAD."""
    P2 = P[: t + LEAD + 1].copy()
    P2[t + 1: t + LEAD + 1] = rain_future
    h, *_ = hm.run(params, P2, E[: t + LEAD + 1])
    return h[t + 1: t + LEAD + 1]


def main():
    D, P, E, obs, params, best = load()
    idx = D.index
    sim, *_ = hm.run(params, P, E)
    k, e3 = error_gains(sim, obs, idx)

    doy = idx.dayofyear.to_numpy()
    years = idx.year.to_numpy()
    origins = [t for t in range(len(idx) - LEAD) if idx[t] >= VAL0 and not np.isnan(obs[t])]
    rec = {s: np.full((len(origins), LEAD), np.nan) for s in ["perfect", "esp", "dry", "persist", "perfect_noDA"]}
    esp_p_alert = np.full((len(origins), LEAD), np.nan)
    esp_p_prop = np.full((len(origins), LEAD), np.nan)
    truth = np.full((len(origins), LEAD), np.nan)
    # analogue start days for ESP: same day-of-year in other years with rain data
    start_by_year = {}
    for y in np.unique(years):
        start_by_year[y] = {d: i for i, d in zip(np.where(years == y)[0], doy[years == y])}

    corr = np.nan_to_num(e3)
    for n, t in enumerate(origins):
        truth[n] = obs[t + 1: t + LEAD + 1]
        c = corr[t] * k
        fp = forecast_from(t, P[t + 1: t + LEAD + 1], P, E, params)
        rec["perfect_noDA"][n] = fp
        rec["perfect"][n] = fp + c
        rec["dry"][n] = forecast_from(t, np.zeros(LEAD), P, E, params) + c
        rec["persist"][n] = obs[t]
        members = []
        for y, m in start_by_year.items():
            if y == years[t] or (doy[t] + 1) not in m:
                continue
            i0 = m[doy[t] + 1]
            if i0 + LEAD > len(P):
                continue
            members.append(forecast_from(t, P[i0: i0 + LEAD], P, E, params) + c)
        members = np.array(members)
        rec["esp"][n] = np.median(members, axis=0)
        esp_p_alert[n] = (members > THRESH_ALERT).mean(axis=0)
        esp_p_prop[n] = (members > THRESH_PROPERTY).mean(axis=0)

    # ---- scores by lead time -----------------------------------------------------------
    scores = {}
    for s, f in rec.items():
        m = ~np.isnan(truth)
        rm = [float(np.sqrt(np.nanmean((f[:, L] - truth[:, L]) ** 2))) for L in range(LEAD)]
        # alert-level detection
        hit = [];  far = []
        for L in range(LEAD):
            o = truth[:, L] > THRESH_ALERT
            p = f[:, L] > THRESH_ALERT
            ok = ~np.isnan(truth[:, L])
            h_ = (o & p & ok).sum(); mi = (o & ~p & ok).sum(); fa = (~o & p & ok).sum()
            hit.append(float(h_ / max(h_ + mi, 1)))
            far.append(float(fa / max(h_ + fa, 1)))
        scores[s] = {"rmse_m": [round(x, 3) for x in rm], "alert_hit_rate": [round(x, 2) for x in hit],
                     "alert_false_alarm_ratio": [round(x, 2) for x in far]}
    out = {"model": best, "error_gain_k": [round(float(x), 3) for x in k], "n_origins": len(origins),
           "scores": scores}
    (RES / "hindcast_scores.json").write_text(json.dumps(out, indent=1))

    leads = np.arange(1, LEAD + 1)
    fig, ax = plt.subplots(1, 2, figsize=(13, 4.5))
    style = {"perfect": ("perfect rain forecast", "tab:blue"), "esp": ("no rain forecast (climate/ESP)", "tab:purple"),
             "dry": ("assume no rain", "tab:orange"), "persist": ("persistence (no model)", "gray"),
             "perfect_noDA": ("perfect rain, no level correction", "tab:cyan")}
    for s, (lab, col) in style.items():
        ax[0].plot(leads, scores[s]["rmse_m"], "o-", color=col, label=lab, ms=4)
        ax[1].plot(leads, scores[s]["alert_hit_rate"], "o-", color=col, label=lab, ms=4)
    ax[0].set_xlabel("days ahead"); ax[0].set_ylabel("RMSE of daily max (m)"); ax[0].grid(alpha=.3)
    ax[0].set_title("Forecast error, 2019–2026 replay"); ax[0].legend(fontsize=8)
    ax[1].set_xlabel("days ahead"); ax[1].set_ylabel("share of >1.02 m days forecast"); ax[1].grid(alpha=.3)
    ax[1].set_title("Catching days above the 1.02 m alert level"); ax[1].set_ylim(0, 1)
    fig.tight_layout(); fig.savefig(RES / "hindcast_skill.png", dpi=110)

    # ---- example forecasts made a week before big floods --------------------------------
    events = ["2020-02-16", "2024-01-05", "2024-11-24", "2026-02-10"]
    fig, axes = plt.subplots(1, len(events), figsize=(18, 4.2), sharey=True)
    pos = {t: n for n, t in enumerate(origins)}
    for ax_, ev in zip(axes, events):
        te = idx.get_loc(pd.Timestamp(ev))
        t = te - 7
        if t not in pos:
            continue
        n = pos[t]
        w = slice(t - 20, t + LEAD + 1)
        ax_.plot(idx[w], obs[w], "k", lw=1.2, label="observed")
        fx = idx[t + 1: t + LEAD + 1]
        ax_.plot(fx, rec["perfect"][n], color="tab:blue", label="forecast, perfect rain")
        ax_.plot(fx, rec["esp"][n], color="tab:purple", label="forecast, climate rain (median)")
        ax_.plot(fx, rec["dry"][n], color="tab:orange", lw=.8, label="forecast, no rain")
        ax_.axvline(idx[t], color="gray", ls=":")
        ax_.axhline(THRESH_ALERT, color="orange", ls="--", lw=.8); ax_.axhline(THRESH_PROPERTY, color="red", ls="--", lw=.8)
        ax_.set_title(f"made {idx[t]:%d %b %Y}, 7 days before peak"); ax_.tick_params(axis="x", rotation=45)
    axes[0].set_ylabel("daily max stage (m)"); axes[0].legend(fontsize=7, loc="upper left")
    fig.tight_layout(); fig.savefig(RES / "hindcast_examples.png", dpi=100)
    print(json.dumps({s: {kk: v[:3] + ["..."] + v[6:7] + ["..."] + v[-1:] for kk, v in d.items()}
                      for s, d in scores.items()}, indent=1))
    print("k", out["error_gain_k"])


if __name__ == "__main__":
    main()
