# Ginge Brook flood forecast (Steventon)

Forecasts the daily peak level of the Ginge Brook at the Steventon gauge
([EA 1796TH / check-for-flooding 7082](https://check-for-flooding.service.gov.uk/station/7082))
up to 14 days ahead, from ensemble rainfall forecasts.

**Website: <https://cjj23.github.io/ginge-brook-flood/>** — the next 5 days of rain and brook
level, refreshed four times a day, plus a [how it works](https://cjj23.github.io/ginge-brook-flood/about.html)
page with a catchment map. Unofficial: for flood warnings use the Environment Agency.

## What we found

**Catchment.** ≈ 31.5 km² above the gauge (≈ 35 km² if the small drain beside the gauge
joins upstream of it), from EA 2 m LiDAR. It runs from the Ridgeway scarp crest (Ginge Down,
Lockinge, above the Hendreds) north through Ardington / West Hendred to Steventon. 56 % is
chalk downland above 120 m; the rest is the clay/greensand vale. West Ilsley rain gauge sits
~1.5 km *outside* the southern divide on the dip slope — still representative, but the mean of
West Ilsley + Abingdon correlates better with the brook than either alone. The chalk aquifer
feeding the scarp-foot springs probably extends beyond the topographic divide, so the
"effective" catchment is somewhat larger than 31.5 km².

**Two mechanisms, very different timescales** (`results/overview_full.png`):

- *Slow, groundwater:* the base level follows chalk groundwater at Betterton (r = 0.86,
  `level_vs_groundwater.png`). When Betterton is above ~108 mAOD the brook sits near 1.0 m
  with no storm at all. Rain over the last ~6 months explains daily peaks far better
  (r = 0.77) than the last day's (r = 0.24) (`antecedent_windows.png`).
- *Fast, storm runoff:* peaks arrive ~9 h after the rain centroid (IQR 6–16 h) and are gone
  within a day (`storm_response.png`). The same rain lifts the brook ~2–2.5× more when it is
  already high: 4 cm per 10 mm below 0.6 m, 11 cm per 10 mm above 0.8 m.

**Why storms hit harder when it is already high.** Not an "initial sponge": the rise starts
from the first millimetre in all conditions, each millimetre just counts for more, and the
peak timing (10–13 h) doesn't change. `neighbours.py` repeats the test on two nearby chalk
streams with flow weirs (Mill Brook at Blewbury 2020TH, Letcombe Brook at Letcombe Bassett
1761TH). With high groundwater the peak flow per 10 mm is 1.8× / 2.1× bigger and the share of
rain running off within 2 days is 2.3× / 4.2× bigger, so the extra runoff is real. The likely
cause is a saturated strip along the valley floor and spring line that grows as the water
table rises, plus faster spring response in the fissured upper chalk and field drains in the
clay vale. At those weirs the *level* rise does not grow (the V-notch carries 2–3× more flow
per cm at high flows); at Steventon it does, so either its runoff boost is bigger (clay vale,
village drainage) or the channel near the gauge holds water back at high flows
(`neighbours_check.png`).

So soil/geology matters a lot — but you don't need a soil map: the model learns it from the
level record, and the chalk groundwater state is what sets how vulnerable Steventon is.

**Thresholds (EA):** 1.02 m top of normal / low-lying land, alerts possible;
1.32 m property flooding possible; record 1.67 m (24 Nov 2024, Storm Bert).

**Model.** GR6J (INRAE's standard daily lumped model, with an exponential store for slow
groundwater recessions) + a fitted stage rating + a storm-peak term scaled by the slow-store level,
calibrated 2007–2018 with extra weight on high levels. On unseen 2019–2026, from rain alone:
NSE 0.86, RMSE 6.5 cm. GR4J (no slow store) scored NSE 0.80. The operational model is refitted
on the full record. Each forecast is corrected by the model's error over the last 3 days, with
gains by lead time fitted on 2006–18 separately for low flow (< 0.6 m: ~90% of the error is
still removed a week ahead, because chalk-fed errors last for weeks); other days keep gains
fitted on all flows (~80% a week ahead), since gains fitted on high flow alone caught fewer
alert days. The live forecast is a blend of two versions (`hindcast.blend`): the average of the main
model and `gr6j_weighted` (same model, no storm-peak term) when the forecast is below 0.8 m, fading
to the main model alone at 1.0 m. Added 2026-12-27 after the 13–26 December forecasts all ran high:
on 2019–26 the main model overshot by 4–5 cm the next day whenever it foresaw a rise of over 5 cm
from a low brook (< 0.6 m); the blend cuts that to ~3 cm (2019–23) and ~1 cm (2024–26). The plain
average was rejected because it lowers flood peaks (Storm Bert by 9 cm, July 2007 by 16 cm); the
blend leaves alert hits, false alarms and flood peaks unchanged. Also tried and dropped: a term
damping the forecast rise at low flow (worst on big rises from a low start), and adding ICON rain
(0–5% better, slightly fewer alert days caught). The live forecast also uses today's highest reading so far: today's peak is floored
at it, and it nudges tomorrow's correction (`hindcast.error_correction`). That cuts today's
RMSE (2019–26) from 3.0 cm to 2.5 cm on the 05:20 UTC run, 2.1 at 11:20, 1.4 at 17:20.

**How good are the forecasts?**

| days ahead | 1 | 3 | 5 | 7 | 14 |
|---|---|---|---|---|---|
| RMSE, real ECMWF forecast rain (2024–26) | 3.4 cm | 5.0 | 5.7 | 7.5 | – |
| RMSE, perfect rain (2019–26) | 3.1 cm | 3.5 | 3.7 | 4.0 | 4.6 |
| RMSE, climate rain only / ESP | 5.0 cm | 6.7 | 7.3 | 7.9 | 9.2 |
| RMSE, persistence ("same as today") | 5.2 cm | 7.1 | 7.8 | 8.4 | 10.1 |

Read it as: days 1–5 are genuinely useful; by days 6–10 the forecast is worth about as much
as the weather forecast; days 10–14 are mostly the groundwater trend plus climate odds.
Storm Bert with real ECMWF rain: issued 5 days out → 1.25 m peak, 3 days → 1.31 m,
1 day → 1.46 m (actual 1.67 m) (`realcheck_storm_bert.png`). The 1-in-10 high case, rebuilt
from ECMWF's track record because the 2024 ensembles aren't archived, would have been
1.44 / 1.48 / 1.56 m, with a 24% / 28% / 73% chance of passing 1.32 m (`stormbert.py`).
The miss was the rain: ECMWF forecast ~34 mm for the five days to the 24th and 60 mm fell
(that big a miss happens ~1 in 20 for forecasts of this size). With the rain that fell, the
model gives 1.66–1.76 m.

**Known limitations.** The model reads high in drought low flows (~11 cm in autumn 2026); the
low-flow correction removes most of that, but in a long dry spell the forecast still runs
~1 cm high a week ahead and ~2 cm at two weeks (it was ~2 and ~3 cm with one set of gains); the stage–flow relationship has drifted (recent years ~5–8 cm higher at
high levels for the same groundwater, likely channel/weed changes); unexplained sub-daily
swings (e.g. early Jan 2024) suggest a sluice or blockage nearby; extreme peaks are
under-predicted by ~0.1–0.2 m.

## Run it

```bash
/opt/homebrew/bin/python3.12 -m venv venv
./venv/bin/pip install pandas numpy scipy matplotlib requests rasterio numba
./venv/bin/python fetch_data.py      # ~3 min: EA level + rain since 2006, groundwater, ERA5
./venv/bin/python catchment.py       # LiDAR catchment delineation -> results/catchment_map.png
./venv/bin/python analyse.py         # rain vs level analysis charts
./venv/bin/python calibrate.py       # ~10 min: fits GR4J/GR6J variants -> results/params.json
./venv/bin/python hindcast.py        # replays 2019-26 as forecasts -> results/hindcast_*.png
./venv/bin/python realcheck.py       # same, with the ECMWF forecasts actually issued (2024-)
./venv/bin/python stormbert.py       # Storm Bert high case, rebuilt rain spread -> results/storm_bert.json
./venv/bin/python forecast.py        # live 14-day forecast -> results/forecast.png / .csv
```

After the first run, `forecast.py` on its own tops up the gauge data and issues a new forecast.

```bash
./venv/bin/python build_site.py --no-update   # build the website into site/ from cached data
./venv/bin/python -m http.server 8765 --directory site
./venv/bin/python neighbours.py               # Blewbury / Letcombe flow check (~4 min first time)
./venv/bin/python make_map.py                 # redraw assets/catchment_map.svg (needs catchment.py's DEM)
./venv/bin/python season.py 2026-12-10        # this season's rain/groundwater vs other years -> results/season_context.json
```

## Website and automation

`.github/workflows/forecast.yml` runs at 05:20, 11:20, 17:20 and 23:20 UTC (and on every push
to `main`). It downloads any missing gauge history (kept in the Actions cache between runs),
tops up the latest readings, runs the forecast, builds `site/` and deploys it to GitHub Pages.
The 05:20 run also appends that day's 14-day forecast to `history/forecasts.csv` and commits it,
so forecasts can be scored against what happened. Because the workflow commits, run
`git pull` before pushing local changes.

## Data (all open, no keys)

| What | Source |
|---|---|
| Ginge Brook stage, Steventon, 15-min, 2006– | EA Hydrology API, station 1796TH |
| Rainfall, West Ilsley (265038TP) and Abingdon (261021TP), 15-min | EA Hydrology API |
| Chalk groundwater, Betterton borehole (SU48/90) | EA Hydrology API |
| Reference evapotranspiration, rain gap-filling | ERA5 via Open-Meteo archive |
| Terrain | EA LiDAR composite DTM 2 m (WCS), used at 10/20 m |
| Rain forecast | ECMWF ENS 0.25° (51) + NOAA GEFS 0.5° (31) via Open-Meteo ensemble API |
| Flow check (neighbours) | EA Hydrology API: Blewbury 2020TH, Letcombe Bassett 1761TH |

## Files

- `common.py` – loading, cleaning (masks the Jul–Aug 2025 gauge work), thresholds
- `hydromodel.py` – GR4J / GR6J in numba + stage rating + storm-peak term
- `forecast.py` – live 14-day ensemble forecast
- `build_site.py`, `about.py`, `diagram.py` – the website (static HTML, inline SVG charts and model diagram, no external requests)
- `assets/` – catchment map SVG and relief image used by the site
- `results/` – charts, `params.json`, `hindcast_scores.json`, `realcheck_scores.json`, `storm_bert.json`, `neighbours_check.json`
- `history/forecasts.csv` – every morning's forecast, written by the workflow
