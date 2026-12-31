# Unusual traffic

CityFlow finds unusual traffic in two separate sources: a replay of freeway readings from the San Francisco Bay Area in May and June 2017, and simulated days in central Thrissur. The Incident Center at `/incidents` shows the results.

An alert says that traffic differed from what is normal at this place and time, or that a sensor failed. **The cause is unknown.** An alert is not an accident report, and neither source shows present traffic.

## Commands

The package `alerts/` uses the environment of the [forecasting package](forecasting.md#commands). It needs the output of `data_pipeline run`, `simulation run` and `simulation days`, and PostgreSQL for loading.

```powershell
.\.venv-simulation\Scripts\python.exe -m simulation days
.\.venv-forecasting\Scripts\python.exe -m alerts run
```

| Command | Result | Time |
| --- | --- | --- |
| `simulation days` | Five more normal days and five days with incidents | 38 min, five days at a time |
| `simulation control` | Check that closing an almost unused road changes nothing | 6 min |
| `alerts choose` | Comparison of the methods on the validation period | 95 s |
| `alerts test` | Evaluation on the test period, once | 32 s |
| `alerts replay` | Alerts of the test period | 16 s |
| `alerts simulated` | Evaluation and alerts of the simulated days | 20 s |
| `alerts load` | Both lists in PostgreSQL | 3 s |
| `alerts report` | `data/alerts/alerts-report.md` with all tables | 1 s |

`test` refuses to run again on a test period that was already used, unless `--allow-retest` is given. `data/alerts/test-evaluations.json` records every evaluation.

## Congestion levels

`shared/congestion-levels.json` defines the levels once for Traffic Analytics, the Forecast Center, City Traffic, the alerts and the evaluation of the forecasts. The ratio is the speed divided by the free-flow speed of the place.

| Level | Ratio | Basis of the lower limit |
| --- | --- | --- |
| Free | 0.85 or more | **Assumption.** From about 0.85 on, readings become much more frequent, because the large group of free traffic begins there |
| Slow | 0.70 to 0.85 | The existing congestion limit, from the [analysis of the readings](data-pipeline.md#congestion-threshold) |
| Congested | 0.50 to 0.70 | **Assumption.** At half of the free-flow speed a road takes twice as long. The readings show no natural limit there |
| Severe | below 0.50 | |

A speed exactly at a limit belongs to the faster level. "Congested" in key figures, such as the congestion rate, means below 0.70 and therefore includes severe. In the training period, 87.7% of the readings are free, 5.6% slow, 3.0% congested and 3.7% severe. At weekday peaks these are 60.8%, 13.3%, 10.5% and 15.5%.

The maps divide the level free at 0.95 into two shades. This is a matter of display and not a further level. Stored congestion rates, forecasts and simulation results were not changed.

[forecasting.md](forecasting.md#congestion-levels) reports how well the speed forecasts predict the levels.

## Historical replay

### Data

| Period | Dates (UTC) | Use |
| --- | --- | --- |
| Training | 1 January to 8 May 2017 | Normal speeds and Isolation Forest |
| Validation | 8 to 26 May 2017 | Choice of the types of day, the limits and the method |
| Test | 26 May to 1 July 2017 | One evaluation, and the alerts on the page |

The replay goes through the readings in the order in which they arrived. The cleaned dataset cannot be used for this directly, because some cleaning rules look at later readings. The replay therefore judges each reading only with earlier ones. The two lists of usable speeds are identical. Copied days, which the pipeline found by comparing whole days, are left out, because nothing can be said about them.

### Normal speed

For each sensor, type of day and five-minute step of the day:

- **Normal speed**: median of the training period.
- **Usual spread**: median absolute deviation, times 1.4826 and at least 3 km/h.
- **Low limit**: the speed below which 5% of the readings lie. The chart shows it as "Rarely slower than".
- **Usual congestion**: share of the readings below the congestion limit.

Medians hardly react to single incidents in the training period. Readings of ten minutes before and after are included. A step with fewer than 30 readings has no normal speed. The types of day are Monday to Thursday, Friday, Saturday, and Sunday with public holidays. They describe the validation period better than only weekdays and weekends, with a mean distance of 3.74 against 3.85 km/h.

### Kinds of alerts

| Kind | Meaning |
| --- | --- |
| Sudden speed drop | The speed is far below normal and has lost a large part within 30 minutes |
| Congestion at an unusual time | The speed is far below normal and below the congestion limit, at a time at which the place was hardly ever congested |
| Missing sensor data | No usable reading for 20 minutes |
| Stuck sensor | The same value for more than an hour, except in steady night traffic, as in the [cleaning rules](data-pipeline.md#flat-readings) |

Missing and stuck readings are never judged as traffic, so a failed sensor does not look like a slow road.

### Methods

1. **Rules**: a distance from the normal speed in usual spreads, a fall within 30 minutes, a largest share of usual congestion, and a number of readings in a row.
2. **Isolation Forest**: 200 trees that learned from 200,000 random readings of the training period. It scores the distance from normal, the ratio to normal and free flow, recent changes and the neighbours. No reading was labelled. The forest only judges slow readings, because an unusually fast one is no problem.
3. **Combination**: the rules together with the score. Both variants were tried: the score must confirm the rules, or a very high score is enough.

More alerts always find more events. All methods are therefore compared at the same limit of **0.15 alerts per sensor and day**, an assumption about how many alerts are still useful. 738 sets of limits were tried on the validation period. At other limits:

| Alerts per sensor and day, at most | Rules | Isolation Forest | Combination |
| --- | --- | --- | --- |
| 0.05 | 48.7% | 5.8% | 47.4% |
| 0.10 | 59.8% | 16.7% | 57.9% |
| **0.15** | **65.2%** | 28.7% | 65.5% |
| 0.20 | 70.9% | 34.9% | 70.9% |

The combination found 0.3 points more than the rules. A more complicated method must find at least one point more, so the **rules** were chosen. This condition was set after the validation results were known and before the test period was used. Rules can also be explained in a sentence. The chosen limits are 6 usual spreads below normal, a fall of 20%, at most 2% usual congestion, and 3 readings in a row.

### Artificial events

The dataset has no list of real incidents. Slowdowns of known place, time and size were therefore added to copies of the readings in memory. They are never written to a file or the database.

- Sizes: small, medium and large, with a loss of 25%, 45% and 70% of the speed
- Lengths: 15, 30, 60 and 120 minutes
- Start: sudden, or growing over 30 minutes
- At most one event for each sensor and day, between 06:00 and 22:00 local time, with every combination equally often
- Fixed seeds, different for validation and test

An event counts as found if an alert is raised at its sensor during the event or up to ten minutes later. An event that overlaps an alert of the unchanged readings proves nothing and is not judged. This was the case for 390 events with the rules, so the number of judged events differs slightly between the methods.

Results on the test period with two copies and 11,331 sensor days:

| Method | Events | Found | Median delay | Mean delay | Alerts per sensor and day |
| --- | --- | --- | --- | --- | --- |
| **Rules** (chosen) | 22,724 | 66.0% | 15 min | 20.0 min | 0.141 |
| Isolation Forest | 22,757 | 28.7% | 10 min | 17.9 min | 0.110 |
| Combination | 22,709 | 66.2% | 15 min | 19.9 min | 0.144 |

| Size | Rules | Isolation Forest | Combination | Median delay of the rules | Mean delay of the rules |
| --- | --- | --- | --- | --- | --- |
| Small, 25% | 39.8% | 0.3% | 39.8% | 15 min | 20.9 min |
| Medium, 45% | 72.5% | 3.6% | 72.6% | 15 min | 21.4 min |
| Large, 70% | 85.7% | 82.4% | 86.3% | 15 min | 18.3 min |

| Found by the rules | 15 min | 30 min | 60 min | 120 min |
| --- | --- | --- | --- | --- |
| Small | 33.7% | 32.3% | 45.0% | 48.2% |
| Medium | 41.2% | 78.5% | 83.3% | 87.5% |
| Large | 78.3% | 87.0% | 87.5% | 90.0% |

Sudden events were found in 80.2% of the cases, growing ones in 51.8%. The number of alerts per sensor and day is the same for all sizes, because it is measured without artificial events. The results on validation (65.2% and 0.139) and test agree, so the limits were not fitted too closely.

The delay cannot be less than 15 minutes, because the rules need three readings and a reading is known at the end of its five minutes. The forest found hardly any small and medium events. It has to separate rare readings without knowing which ones matter, and within the accepted number of alerts only extreme readings are left.

Artificial sensor faults, 40 of each length:

| Fault | 15 min | 30 min | 60 min | 120 min | 6 hours |
| --- | --- | --- | --- | --- | --- |
| Missing data | 0% | 100% | 100% | 100% | 100% |
| Stuck value | 0% | 0% | 70% | 62.5% | 95% |

Shorter faults than the limits cannot be found. Stuck values in steady night traffic are not reported on purpose.

### What the results do not show

- **Artificial events are easier than, or different from, real incidents.** They have a regular shape, affect one sensor, and do not spread. Real incidents can be weaker, irregular, or hidden in usual congestion. The shares do not apply to real incidents.
- **The share of correct alerts is unknown.** Without artificial events, the rules raise 0.141 alerts per sensor and day. These can be real unusual traffic, such as incidents, roadworks or events, or chance. Without a list of incidents this cannot be decided.

### Groups

Slow traffic often reaches the sensors before it a few minutes later. On the validation period, 23.0% of the neighbours of a sensor with an alert had an alert within 15 minutes, against 0.8% of randomly chosen sensors. A new alert therefore joins that of a direct neighbour, or of the same sensor, if the earlier one is still open or ended at most 15 minutes before. On the test period, 1,593 alerts of single sensors became 858 groups. Sensor faults are only grouped if they begin at the same moment, and never with traffic.

### Severity

| Severity | Slow traffic | Sensor fault |
| --- | --- | --- |
| High | Severe for 30 minutes, or severe with at least 3 congested places | 24 hours or more |
| Medium | Severe, congested for 30 minutes, or at least 3 congested places | 3 hours or more, or at least 10 sensors |
| Low | All others | All others |

These limits are assumptions, defined in `alerts/describe.py`.

### Alerts on the page

The rules give 964 alerts in the test period: 732 sudden drops, 126 times of congestion at an unusual time and 106 stuck sensors. 362 have high, 422 medium and 180 low severity. No sensor lost its data for 20 minutes, as the longest gap in this period is 5 minutes. Each alert has a first place, a start, the time at which it was noticed, an end, a severity, a reason in words and the speeds for the chart. The end, the length and the severity were added after the alert ended. Whether and when an alert was raised never depends on later readings.

### Checks for leakage

- Changing every reading after the training period does not change the normal speeds.
- Changing later readings does not change the indicators of earlier ones. `choose` checks both on the real data and stops if one fails.
- Tests cut the readings at several times and compare the alerts found up to there.
- Tests change the test period and get the same choice.

## Simulated days

The incidents on simulated days have a known place and time, unlike those in the historical readings. All values come from the [traffic simulation](simulation.md) and are **not measurements**.

### Days

| Days | Seeds | Use |
| --- | --- | --- |
| Normal | 101 to 105 | The simulated weekday of City Traffic, used again |
| Normal | 106 to 110 | Added for this purpose |
| With incidents | 201 to 205 | Three incidents each, never part of what is normal |

`simulation/incidents.toml` defines the days. Each day with incidents has one in the morning, one at noon and one in the evening. Place, start and length are drawn with a fixed seed, on roads with little, medium and much traffic. There are three kinds:

- **Blocked lane**: a vehicle of 7 m stands in the left lane of a road with several lanes, so others can pass it.
- **Blocked direction**: the same vehicle stands in the only lane of one direction.
- **Slow section**: at most 5 km/h, for example because of water on the road.

### Method

The simulation gives one value for each road and 15 minutes. A road is judged if at least 5 vehicles used it. Its normal speed is the median of the normal days at that time. An alert needs all of the following:

- The speed is below 85% of free flow, at least 3 usual spreads and at least 20% below normal.
- It is a smaller share of the normal speed than on any of the normal days at this road. Short roads at signals and stops fluctuate far more than others.
- This holds for 2 intervals in a row.
- The speed fell by 20% within 30 minutes, or the road is congested although it hardly ever is at that time.

The limits come from normal days only. Each of the ten days was judged by the nine others, so every alert there is false. Of the limits with at most 2 false alerts per day in the whole area, those that found most artificial slowdowns on copies of these days were taken. They found 45% of them and gave 1.4 false alerts per day. A first version without the second and third condition gave 19 to 150 false alerts per normal day and was replaced before the days with incidents were judged.

### Number of normal days

| Normal days | False alerts per day | Standard error |
| --- | --- | --- |
| 3 | 3.73 | 0.72 |
| 5 | 2.13 | 0.60 |
| 7 | 1.87 | 0.54 |
| 9 | 1.40 | 0.56 |

**Five days are not enough**: with them the false alerts are above the accepted 2 per day. Ten are used. The differences between 5, 7 and 9 days are within the range of chance, and the number is still falling at 9, so more days could help further.

### Results

**7 of 15 incidents were found and 8 missed. 10 of the 17 alerts belong to no incident**, which is 2 per day.

| Kind | Found | Missed |
| --- | --- | --- |
| Blocked direction | 4 | 1 |
| Slow section | 2 | 3 |
| Blocked lane | 1 | 4 |

| Day | Incident | Start | Length | Lowest speed, share of normal | Result |
| --- | --- | --- | --- | --- | --- |
| 201 | Blocked lane | 09:10 | 40 min | 66% | Found after 50 min |
| 201 | Blocked direction | 13:05 | 60 min | 0% | Found after 55 min |
| 201 | Slow section | 18:00 | 60 min | 83% | Missed |
| 202 | Blocked direction | 08:45 | 20 min | 4% | Missed |
| 202 | Slow section | 13:05 | 40 min | 84% | Missed |
| 202 | Blocked lane | 17:50 | 20 min | 100% | Missed |
| 203 | Slow section | 09:25 | 20 min | 81% | Missed |
| 203 | Blocked lane | 13:20 | 40 min | 100% | Missed |
| 203 | Blocked direction | 17:35 | 60 min | 5% | Found after 25 min |
| 204 | Blocked lane | 08:00 | 60 min | 99% | Missed |
| 204 | Blocked direction | 13:15 | 60 min | 7% | Found after 30 min |
| 204 | Slow section | 18:00 | 20 min | 8% | Found after 30 min |
| 205 | Blocked direction | 09:15 | 40 min | 5% | Found after 30 min |
| 205 | Slow section | 13:00 | 40 min | 22% | Found after 30 min |
| 205 | Blocked lane | 17:55 | 60 min | 98% | Missed |

- An incident counts as found if an alert at its road, or at a road that meets it, is raised after its start and begins at most 30 minutes after its end. All 7 were found at their own road.
- Seven of the eight missed incidents hardly changed the average speed of their road: it stayed at 81% of normal or more. Vehicles passed the obstacle, or the slow direction is hidden, because a value covers both directions.
- The missed blocked direction on day 202 lasted 20 minutes and shows in too few intervals.
- With values for 15 minutes and two intervals in a row, a delay of less than 25 minutes is hardly possible.

These incidents are simpler than real ones, and drivers in the simulation react in a simplified way. The results describe the method on this simulation and not in Thrissur.

### Closing an almost unused road

`simulation control` closes a road that hardly anybody uses, from 17:00 to 18:00, on the corrected road network. No key figure changed clearly:

| | 3 seeds | 5 seeds |
| --- | --- | --- |
| Vehicles on the closed road before, average | 0.3 | 0.8 |
| Travel time | +12.6 ± 10.1 s | −7.5 ± 19.9 s |
| Delay | +11.5 ± 9.9 s | −6.8 ± 18.7 s |
| Standing vehicles | +15 ± 14 | −8 ± 27 |
| Roads with a clear difference | 79 of 1,714 | 48 of 1,714 |

± is the standard deviation between the seeds. After the first run with 3 seeds, the check was repeated with 5, because +12.6 s seemed large for such a road. The least used road is another one with 5 seeds. The opposite signs and a test that no figure passes fit chance. Single roads also pass the test by chance: 48 of 1,714 are 2.8%, and a test at 95% lets up to 5% pass.

The check has a second result: one changed route is enough to change the average travel time by 10 to 20 seconds. Smaller effects of a closure cannot be recognised with so few repetitions.

## Storage

Migration `0009` adds:

| Table | Content |
| --- | --- |
| `alerts.sources` | Method, limits, evaluation and version of each source |
| `alerts.alerts` | One row for each alert with its source, times, places, reason, figures, speeds for the chart and status |
| `alerts.status_changes` | Every change of a status with time and optional note |
| `traffic.forecast_level_results` | Results of the forecasts by congestion level |

- `source` is `historical_replay` or `simulated`. The database refuses a simulated alert with a date and a historical one with a simulated day.
- Each alert has a key made of its kind, first place and start. Loading twice adds nothing and keeps every status.
- An alert that is no longer found is removed. If its status was changed before, it stays and is marked as outdated.
- Artificial events are never stored.

## Status

An alert is new, confirmed, dismissed or closed. Every status can be changed to every other one, with an optional note of up to 500 characters. The history keeps all changes. **There are no user accounts**, so it is unknown who made a change, and everyone who can reach the API can make one. "Confirmed" means that somebody regards the alert as unusual traffic. It is not used to improve the detection.

See [architecture.md](architecture.md) for the endpoints.

## Limitations

- Thresholds, levels, severity and the accepted number of alerts are assumptions and not agreed with an operator.
- The normal speeds come from January to early May. The test period is in early summer, so a change of season can look unusual.
- Public holidays count like Sundays, and the training period has few of them.
- Usual congestion that is worse than normal is only found if the speed falls quickly or far enough.
- A place where incidents happen often has them in its normal speed.
- The detection was not tested on a stream of present data.
- The simulated results rest on 15 incidents and are too few for exact shares.
