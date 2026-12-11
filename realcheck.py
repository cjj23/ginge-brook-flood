"""Real-world check: forecasts driven by the ECMWF forecasts that were actually issued.

Open-Meteo's previous-runs archive keeps what ECMWF IFS predicted 1..7 days ahead
(from early 2024). For every day t since then, forecast days t+1..t+7 using the rain
ECMWF predicted at the time, and compare with perfect rain and with persistence.
"""
import json
from pathlib import Path

import matplotlib
import numpy as np
import pandas as pd

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

from common import THRESH_ALERT, THRESH_PROPERTY  # noqa: E402
from hindcast import error_gains, forecast_from, load  # noqa: E402
import hydromodel as hm  # noqa: E402

RES = Path(__file__).parent / "results"
L = 7


def main():
    D, P, E, obs, params, best = load()
    idx = D.index
    fc = pd.read_csv(Path(__file__).parent / "data" / "ecmwf_previous_runs_daily.csv", index_col=0, parse_dates=True)
    fc = fc.reindex(idx)
    sim, *_ = hm.run(params, P, E)
    k, e3 = error_gains(sim, obs, idx)
    corr = np.nan_to_num(e3)

    origins = [t for t in range(len(idx) - 14) if not np.isnan(obs[t])
               and fc.iloc[t + 1: t + L + 1][[f"lead{j}" for j in range(1, L + 1)]].notna().to_numpy().diagonal().all()]
    f_real = np.full((len(origins), L), np.nan)
    f_perf = np.full((len(origins), L), np.nan)
    f_pers = np.full((len(origins), L), np.nan)
    truth = np.full((len(origins), L), np.nan)
    for n, t in enumerate(origins):
        rain = np.array([fc.iloc[t + j][f"lead{j}"] for j in range(1, L + 1)])
        c = corr[t] * k[:L]
        f_real[n] = forecast_from(t, np.pad(rain, (0, 14 - L)), P, E, params)[:L] + c
        f_perf[n] = forecast_from(t, P[t + 1: t + 15], P, E, params)[:L] + c
        f_pers[n] = obs[t]
        truth[n] = obs[t + 1: t + L + 1]

    def score(f):
        rm, hit, far = [], [], []
        for j in range(L):
            ok = ~np.isnan(truth[:, j])
            rm.append(round(float(np.sqrt(np.mean((f[ok, j] - truth[ok, j]) ** 2))), 3))
            o, p = truth[ok, j] > THRESH_ALERT, f[ok, j] > THRESH_ALERT
            h, mi, fa = (o & p).sum(), (o & ~p).sum(), (~o & p).sum()
            hit.append(round(float(h / max(h + mi, 1)), 2)); far.append(round(float(fa / max(h + fa, 1)), 2))
        return {"rmse_m": rm, "alert_hit_rate": hit, "alert_false_alarm_ratio": far}

    out = {"period": f"{idx[origins[0]].date()} to {idx[origins[-1]].date()}", "n_origins": len(origins),
           "alert_days_in_period": int((truth[:, 0] > THRESH_ALERT).sum()),
           "ecmwf_real": score(f_real), "perfect_rain": score(f_perf), "persistence": score(f_pers)}
    (RES / "realcheck_scores.json").write_text(json.dumps(out, indent=1))
    print(json.dumps(out, indent=1))

    # Storm Bert as forecast on successive days
    fig, ax = plt.subplots(figsize=(10, 5))
    te = idx.get_loc(pd.Timestamp("2024-11-24"))
    pos = {t: n for n, t in enumerate(origins)}
    w = slice(te - 12, te + 8)
    ax.plot(idx[w], obs[w], "k", lw=2, label="observed daily max")
    for lead_days, col in [(5, "tab:purple"), (3, "tab:blue"), (1, "tab:green")]:
        t = te - lead_days
        if t in pos:
            n = pos[t]
            ax.plot(idx[t + 1: t + L + 1], f_real[n], "o-", color=col, ms=4,
                    label=f"forecast issued {idx[t]:%d %b} (real ECMWF rain)")
    ax.axhline(THRESH_ALERT, color="orange", ls="--", lw=.8); ax.axhline(THRESH_PROPERTY, color="red", ls="--", lw=.8)
    ax.set_title("Storm Bert (record 1.67 m): what the system would have said beforehand")
    ax.set_ylabel("stage (m)"); ax.legend(fontsize=8); ax.grid(alpha=.3)
    fig.autofmt_xdate(); fig.tight_layout(); fig.savefig(RES / "realcheck_storm_bert.png", dpi=110)


if __name__ == "__main__":
    main()
