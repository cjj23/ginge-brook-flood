"""Storm Bert (record 1.674 m, 24 Nov 2024): what would the high case have said beforehand?

The live forecast's high case is the 90th percentile of 82 ensemble rain forecasts x 25
model-error draws. The 2024 ensembles are not archived (Open-Meteo keeps them for a few
months), so the rain spread is rebuilt from ECMWF's own track record instead:

  * take the ECMWF forecast issued at the time (data/ecmwf_previous_runs_daily.csv);
  * find the 40 archived forecasts (2024-26, Bert excluded) with the most similar 7-day
    total and note what actually fell / what was forecast on each;
  * scale the Bert-time forecast by each of those 40 factors ("correlated": a storm that
    is wetter than forecast is wetter on every day), run the model, and add 25 model-error
    draws per run exactly as forecast.py does.

A second, "independent" version draws each day's rain separately from days with a similar
forecast; it gives less spread and is reported as the low end.

  ./venv/bin/python stormbert.py        -> results/storm_bert.json
"""
import json
from pathlib import Path

import numpy as np
import pandas as pd

import hydromodel as hm
from common import RECORD, THRESH_ALERT, THRESH_PROPERTY
from hindcast import error_gains, forecast_from, load

ROOT = Path(__file__).parent
RES = ROOT / "results"
L = 7
N_ANALOGUES = 40
PEAK = pd.Timestamp("2024-11-24")
RNG = np.random.default_rng(0)


def main():
    D, P, E, obs, params, best = load()
    idx = D.index
    fc = pd.read_csv(ROOT / "data" / "ecmwf_previous_runs_daily.csv", index_col=0, parse_dates=True).reindex(idx)
    sim, *_ = hm.run(params, P, E)
    k, e3 = error_gains(sim, obs, idx)
    corr = np.nan_to_num(e3)
    rmse = np.array(json.loads((RES / "hindcast_scores.json").read_text())["scores"]["perfect"]["rmse_m"])[:L]

    def issued(t):
        return np.array([fc.iloc[t + j][f"lead{j}"] for j in range(1, L + 1)])

    te = idx.get_loc(PEAK)
    excl = (idx >= PEAK - pd.Timedelta(days=20)) & (idx <= PEAK + pd.Timedelta(days=16))
    hist = []
    for u in range(len(idx) - 14):
        r, o = issued(u), P[u + 1: u + L + 1]
        if not excl[u] and not np.isnan(r).any() and not np.isnan(o).any():
            hist.append((r, o))
    big = np.array([o.sum() / r.sum() for r, o in hist if r.sum() >= 25])

    def summarise(runs, j):
        draws = (runs[:, None, :] + RNG.normal(0, 1, (len(runs), 25, L)) * rmse).reshape(-1, L)[:, j]
        return {"median_m": round(float(np.median(draws)), 3),
                "high_case_m": round(float(np.percentile(draws, 90)), 3),
                "p_above_alert": round(float((draws > THRESH_ALERT).mean()), 3),
                "p_above_property": round(float((draws > THRESH_PROPERTY).mean()), 3),
                "p_record": round(float((draws >= RECORD).mean()), 3)}

    rows = []
    for lead in (5, 3, 1):
        t, j = te - lead, lead - 1
        rain = issued(t)
        c = corr[t] * k[:L]

        def run(r):
            return forecast_from(t, np.pad(r, (0, 14 - L)), P, E, params)[:L] + c

        near = sorted(hist, key=lambda h: abs(h[0].sum() - rain.sum()))[:N_ANALOGUES]
        correlated = np.array([run(rain * (o.sum() / r.sum())) for r, o in near])
        indep = []
        for _ in range(200):
            r2 = rain.copy()
            for d in range(L):
                cand = sorted(hist, key=lambda h: abs(h[0][d] - rain[d]))[:N_ANALOGUES]
                r2[d] = cand[RNG.integers(len(cand))][1][d]
            indep.append(run(r2))
        rows.append({
            "issued": str(idx[t].date()), "days_before": lead,
            "rain_forecast_to_peak_mm": round(float(rain[:lead].sum()), 1),
            "rain_fell_to_peak_mm": round(float(P[t + 1: te + 1].sum()), 1),
            "forecast_m": round(float(run(rain)[j]), 3),
            "with_actual_rain_m": round(float(run(P[t + 1: t + L + 1])[j]), 3),
            "correlated": summarise(correlated, j),
            "independent": summarise(np.array(indep), j),
        })
    out = {"peak_date": str(PEAK.date()), "observed_m": round(float(obs[te]), 3), "model": best,
           "n_archived_forecasts": len(hist),
           "share_big_forecasts_with_175pct_rain": round(float((big >= 1.75).mean()), 3),
           "n_big_forecasts": int(len(big)), "rows": rows}
    (RES / "storm_bert.json").write_text(json.dumps(out, indent=1))
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
