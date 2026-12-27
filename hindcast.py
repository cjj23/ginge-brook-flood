"""How good would 1-14 day forecasts have been? Replay the validation period (2019-now).

From every day t, forecast the next 14 days' daily max stage under four rain
assumptions and score them against what actually happened:

  perfect   - the rain that actually fell (best case: a flawless weather forecast)
  esp       - Ensemble Streamflow Prediction: the rain from the same dates in every
              other year (worst case: no weather forecast at all, just climate)
  dry       - no rain at all
  persist   - no model: tomorrow = today

Every model forecast is corrected with the model's error over the last 3 days, with gains by
lead time fitted on the calibration years, separately for low and higher flow (see
error_correction). This "data assimilation" is what
lets a forecast start from what the brook is actually doing today.

Two versions of the model are run and blended (see blend): the main one alone near and above
the alert level, the average of the two when the brook is forecast to stay low.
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
    return D, P, E, obs, pj["best"]


SECOND = "gr6j_weighted"         # the second version: same model without the storm-peak term
BLEND_LO, BLEND_HI = 0.8, 1.0    # equal average below LO, main model alone above HI (m)
LOW_FLOW_M = 0.6   # below this the brook runs on chalk water alone, and a model error lasts for weeks


def error_features(sim, obs, idx):
    """The model's recent error at each day: its mean over the last 3 days, as one column.

    Yesterday's error, and 7- and 30-day means, were tried as well (2026-12): they helped in
    2019-23 but hurt in 2024-26, when low-flow errors changed faster. A gauge gap of up to
    3 days is bridged with the last known value."""
    err = pd.Series(obs - sim, idx)
    return err.rolling(3, min_periods=2).mean().ffill(limit=3).to_numpy()[:, None]


def low_flow(obs, idx):
    return pd.Series(obs, idx).ffill(limit=3).to_numpy() < LOW_FLOW_M


def today_so_far(level_hourly, idx, sim, hour):
    """For each origin day t: day t+1's highest reading up to `hour` (UTC) minus the model's value for
    day t+1. This is what the live forecast knows about today when it runs at that hour."""
    lv = level_hourly.copy()
    if lv.index.tz is not None:
        lv.index = lv.index.tz_localize(None)
    part = lv[lv.index.hour <= hour]
    sofar = part.groupby(part.index.normalize()).max().reindex(idx).to_numpy()
    out = np.full(len(idx), np.nan)
    out[:-1] = sofar[1:] - sim[1:]
    return out


def error_correction(sim, obs, idx, now_err=None, fit=None):
    """Fit what to add to the model's forecast to allow for its recent error.

    The model's error L days ahead (L = 1..LEAD, 1 = the day after the origin) is regressed on
    error_features at the origin, plus now_err (see today_so_far) when given, on the calibration
    years (or the rows in fit). At low flow an error lasts for weeks, so low-flow origins get gains
    fitted on low flow alone, which hardly fade. Other origins get gains fitted on all days, as the
    original correction did: gains fitted on higher flow alone come out lower and, on 2024-26,
    caught ~3% fewer days above 1.02 m at 5-7 days ahead.
    Returns
      C[t, L-1]  correction for origin t, L days ahead (0 where an input is missing),
      gains      {"low": W, "high": W}, W[L-1] = weights for (3-day error[, now_err]).
    """
    err = pd.Series(obs - sim, idx)
    X = error_features(sim, obs, idx)
    if now_err is not None:
        X = np.column_stack([X, now_err])
    fit = (idx <= CAL1) if fit is None else fit
    low = low_flow(obs, idx)
    ok = ~np.isnan(X).any(axis=1)
    C = np.zeros((len(idx), LEAD))
    gains = {"low": [], "high": []}
    for L in range(1, LEAD + 1):
        y = err.shift(-L).to_numpy()
        for name, g, rows in (("low", low, low), ("high", ~low, np.ones(len(idx), bool))):
            m = fit & rows & ok & ~np.isnan(y)
            w, *_ = np.linalg.lstsq(X[m], y[m], rcond=None)
            gains[name].append(w)
            C[g & ok, L - 1] = X[g & ok] @ w
    return C, {k: np.array(v) for k, v in gains.items()}


def blend(main, second):
    """Combine the two versions' corrected forecasts.

    The main model overshoots when rain falls on a low brook (by 4-5 cm the next day on
    2019-26, whenever it foresaw a rise over 5 cm); the second version hardly does, and their
    average beats either. But the second version is lower at flood peaks (Storm Bert 9 cm,
    July 2007 16 cm for the average), so its share fades out between BLEND_LO and BLEND_HI and
    forecasts at alert level are the main model's alone."""
    w = 0.5 * np.clip((BLEND_HI - main) / (BLEND_HI - BLEND_LO), 0, 1)
    return main + w * (second - main)


class Forecaster:
    """Both model versions, each with its own error correction, blended into one forecast.

    level_hourly and hour (UTC) switch on the live forecast's extra input, today's reading so far."""

    def __init__(self, params_pair, P, E, obs, idx, level_hourly=None, hour=None):
        self.pair, self.P, self.E = params_pair, P, E
        self.use_now = level_hourly is not None
        self.group = np.where(low_flow(obs, idx), "low", "high")
        self.models = []
        floor = None
        fitted = []
        for params in params_pair:
            sim, *_ = hm.run(params, P, E)
            now = today_so_far(level_hourly, idx, sim, hour) if self.use_now else None
            C, gains = error_correction(sim, obs, idx, now_err=now)
            self.models.append((params, error_features(sim, obs, idx)[:, 0], C, gains))
            H = np.column_stack([pd.Series(sim, idx).shift(-L) for L in range(1, LEAD + 1)])
            seen = ~np.isnan(error_features(sim, obs, idx)[:, 0])
            if self.use_now:
                floor = H[:, 0] + now
                seen &= ~np.isnan(now)
            fitted.append(H + C)
        F = blend(*fitted)
        if self.use_now:
            F[:, 0] = np.maximum(F[:, 0], floor)
        O = np.column_stack([pd.Series(obs, idx).shift(-L) for L in range(1, LEAD + 1)])
        m = (idx >= VAL0) & seen
        # error left over in the 2019-26 validation years, by days ahead, given the rain that fell
        self.rmse = np.sqrt(np.nanmean((F[m] - O[m]) ** 2, axis=0))

    def run(self, t, rain, E_future=None, today_max=np.nan, corrected=True):
        """Daily peaks for the len(rain) days after day t. today_max: today's highest reading so far
        (day t+1), needed when use_now is on."""
        n = len(rain)
        E_f = self.E[t + 1: t + 1 + n] if E_future is None else E_future
        q, e = np.concatenate([self.P[: t + 1], rain]), np.concatenate([self.E[: t + 1], E_f])
        out = []
        for params, e3, C, gains in self.models:
            h = hm.run(params, q, e)[0][-n:]
            if corrected and self.use_now:
                x = np.array([e3[t], today_max - h[0]])
                h = h + (0 if np.isnan(x).any() else gains[self.group[t]][:n] @ x)
            elif corrected:
                h = h + C[t, :n]
            out.append(h)
        return blend(*out)


def params_pair(main, second):
    pj = json.loads((RES / "params.json").read_text())
    main = pj["best"] if main == "best" else main
    return [np.array([pj[k]["params"][n] for n in hm.NAMES]) for k in (main, second)]


def main():
    D, P, E, obs, best = load()
    idx = D.index
    fc = Forecaster(params_pair("best", SECOND), P, E, obs, idx)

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

    for n, t in enumerate(origins):
        truth[n] = obs[t + 1: t + LEAD + 1]
        actual = P[t + 1: t + LEAD + 1]
        rec["perfect_noDA"][n] = fc.run(t, actual, corrected=False)
        rec["perfect"][n] = fc.run(t, actual)
        rec["dry"][n] = fc.run(t, np.zeros(LEAD))
        rec["persist"][n] = obs[t]
        members = []
        for y, m in start_by_year.items():
            if y == years[t] or (doy[t] + 1) not in m:
                continue
            i0 = m[doy[t] + 1]
            if i0 + LEAD > len(P):
                continue
            members.append(fc.run(t, P[i0: i0 + LEAD]))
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
    out = {"model": best, "correction": "3-day error, low/high-flow gains",
           "n_origins": len(origins),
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


if __name__ == "__main__":
    main()
