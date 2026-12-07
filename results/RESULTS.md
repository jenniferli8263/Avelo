# MP3 model results: do forecasts help Bike Share Toronto riders?

**Short answer.** The live count misleads riders mainly at nearly empty stations (and nearly full ones for docks). In a replay of 37,600 trips on held-out days, our best model is a calibrated random forest that also uses each station's own history and its 30–60-minute trend. When the nearest station shows only 1–2 bikes, following its pick cut failed trips **from 7.7% to 4.0% (about half)**, for about 23 seconds of extra walking. Trying a different model type (gradient boosting) made little difference; better inputs did.

## 1. What we tested

**Question.** When a rider arrives at a station 5, 10 or 15 minutes from now, will there be a usable bike (bike mode) or an open dock (dock mode)? And does choosing a station using a forecast lead to fewer failed trips than going to the nearest station that shows one?

**Data.** Two weeks of Bike Share Toronto station snapshots, **July 7–20, 2025**, from the third-party archive (`siefkenj/toronto-bikeshare-data`):
- 1,912 snapshots of 938 stations.
- 898 stations had coordinates and were used; 40 are no longer in today's station list.
- Snapshots are irregular, on average one every 10.5 minutes, with a daily gap from about 8pm to 11pm Toronto time. Each snapshot is paired with the one closest to 5, 10 or 15 minutes later, within ±2.5 minutes.

**Split by time, no shuffling.**

| Part | Period | Used for |
|---|---|---|
| Fit | July 7 to about July 16 (first 85% of training) | Training the models (a random sample of 600,000 examples); station history comes from the *other* fit rows |
| Calibrate | About July 16–17 (last 15% of training) | Adjusting the forests' percentages so they match how often things happened |
| **Test** | **July 18–20 (Friday to Sunday)** | **Everything reported below.** No model saw these days. |

An *example* is one station at one moment, plus what it looked like 5, 10 or 15 minutes later: 1,881,696 training and 529,469 test examples per mode. Stations that weren't renting (bike mode) or accepting returns (dock mode) at the moment of the forecast are left out, because the app never recommends them.

**Methods compared, all scored on exactly the same test examples:**

| Name in output | Method | Inputs |
|---|---|---|
| `persistence` | **Nothing changes.** Says 100% if the station has at least 1 now, 0% otherwise. This is what the official app implicitly tells riders. | Current count |
| `table` | **Lookup table** (`cp-v1`, what the app uses now). The historical success rate for the same current count (0–5, 6+) and time of day. | Current count, time-of-day period |
| `forest` | **Random forest**, 150 trees; each leaf has at least 50 examples | v1 inputs: current count, the other count, how full the station is, change since the previous snapshot and how long ago that was, hour, day of week, forecast time, the 5 nearest stations' total count, number empty and recent change |
| `forest_cal` | The same forest, **calibrated** (isotonic) on the calibration days | v1 inputs |
| `boost` | **Gradient-boosted trees** (`HistGradientBoostingClassifier`) | v1 inputs |
| **`forest_v2_cal`** | **Calibrated forest with more inputs** | v1 inputs **plus** the change over the last 30 and 60 minutes (station and neighbours), and **station history**: how often this station was empty (overall and at this time of day), and how often it ran out when it had 1–3 |

## 2. How to read the numbers

| Measure | What it means | Better is |
|---|---|---|
| **Brier score** | The average of (predicted chance − what happened)², where what happened is 1 for "it was there" and 0 for "it wasn't". It measures how good the *probabilities* are. Saying 100% and being wrong gets the worst possible score. | Lower |
| **Wrong "go"** | Of the stations a method says "go" to (chance at or above the cutoff), the share with nothing usable on arrival | Lower |
| **Failures caught** | Of the stations that did run out, the share the method warned about (said "don't go") | Higher |
| **Still recommended** | The share of stations still recommended at that cutoff. A stricter cutoff is safer but gives fewer options. | Higher, for the same reliability |
| **Calibration** | When a method says X%, does it happen X% of the time? This matters because the app shows the chance as dots ("19 of 20"). | On the diagonal |
| **Trip replay: failed trips** | Riders at random spots near stations on test days; the share who arrived at their chosen station to find nothing | Lower |

## 3. Results

### 3.1 How often the live count misleads riders

At 15 minutes, with "nothing changes":

| Station shows | Bike mode | Dock mode |
|---|---|---|
| 1–2 now: nothing usable on arrival | **8.5% (1 in 12)** | **9.0%** |
| 3+ now: nothing usable on arrival | 0.4% | 0.15% |
| 0 now: actually has one on arrival | **13.9%** | **18.8%** |

The rates grow with the forecast time: for 1–2-bike stations, 5.1% at 5 minutes, 7.1% at 10 and 8.5% at 15. **Forecasting only matters at nearly empty (or nearly full) stations.** Above that, the live count is almost always right.

### 3.2 Probability accuracy (Brier score, lower is better)

**Bike mode, 15 minutes ahead**

| Station has | Test examples | Nothing changes | Lookup table | Forest | Calibrated forest | Boosting | **Forest v2 (cal.)** |
|---|---|---|---|---|---|---|---|
| all | 173,799 | 0.0416 | 0.0358 | 0.0340 | 0.0339 | 0.0348 | **0.0323** |
| 0 bikes | 26,053 | 0.1392 | 0.1158 | 0.1086 | 0.1080 | 0.1079 | **0.1022** |
| 1–2 bikes | 37,363 | 0.0854 | 0.0750 | 0.0717 | 0.0714 | 0.0711 | **0.0684** |
| 3+ bikes | 110,383 | 0.0038 | 0.0037 | 0.0037 | 0.0037 | 0.0052 | **0.0036** |

**All stations, all forecast times**

| Mode | Minutes ahead | Nothing changes | Lookup table | Calibrated forest | Boosting | Forest v2 (cal.) |
|---|---|---|---|---|---|---|
| bike | 5 | 0.0247 | 0.0226 | 0.0217 | 0.0220 | **0.0212** |
| bike | 10 | 0.0340 | 0.0301 | 0.0286 | 0.0289 | **0.0274** |
| bike | 15 | 0.0416 | 0.0358 | 0.0339 | 0.0348 | **0.0323** |
| dock | 5 | 0.0093 | 0.0081 | **0.0080** | 0.0083 | 0.0082 |
| dock | 10 | 0.0130 | 0.0109 | **0.0105** | 0.0109 | **0.0105** |
| dock | 15 | 0.0159 | 0.0129 | **0.0125** | 0.0132 | **0.0125** |

**What this means**
- **Bikes: forest v2 is the best on every slice and every forecast time.** At 15 minutes it is **22% better than "nothing changes"**, **10% better than the lookup table** and **5% better than the v1 forest**. Most of the extra gain is at the stations that matter: 0 bikes (−12% vs. the table) and 1–2 bikes (−9%).
- **Calibration** changed accuracy very little but made the percentages more honest (section 3.5).
- **Gradient boosting with the same inputs was no better than the forest.** It was slightly better at 0–2 bikes but worse at "safe" stations, because it never quite says 100%. **Switching model type didn't help; adding information did.**
- **Docks: v2 adds nothing over the calibrated v1 forest.** The dock problem is concentrated at a few leisure destinations on a summer weekend (section 3.6), which three days of station history may not capture.

### 3.3 Go/no-go decisions at different cutoffs (bike mode, 15 minutes, stations with 1–2 bikes)

At the app's current **50%** cutoff, every method says "go" to almost every 1–2-bike station, so the decisions barely differ (wrong "go" 8.3–8.5%). The methods only separate at stricter cutoffs:

| Cutoff | Method | Still recommended | Wrong "go" | Failures caught |
|---|---|---|---|---|
| 50% | all (nothing changes, table, forests) | 99–100% | 8.3–8.5% | 0–3% |
| **80%** | Lookup table | 100% | 8.5% | **0%** |
| **80%** | Calibrated forest (v1) | 91% | 6.6% | 29% |
| **80%** | Boosting | 89% | 6.2% | 35% |
| **80%** | **Forest v2 (cal.)** | **86%** | **5.3%** | **46%** |
| 90% | Lookup table | 61% | 4.3% | 69% |
| 90% | **Forest v2 (cal.)** | **73%** | **3.4%** | **71%** |
| 95% | Lookup table | 52% | 3.7% | 78% |
| 95% | **Forest v2 (cal.)** | **56%** | **1.8%** | **88%** |

Across **all** bike stations at 80%, forest v2 cuts wrong "go" calls from 2.44% to **1.49% (−39%)** and still recommends 82% of stations (vs. 85%).

Docks (1–2 docks, 80%): 9.0% with the table → 7.6–7.7% with the calibrated forests, 7.5% with boosting.

**What this means**
- **The lookup table can't tell nearly empty stations apart.** It gives every 1–2-bike station at a given time of day the same number, so a cutoff accepts all of them or rejects most.
- **Forest v2 can.** At 80% it warns about **almost half** of the 1–2-bike stations that are about to run out, while still recommending 86% of them. At 90% it is *more* reliable than the table (3.4% vs. 4.3% wrong) **and** recommends more stations (73% vs. 61%).
- **The 50% cutoff (questioned in the peer critiques) is too lenient to use the forecasts.** About 80% looks like a better default, but the right value is a rider preference and should be asked about in rider walkthroughs.

### 3.4 Trip replay: does following Avelo lead to fewer failed trips?

376 test moments × 100 riders, each at a random spot within 500 m of a station: **37,600 trips per mode**. Each rider picks a station by one of these rules:
- **Live count:** walk to the nearest station showing at least 1 (what the official app supports).
- **Model @ cutoff:** the app's rule. Among stations whose chance is at least the cutoff, minimise walk minutes + 10 × (1 − chance). If none qualifies, fall back to the nearest station showing one.

Walking uses straight-line distance × 1.3 at 1.3 m/s (same as `backend/app.py`), up to 15 minutes. After a failure, the rider walks on to the nearest station that has one.

**Bike mode, "hard" trips** (the nearest station showing a bike has only 1–2), 10,843 trips:

| Rider picks by | Failed trips | Walk (min) | Walk + recovery (min) | Failure minutes per 100 trips | Went somewhere other than nearest |
|---|---|---|---|---|---|
| **Live count** (official app) | **7.65%** | 4.13 | 4.49 | 36.3 | 0% |
| Lookup table @50% | 6.23% | 4.18 | 4.50 | 31.7 | 13% |
| Calibrated forest @50% | 5.50% | 4.23 | 4.52 | 29.2 | 17% |
| Boosting @50% | 5.44% | 4.23 | 4.52 | 29.2 | 16% |
| Forest v2 @50% | 4.80% | 4.28 | 4.54 | 26.5 | 19% |
| Lookup table @80% | 6.23% | 4.18 | 4.50 | 31.7 | 13% |
| Calibrated forest @80% | 4.89% | 4.40 | 4.66 | 25.8 | 21% |
| Boosting @80% | 4.77% | 4.39 | 4.65 | 25.4 | 20% |
| **Forest v2 @80%** | **3.99%** | 4.52 | 4.75 | **22.7** | 25% |

**All bike trips:** 2.38% failed (live count) → **1.30%** (forest v2 @80%), for about 7 seconds more walking on average.

**Dock mode:**

| Rider picks by | Hard trips (3,406): failed | All trips (37,600): failed |
|---|---|---|
| Live count | 8.02% | 0.83% |
| Lookup table @50% | 5.70% | 0.61% |
| Calibrated forest @80% | 4.61% | 0.51% |
| **Forest v2 @80%** | **4.37%** | **0.48%** |

**What this means**
- **This is the rider-level answer to "are predictions useful compared with just seeing availability?" Yes.** When the nearest station is nearly empty, following Avelo's forecast **cuts failed bike trips by 48%** (7.65% → 3.99%) **and failed dock trips by 46%** (8.02% → 4.37%).
- **Forecasts help even at 50%,** because the app ranks stations by walk time *and* risk, and sometimes sends the rider slightly farther to a safer station (7.65% → 4.80% with v2).
- **Each improvement adds up:** the lookup table (6.23%), then a forest (5.50%), then the stricter 80% cutoff (4.89%), then better inputs (3.99%).
- **The cost is a slightly longer walk:** about 23 seconds on hard trips and 7 seconds overall. Average walk-plus-recovery time rises a little (4.49 → 4.75 minutes on hard trips), because the replay counts a failure only as the extra walk to the next station. It ignores the frustration, uncertainty and re-checking a real failure causes, so it **understates** the cost of failing. "About a quarter of a minute more walking for half as many failed trips" is the fair summary.

### 3.5 Calibration ([reliability_15min.png](reliability_15min.png))

![Reliability at 15 minutes](reliability_15min.png)

- After calibration, the forests (`forest_cal`, `forest_v2_cal`) sit close to the diagonal, about as well as the lookup table. The uncalibrated v1 forest was overconfident around 70–80% (predicted 77%, happened 71%). Calibration fixed that.
- Boosting has one off point for bikes around 55% (predicted 56%, happened 62%).
- The dock curve for v2 dips around 58% (happened 52%). Few test examples fall in that range, so this is likely noise.
- **So the calibrated forests' percentages can be shown to riders as dots.**

### 3.6 Where the live count fails (15 minutes, persistence's wrong "go" calls)

**Bikes:** 3,608 failures across 887 stations. Half come from 118 stations (13%).
- The worst cluster is the **UofT and Yorkville area**: Bay/College (both sides), St. Joseph/Bay, Bay/Bloor, Yonge/Bloor, Bloor/Balmuto, Yonge/Dundonald. There, **15–27%** of "go" calls fail.
- By time: under 1% overnight, rising to **3.7–4.6% from 1pm to 7pm**.
- Full lists: [failures_by_station_bike.csv](failures_by_station_bike.csv), [failures_by_hour_bike.csv](failures_by_hour_bike.csv).

**Docks:** 1,363 failures, more concentrated. Half come from 59 stations (7%).
- The worst are **The Well, the waterfront** (Queens Quay/Lower Simcoe, Cherry/Polson, Woodbine/Lake Shore) and **Liberty Village**, where 12–21% fail.
- That fits summer-weekend leisure trips; the test days were Friday to Sunday.
- Full lists: [failures_by_station_dock.csv](failures_by_station_dock.csv), [failures_by_hour_dock.csv](failures_by_hour_dock.csv).

### 3.7 What the models relied on

**v1 forest** ([feature_importance.csv](feature_importance.csv)): current count 0.50 and how full the station is 0.40, so about 90% of splits are on the station's current state. Nearby stations about 0.08; recent change under 0.01.

**v2 forest** ([feature_importance_v2.csv](feature_importance_v2.csv), bike / dock):

| Input group | Bike | Dock |
|---|---|---|
| Current state (count, how full, the other count) | 0.81 | 0.83 |
| **Station history** (how often empty, at this time of day; how often it ran out from 1–3) | **0.12** | **0.10** |
| Nearby stations (count, empty) | 0.04 | 0.03 |
| Trends (30- and 60-minute change, change since last snapshot, neighbours' change) | 0.03 | 0.02 |
| Calendar (hour, day of week, forecast time, weekend) | 0.01 | 0.01 |

**What this means.**
- **Station history is the input that helped.** Once it was added, it became the third most used input, ahead of everything except the current state. This confirms the finding in 3.6: failures are specific to stations, and the v1 model had no way to know which station it was looking at.
- **Longer trends help a little** (the 60-minute trend is used more than the 5-minute one). The archive's 10-minute spacing still limits short-term trend.

## 4. Pros and cons

| | Pros | Cons |
|---|---|---|
| **Nothing changes** | No training. Trivial to explain. Almost always right at stations with 3+ bikes. | Claims 100% certainty, so worst on Brier score. Can't express risk, so riders can't be steered away from nearly empty stations. 7.65% of hard trips fail. |
| **Lookup table** (in the app now) | Calibrated and simple ("historically, X% of the time"). No machine-learning dependencies. Already in the API. Removes about a fifth of hard-trip failures (6.23%). | Can't tell nearly empty stations apart, so a stricter cutoff doesn't help. No station, trend or neighbour information, so no room to improve. |
| **Calibrated forest (v1)** | Better than the table at every level. Honest percentages after calibration. 4.89% of hard trips fail at 80%. | Relies almost entirely on the current count. Adds a model file and retraining. |
| **Gradient boosting** | About the same as the forest; fast. | No better than the forest. Worse at "safe" stations. Showed that model type isn't the bottleneck. |
| **Forest v2 (cal.)** (best) | Best Brier score for bikes on every slice. At 80%, catches 46% of 1–2-bike failures. **Halves failed hard trips (3.99%)**. Calibrated. | Needs station history, which must be recomputed as data arrives; new stations have none and fall back to the network average. No gain over v1 for docks. Slightly longer walks (+23 s on hard trips). Tested on 3 summer days. |

**Recommendation.** Use **forest v2 (calibrated) with an 80% cutoff** as the candidate model for the app in bike mode, and keep the lookup table as the fallback. For docks, v1 and v2 are equivalent. Before switching, confirm the gain holds on other test periods and on our own 5-minute data (section 6).

## 5. Limitations

- **One test period:** 3 days (Friday to Sunday) in one July. Differences between models have no error bars yet.
- **Trip-replay riders aren't independent:** each moment has 100 riders in the same conditions, so the effective sample is smaller than 37,600. The main gaps (7.65% vs. 3.99%) are large, but small gaps (for example 4.89% vs. 4.77%) shouldn't be over-read.
- **Recovery is simplified:** a failed trip costs only the walk to the nearest station that has one 15 minutes later. Real failures cost more.
- **Archive data:** irregular snapshots (10.5 minutes on average), a daily evening gap, and 40 retired stations dropped. Our own collector's evenly spaced 5-minute data may change the trend results in particular.
- **Station history uses only 10 days.** Longer history, and seasonal history, should make it more reliable but also needs to be kept up to date.
- **Summer only:** winter demand is much lower, so the problem and the gains will be smaller.
- **Small difference between files:** `build_table.py` reports slightly more test examples (122,214 at 5 minutes) than `train_forest.py` (117,367), because the latter drops stations without coordinates.

## 6. Next steps (modelling)

**Done in MP3:** calibration, the cutoff comparison, gradient boosting, the trip replay, finding where it fails, and longer trends plus station history (v2).

**SE 490:**
1. **Test on several periods** (train on days 1 to n, test on day n+1, repeat; later, other months). This gives error bars, so we can say whether v2's gain is real and stable.
2. **Plug forest v2 into the app:** serve it from `backend/app.py` behind the same `/recommend` response, with the 80% cutoff, the lookup table as fallback, and `model_version` recorded with each forecast.
3. **Choose the cutoff and the walk-vs-risk weight with riders:** "fewer options that almost always work, or more options that sometimes don't?" Then rerun the replay with their answers.
4. **Add input groups one at a time** (experiments A–F from the literature review): weather (Environment Canada hourly), events, and trip flows (Toronto's open trip data shows where bikes are heading). Measure each against v2.
5. **Improve the dock model:** station history by day type (weekday vs. weekend) and closeness to leisure destinations, since dock failures cluster at the waterfront on weekends.
6. **Make the replay more realistic:** a higher cost for failures, riders who check again, and real walking routes (openrouteservice).
7. **Add a count model** (predicting the number of bikes, scored with MAE), alongside the probability model, as planned in the literature review.
8. **Retrain on our own 5-minute data** once the collector has a season of it, and check whether short-term trends then matter more.
9. **Try advanced models only if the steps above leave a clear gap:** a queueing model (Gast et al.), a sequence model if trends start to matter, a graph model if neighbour inputs help but the forest can't use them fully.

**Proposed SE 491 success criterion:** on a later, unseen period of our own data, a calibrated model at a rider-chosen cutoff cuts failed "hard" bike trips by at least 40% compared with going to the nearest station that shows a bike (7.65% → 4.6% or lower in this replay), with no more than 30 seconds of extra walking on average.

## 7. How to reproduce

From the repo root, with `.venv` activated:

```powershell
pip install -r requirements.txt tzdata scikit-learn pandas matplotlib
python scripts/fetch_archive_range.py --start 2025-07-07 --end 2025-07-21   # archive data, about 230 MB
python scripts/export_neon.py                                               # needs DATABASE_URL; used for station locations
python backend/build_table.py --input data/external/archive_range.csv --output data/external/forecast_table_check.json
python scripts/train_forest.py                                              # about 25 min; writes everything in results/
```

Output files in `results/`: `model_results.csv` (Brier, wrong "go" and missed rates for every model, forecast time and group), `cutoff_sweep.csv`, `trip_replay_summary_{bike,dock}.csv`, `trip_replay_{bike,dock}.csv` (every replayed trip), `failures_by_station_*.csv`, `failures_by_hour_*.csv`, `feature_importance.csv`, `feature_importance_v2.csv`, `reliability_15min.png`.
