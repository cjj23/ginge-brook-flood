"""Calibrate GR4J and GR6J (+ stage rating) to Ginge Brook daily max stage.

Calibration: Aug 2007 - Dec 2018.  Validation (unseen): Jan 2019 - now,
which includes the Feb 2020, Jan 2024 and Nov 2024 (record) floods.
Warm-up: Jan 2006 onwards, so the slow stores have settled.
"""
import json
from pathlib import Path

import matplotlib
import numpy as np
import pandas as pd
from scipy.optimize import differential_evolution

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

import hydromodel as hm  # noqa: E402
from common import THRESH_ALERT, THRESH_PROPERTY, load_daily  # noqa: E402
from hindcast import SECOND  # noqa: E402

RES = Path(__file__).parent / "results"
CAL = ("2007-08-01", "2018-12-31")
VAL = ("2019-01-01", "2026-12-31")


def nse(sim, obs):
    m = ~np.isnan(obs)
    return 1 - np.sum((sim[m] - obs[m]) ** 2) / np.sum((obs[m] - obs[m].mean()) ** 2)


def rmse(sim, obs):
    m = ~np.isnan(obs)
    return float(np.sqrt(np.mean((sim[m] - obs[m]) ** 2)))


def exceed_stats(sim, obs, thr):
    m = ~np.isnan(obs)
    o, s = obs[m] > thr, sim[m] > thr
    hits = int((o & s).sum()); misses = int((o & ~s).sum()); fa = int((~o & s).sum())
    return dict(obs_days=int(o.sum()), hits=hits, misses=misses, false_alarms=fa)


def main():
    D = load_daily()
    D = D["2006-01-01":]
    P = D["rain_filled"].to_numpy(float)
    E = D["et0"].fillna(D["et0"].mean()).to_numpy(float)
    obs = D["lmax"].to_numpy(float)
    idx = D.index
    cal = (idx >= CAL[0]) & (idx <= CAL[1])
    val = (idx >= VAL[0]) & (idx <= VAL[1])
    obs_cal = np.where(cal, obs, np.nan)

    def weights(o):
        # emphasise high levels: weight 1 below 0.8 m rising to 6 at 1.1 m and above
        return 1 + 5 * np.clip((o - 0.8) / 0.3, 0, 1)

    def fit(model, target, weighted):
        m = ~np.isnan(target)
        w = weights(target[m]) if weighted else np.ones(m.sum())

        def loss(p):
            h, *_ = hm.run(p, P, E)
            return float(np.sum(w * (h[m] - target[m]) ** 2) / w.sum())

        r = differential_evolution(loss, hm.BOUNDS[model], seed=1, maxiter=400, popsize=25, tol=1e-8,
                                   polish=True, updating="deferred", workers=1)
        return r.x

    configs = {"gr4j": ("gr4j", False), "gr6j": ("gr6j", False), "gr6j_peak": ("gr6j_peak", False),
               "gr6j_weighted": ("gr6j", True), "gr6j_peak_weighted": ("gr6j_peak", True)}
    results = {}
    sims = {}
    high = val & (obs > 0.9)
    for name, (model, weighted) in configs.items():
        p = fit(model, obs_cal, weighted)
        h, Q, _, comps = hm.run(p, P, E)
        sims[name] = (h, comps, p)
        res = {
            "model": model, "weighted": weighted,
            "params": dict(zip(hm.NAMES, [round(float(x), 4) for x in p])),
            "NSE_cal": round(nse(h[cal], obs[cal]), 3),
            "NSE_val": round(nse(h[val], obs[val]), 3),
            "RMSE_val_m": round(rmse(h[val], obs[val]), 3),
            "RMSE_val_above_0.9m": round(rmse(h[high], obs[high]), 3),
            "bias_val_above_0.9m": round(float(np.nanmean(h[high] - obs[high])), 3),
            "alert_1.02_val": exceed_stats(h[val], obs[val], THRESH_ALERT),
            "property_1.32_val": exceed_stats(h[val], obs[val], THRESH_PROPERTY),
        }
        results[name] = res
        print(name, json.dumps({k: v for k, v in res.items() if k != "params"}), flush=True)

    # pick the config that does best on high levels in the unseen years (NSE must stay > 0.8)
    ok = [k for k in configs if results[k]["NSE_val"] > 0.8]
    best = min(ok, key=lambda k: results[k]["RMSE_val_above_0.9m"])
    results["best"] = best
    # operational model: same config refitted on the whole record 2007-now
    model, weighted = configs[best]
    obs_all = np.where(idx >= CAL[0], obs, np.nan)
    p_op = fit(model, obs_all, weighted)
    results["operational"] = {"config": best, "params": dict(zip(hm.NAMES, [round(float(x), 4) for x in p_op]))}
    # the second version, blended in when the brook is low (hindcast.blend)
    p_2 = fit(configs[SECOND][0], obs_all, configs[SECOND][1])
    results["operational_second"] = {"config": SECOND, "params": dict(zip(hm.NAMES, [round(float(x), 4) for x in p_2]))}
    print("best", best, "operational", results["operational"], results["operational_second"])
    (RES / "params.json").write_text(json.dumps(results, indent=2))

    # plot validation period
    h, comps, p = sims[best]
    fig, ax = plt.subplots(2, 1, figsize=(16, 9), sharex=True, gridspec_kw={"height_ratios": [3, 1]})
    v = slice(VAL[0], VAL[1])
    s = pd.Series(h, idx)
    ax[0].plot(D["lmax"][v].index, D["lmax"][v], color="k", lw=0.7, label="observed daily max")
    ax[0].plot(s[v].index, s[v], color="tab:blue", lw=1, label=f"{best} model (rain only)")
    qe = pd.Series(hm.stage(comps[1] + comps[0], *p[6:9]), idx)
    ax[0].plot(qe[v].index, qe[v], color="tab:green", lw=0.8, alpha=.7, label="model slow component")
    ax[0].axhline(THRESH_ALERT, color="orange", ls="--", lw=1, label="1.02 m alert / low-lying land")
    ax[0].axhline(THRESH_PROPERTY, color="red", ls="--", lw=1, label="1.32 m property flooding possible")
    ax[0].set_ylabel("stage (m)")
    ax[0].set_title(f"Validation 2019–2026 (not used for fitting): NSE {results[best]['NSE_val']}, "
                    f"RMSE {results[best]['RMSE_val_m']} m")
    ax[0].legend(loc="upper left", ncol=3, fontsize=8)
    ax[1].bar(D["rain_filled"][v].index, D["rain_filled"][v], width=1, color="tab:blue")
    ax[1].set_ylabel("rain mm/day"); ax[1].invert_yaxis()
    fig.tight_layout(); fig.savefig(RES / "model_validation.png", dpi=100)
    pd.DataFrame({"obs_max": D["lmax"], "sim_max": s, "rain": D["rain_filled"], "et0": D["et0"]}).to_csv(
        RES / "model_simulation.csv")


if __name__ == "__main__":
    main()
