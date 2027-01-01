# Traffic speed forecasting

`forecasting/` trains and evaluates models that forecast the speed at each sensor 15, 30, 60 and 120 minutes ahead. It uses the cleaned PEMS-BAY readings from the [data pipeline](data-pipeline.md).

The models are trained on San Francisco Bay Area freeways in 2017. They are **not validated for Thrissur** and must not be used there. See the [model card](model-card.md) for the intended use.

This document describes the baselines and the models based on trees. Neural networks were later compared on the same targets, and the Transformer among them now makes the forecasts in the Forecast Center. See [deep-learning.md](deep-learning.md).

## Commands

The package has its own virtual environment. Commands are for PowerShell and start from the project root.

```powershell
py -3.12 -m venv .venv-forecasting
.\.venv-forecasting\Scripts\python.exe -m pip install -r forecasting\requirements-dev.txt
.\.venv-forecasting\Scripts\python.exe -m forecasting run
```

The Parquet files of the data pipeline must exist. PostgreSQL is needed for [`replay`](#replay) only. `run` executes these stages in order, and each is also a command of its own:

| Stage | Purpose |
| --- | --- |
| `prepare` | Count the windows of each period |
| `audit` | Check that forecasts cannot use the future |
| `tune` | Choose parameters on blocks of the training period |
| `train` | Train every model |
| `validate` | Compare models, select one and calibrate its intervals |
| `test` | Score all models on the test period, once |
| `explain` | Calculate SHAP values of the selected model |
| `package` | Save the selected model and check the saved copy |
| `report` | Write the evaluation report |

Finished steps are stored and skipped when a command is repeated, so an interrupted run continues where it stopped. Tuning continues with the next trial. A change to the settings, the features, the model version or the data starts a new run. Code changes that alter results without changing any of these need a new `MODEL_VERSION` in `forecasting/config.py`.

The test period can be scored by one run only. A second run on the same data is refused, because choices made after seeing test results make them too optimistic. `--allow-retest` overrides this.

### Output

Everything is written below `data/forecasting/`, which Git ignores.

| Path | Content |
| --- | --- |
| `report/evaluation.md` | Evaluation report with charts; `evaluation.json` and `sensor-metrics.csv` hold the figures |
| `models/speed-forecast-1.0.0/` | Selected model |
| `runs/<run>/` | Stored steps, all trained models and their forecasts |
| `mlflow.db`, `mlartifacts/` | Parameters, metrics, data version and files in MLflow |
| `report/replay.json` | Row counts, size and errors of the stored forecasts |
| `logs/forecasting.log` | Progress, durations and peak memory |

To browse the tracked runs on this computer only:

```powershell
$env:MLFLOW_DISABLE_TELEMETRY = "true"
.\.venv-forecasting\Scripts\mlflow.exe ui --host 127.0.0.1 --port 5000 --backend-store-uri sqlite:///data/forecasting/mlflow.db
```

## Windows

A window is one sensor at one forecast time. It covers the last hour of readings, including the one at the forecast time, and the two hours after it. A window is used if:

- it passes the [rule of the pipeline](data-pipeline.md#training-and-scoring), which keeps it inside one period and requires observed, non-duplicated targets;
- at least one reading of the last hour is usable;
- the training data gives the sensor a free-flow speed.

| Period | Dates (UTC) | Windows |
| --- | --- | --- |
| Training | 1 January to 8 May 2017 | 11,207,919 |
| Validation | 8 May to 26 May 2017 | 1,619,569 |
| Test | 26 May to 1 July 2017 | 3,257,051 |

317 of the 325 sensors are forecast. Every model and baseline is scored on the same windows at all four horizons, without sampling.

Only observed, non-duplicated readings are used, whether as target, as input or from a neighbouring sensor. Filled readings are left out of the inputs too: a gap is filled only if it turns out to be short, so a filled value would reveal something about the future.

## Features

All 49 features are known at the forecast time.

| Group | Content |
| --- | --- |
| Recent speed | Latest reading and its age, readings of the last hour, averages over 15, 30 and 60 minutes, spread, minimum, maximum, number of readings, change over 15, 30 and 55 minutes |
| Same time earlier | Speed yesterday and last week, at the forecast time and at the target time, averaged over 25 minutes |
| Calendar | Local hour, weekday, weekend and US federal holiday of the target time |
| Training statistics | Free-flow speed, and the average speed for the time of the week at the forecast time and the target time |
| Neighbours | For up to three upstream and three downstream sensors: speeds, average, ratio to free flow, change over 15 minutes and the share that is missing |
| Sensor | Number of lanes |

**Local time.** Yesterday and last week refer to the same time on the local clock, also across the change to daylight saving time.

**Neighbours.** Connections in the dataset follow the direction of travel. Connections between the two directions of one freeway are ignored. 24 sensors have no upstream and 14 no downstream neighbour.

**Training statistics.** Validation and test forecasts use statistics from the whole training period. Inside the training period, a forecast uses only the weeks before its own, because its target would otherwise be part of its own input. Training therefore starts after the first 28 days.

## Models

Each model has one version per horizon and learns the change from the latest speed.

| Model | Details |
| --- | --- |
| Last value | Latest usable speed of the last hour |
| Same time last week | Reading at the target time seven days earlier |
| Weekday-time average | Average training speed for the weekday and time |
| Ridge regression | Standardised inputs, missing values replaced by the average |
| Random Forest | 100 trees, at least 20 windows per leaf |
| LightGBM, XGBoost | Tuned with Optuna |

If a baseline has no value for a window, the next best one takes its place, so that no window is left out.

### Sampling

Neighbouring windows are nearly identical, and all training windows together would need more memory than a typical laptop has free. Samples are drawn at random from the 8,767,800 training windows after the first 28 days:

| Use | Windows |
| --- | --- |
| Ridge regression, LightGBM, XGBoost and the interval models | 1,000,000 |
| Random Forest, which needs more memory and time | 250,000 |
| Tuning, for each block | 200,000 for training and 150,000 for scoring |
| SHAP values | 10,000 from all and 10,000 from congested validation windows |

Data is stored as `float32` and forecasts are made in parts of 150,000 windows. Peak memory was 2.1 GB. A complete run took about 4.5 hours on an 8-core laptop, of which 3.8 hours were tuning. Training the final models took 5 seconds for ridge regression and 3 to 5 minutes for each of the others.

### Tuning

Parameters are compared on the last three two-week blocks of the training period. Each block is scored by models trained on the time before it. LightGBM and XGBoost get 20 trials each, and weak trials stop early. The score is the error relative to the last value, averaged over the horizons. Validation and test data are not used.

The number of trees comes from early stopping within these blocks, with a limit of 800. Several models reach that limit, so more trees might lower the error slightly.

### Selection

The model with the lowest validation error, averaged over the horizons, is selected. Models are not trained again with the validation data, because the intervals are calibrated on it.

### Prediction intervals

Two LightGBM quantile models forecast the 10% and 90% limits. The limits are then widened or narrowed so that 80% of the validation targets lie inside them (conformalized quantile regression). The correction depends on whether traffic is congested, slowed or free at the forecast time.

## Results

Mean absolute error on the test period, in km/h:

| Model | 15 min | 30 min | 60 min | 120 min |
| --- | --- | --- | --- | --- |
| Last value | 2.62 | 3.58 | 5.01 | 7.36 |
| Same time last week | 4.60 | 4.60 | 4.60 | 4.60 |
| Weekday-time average | 4.21 | 4.21 | 4.22 | 4.22 |
| Ridge regression | 2.48 | 3.10 | 3.59 | 3.86 |
| Random Forest | 2.24 | 2.79 | 3.21 | 3.45 |
| LightGBM | 2.13 | 2.63 | 2.99 | 3.23 |
| **XGBoost (selected)** | **2.13** | **2.62** | **2.99** | **3.23** |

XGBoost is 19%, 27%, 29% and 24% better than the best baseline. The 95% intervals, which resample whole days, stay above 17%. Its validation error of 2.757 km/h is almost equal to the 2.760 km/h of LightGBM, so either would serve.

Results in congested periods are weaker:

- The error of XGBoost is 7.9, 11.2, 13.7 and 15.1 km/h. At 120 minutes it is only 8% better than the weekday-time average, with a 95% interval of 4% to 11%.
- Ridge regression has a slightly lower root mean squared error than XGBoost in congested periods at every horizon. XGBoost has the lower mean absolute error.
- The intervals contain 76%, 74%, 71% and 70% of the speeds, short of 80%. Over all windows they contain 79% to 80%.

Congested periods are defined by the actual speed at the target time, which is unknown when a forecast is made. Unexpected congestion is therefore always underestimated in this group. For windows that are already congested at the forecast time, the intervals contain 78% to 79%.

The evaluation report has all metrics, including weekday peak hours, single sensors and residuals.

### Comparison with published results

Published deep learning models reach roughly 1.4, 1.7 and 2.1 mph at 15, 30 and 60 minutes. XGBoost reaches 1.32, 1.63 and 1.86 mph. The figures are not directly comparable: the published protocols use other periods, include every sensor and treat missing readings differently.

Because the 60-minute result is better than the published one, it was examined for leakage:

- All leakage checks below pass.
- The advantage comes from daily and weekly history, which the usual protocol of one hour of input does not include. In a side comparison on 150,000 validation windows, a small LightGBM model without this history had errors of 1.51, 2.02 and 2.63 mph, against 1.40, 1.71 and 1.93 mph with it.
- Scoring the saved model separately, directly from the Parquet files at 300 random test times, gave 1.37, 1.67 and 1.90 mph.

### Congestion levels

`levels` scores the same stored forecasts of the test period by [congestion level](alerts.md#congestion-levels). No model is trained, selected or run again. The level of a forecast comes from the forecast speed and the free-flow speed of the training period.

```powershell
.\.venv-forecasting\Scripts\python.exe -m forecasting levels
```

It takes about 15 seconds, writes `report/levels.json` and `report/levels.md` below `data/forecasting/`, and stores the results in `traffic.forecast_level_results`. The replay must have been loaded before.

Recall is the share of the observed readings of a level that were forecast with it. The average gives every level the same weight. Of the simple methods, the one with the best average on the validation period is the baseline:

| | Severe | Congested | Slow | Free | Average | All correct |
| --- | --- | --- | --- | --- | --- | --- |
| **15 min**, model | 83.6% | 60.7% | 60.8% | 98.7% | 75.9% | 94.7% |
| Last value | 82.8% | 56.3% | 58.8% | 97.8% | 73.9% | 93.7% |
| **30 min**, model | 73.5% | 53.3% | 54.9% | 98.2% | 70.0% | 93.4% |
| Last value | 72.6% | 45.0% | 49.7% | 96.8% | 66.1% | 91.6% |
| **60 min**, model | 66.3% | 48.3% | 50.1% | 98.0% | 65.7% | 92.5% |
| Same time last week | 66.8% | 41.2% | 42.2% | 95.8% | 61.5% | 89.9% |
| **120 min**, model | 62.9% | 45.7% | 45.5% | 97.9% | 63.0% | 91.9% |
| Same time last week | 66.8% | 41.2% | 42.2% | 95.8% | 61.5% | 89.9% |

The share of all correct forecasts says little, because 87% of the readings are free and every method gets those right. The difference of the averages, with 95% intervals from resampling whole days, is 1.4 to 2.4 points at 15 minutes, 2.9 to 4.8 at 30 and 2.0 to 7.2 at 60. At 120 minutes it is −0.8 to 4.3, so the model is **not clearly better** there. At 60 and 120 minutes it finds fewer severe readings than the baseline, because it leans towards medium speeds when it is unsure.

Congested and severe together, below 70% of free flow:

| | 15 min | 30 min | 60 min | 120 min |
| --- | --- | --- | --- | --- |
| Found by the model | 86.5% | 79.9% | 75.2% | 72.6% |
| Found by the baseline | 85.2% | 76.0% | 70.7% | 70.7% |
| Correct congestion forecasts of the model | 89.9% | 86.3% | 84.6% | 83.6% |
| Correct congestion forecasts of the baseline | 85.2% | 76.0% | 68.6% | 68.6% |

Confusion matrices of the model as shares of each observed level (rows add up to 100%):

| 15 min, observed | Severe | Congested | Slow | Free |
| --- | --- | --- | --- | --- |
| Severe | 83.6% | 13.1% | 2.4% | 0.9% |
| Congested | 12.2% | 60.7% | 21.6% | 5.6% |
| Slow | 1.4% | 8.8% | 60.8% | 29.1% |
| Free | 0.0% | 0.1% | 1.2% | 98.7% |

| 120 min, observed | Severe | Congested | Slow | Free |
| --- | --- | --- | --- | --- |
| Severe | 62.9% | 21.7% | 8.8% | 6.6% |
| Congested | 10.8% | 45.7% | 28.5% | 15.0% |
| Slow | 2.2% | 9.0% | 45.5% | 43.3% |
| Free | 0.1% | 0.3% | 1.7% | 97.9% |

Most errors are one level apart. The Forecast Center shows the matrix of every horizon, and `levels.md` has the numbers of readings for the model and the baseline.

## Leakage checks

The `audit` stage runs before any training and stops the run if a check fails. The tests repeat the checks on artificial data.

| Check | Method |
| --- | --- |
| Features ignore the future | All readings after a forecast time are replaced by random values. No feature may change. |
| Statistics use training data only | Validation and test readings are replaced by random values. No statistic may change. |
| No skill without a signal | A model trained on shuffled targets must not beat the last value. |

## Replay

`replay` runs the saved model for past times of the test period and stores the forecasts with their 80% intervals in PostgreSQL, together with the speeds observed afterwards. The API and the Forecast Center page read them from there. Nothing is trained or tuned, and the evaluation report is not changed.

```powershell
.\.venv-forecasting\Scripts\python.exe -m forecasting replay --estimate
.\.venv-forecasting\Scripts\python.exe -m forecasting replay
```

`--estimate` prints the expected number of rows and size without using the database. `replay` applies the Alembic migrations and needs the output of `data_pipeline load`. It is not part of `run`.

### Issue interval

The interval between two forecasts determines the size of the database:

| Interval | Forecasts | Approximate size |
| --- | --- | --- |
| 5 min | 13.1 million | 1.5 GB |
| 15 min | 4.4 million | 500 MB |
| **30 min** | **2.2 million** | **250 MB** |
| 60 min | 1.1 million | 125 MB |

30 minutes was chosen. It follows the build-up of a peak and keeps the load at about two minutes. There are 1,731 issue times from 25 May 2017 20:30 to 30 June 2017 21:30 local time. The value is `ISSUE_INTERVAL_MINUTES` in `forecasting/replay.py`.

### Stored data

| Table | Rows | Content |
| --- | --- | --- |
| `traffic.forecast_runs` | 1 per model | Model version, data version, issue interval, evaluation results and main factors |
| `traffic.forecast_sensors` | 317 | Free-flow speed used by the model |
| `traffic.speed_forecasts` | 2,177,348 | Issue time, target time, horizon, forecast, interval and later observed speed |
| `traffic.observed_speeds` | 273,854 | Usable readings per sensor and hour |
| `traffic.forecast_level_results` | 1 | Results by congestion level, written by `levels` |

The tables take 285 MB including their indexes. The figures are for XGBoost. The forecasts of the [chosen neural network](deep-learning.md#forecast-center) are a second run of the same size. The Forecast Center shows the run that was loaded last.

- **Only earlier data.** Each forecast uses readings up to its issue time and statistics of the training period. A test compares stored forecasts with those made from data that ends at the issue time.
- **Observed speeds.** Filled, invalid, missing and duplicated readings are stored as empty values, never as observed speeds.
- **Evaluated forecasts.** `evaluated` marks the 2,170,804 forecasts that belong to the windows of the evaluation. The others were made for sensors without a usable reading at some target time.
- **Free-flow speed.** The model uses the training period. Traffic Analytics uses the whole period, which includes later data, so the two values can differ slightly.
- **Repeated loads.** One transaction updates changed rows, adds missing ones and removes those no longer present. A second load changes nothing.

### Agreement with the evaluation

After loading, the errors are calculated from the stored rows and compared with the evaluation report:

| Horizon | Error stored | Error in the report | Coverage stored | Coverage in the report |
| --- | --- | --- | --- | --- |
| 15 min | 2.125 km/h | 2.126 km/h | 79.9% | 79.8% |
| 30 min | 2.614 km/h | 2.622 km/h | 79.8% | 79.7% |
| 60 min | 2.982 km/h | 2.989 km/h | 79.4% | 79.2% |
| 120 min | 3.218 km/h | 3.228 km/h | 78.8% | 78.7% |

The report scores a forecast every five minutes, 3,257,051 windows per horizon. The replay holds every sixth of them, 542,701 per horizon. This is the only cause of the difference: the forecasts saved during the evaluation, limited to the same half-hour times, cover identical windows, differ by at most 0.00001 km/h and have the same errors.

## Using the saved model

```python
from pathlib import Path
from forecasting.registry import Forecaster

forecaster = Forecaster(Path("data/forecasting/models/speed-forecast-1.0.0"))
forecasts = forecaster.forecast(speeds)
```

`speeds` is a table of km/h with one row every five minutes, a time index with a time zone and one column per sensor ID. Forecasts start from its last row. Eight days of history supply all inputs. Missing, zero, filled and duplicated readings must be empty. The result has one row per sensor and horizon with the speed and the lower and upper limits of the 80% interval.

`model.json` in the model folder lists the version, features, data version, parameters, metrics and checksums. Load models from trusted places only.

## Limitations

- The data covers six months of one region. No season is seen twice, and the test period of five weeks is in early summer.
- Copied days are detected with hindsight. In live use, recently copied readings might not be recognised in time.
- Validation data serves model selection and interval calibration, so intervals are slightly narrower on new data.
- Sensors without a free-flow speed from the training period cannot be forecast.
- Incidents, roadworks, weather and events are not inputs. Holidays are US federal holidays only, and the training period has few of them.
- Forecasts minimise the absolute error. They lean towards the usual course of traffic and react late to unusual congestion.
