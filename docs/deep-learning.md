# Neural networks for speed forecasts

`deep_learning/` trains three small neural networks that forecast the speed at each sensor 15, 30, 60 and 120 minutes ahead, and compares them with the [existing models](forecasting.md) on the same targets.

**Result.** The Transformer has a clearly lower average error than XGBoost on the validation period, by 1.8%, and on the test period, by 2.0%. It therefore makes the forecasts in the Forecast Center. The advantage is small, about 0.05 km/h, and its root mean squared error is slightly higher.

Like the other models, the networks are trained on San Francisco Bay Area freeways in 2017 and are **not validated for Thrissur**. See the [model card](model-card.md).

## Commands

The package has its own virtual environment. It needs the Parquet files of the data pipeline and a finished run of `forecasting`. Commands are for PowerShell and start from the project root.

```powershell
py -3.12 -m venv .venv-deeplearning
.\.venv-deeplearning\Scripts\python.exe -m pip install -r deep_learning\requirements-dev.txt
.\.venv-deeplearning\Scripts\python.exe -m deep_learning run
```

| Command | Purpose |
| --- | --- |
| `trial` | Measure time and memory of short training runs; not part of `run` |
| `audit` | Check that the inputs cannot use the future |
| `tune` | Compare a small set of settings on validation data |
| `train` | Train every network with three seeds |
| `validate` | Compare the networks with XGBoost and choose the model |
| `test` | Score all networks on the test period, once |
| `measure` | Measure size and speed |
| `report` | Write `report/comparison.md` and `comparison.json` |
| `load` | Store the comparison of all models in PostgreSQL; not part of `run` |
| `replay` | Store the forecasts of the chosen network for the Forecast Center, with the comparison; not part of `run` |

Everything is written below `data/forecasting/deep-learning/`, which Git ignores. Finished steps are skipped when a command is repeated.

### Processor and graphics card

`requirements.txt` installs the official PyTorch build for processors, because the computer used has no NVIDIA graphics card. The code runs on the processor only. Using a graphics card needs another PyTorch build and changes to the code.

### Interrupting a run

A checkpoint is saved after every epoch and holds the weights, the state of the optimiser, the best epoch and the history. The order of the windows depends only on the seed and the epoch, so a continued run ends with the same weights as one without an interruption. A test checks this. Training pauses while the computer sleeps.

## Fair comparison

| | Same as the existing models |
| --- | --- |
| Data and periods | Data version `514ec189248c`; training to 8 May, validation to 26 May, test to 1 July 2017 |
| Targets | The same windows at all four horizons: 1,619,569 for validation and 3,257,051 for the test |
| Training windows | The same 1,000,000 windows as ridge regression and the boosted trees |
| Missing data | Only observed, non-duplicated readings are used |
| Training statistics | Usual and free-flow speed; within the training period only from earlier weeks |
| Metrics and intervals | The same functions, including the calibration on validation data |

The stored forecasts of the existing models are read from their files. Nothing about them was trained or forecast again, and their errors are reproduced exactly.

Two things differ:

- **Inputs.** The networks see the sensor's own history and the time. The trees also see up to six neighbouring sensors and the number of lanes. A network that uses the road graph is a later stage.
- **Tuning.** The trees were tuned on blocks of the training period with 20 trials each. The networks were tuned with 4 settings each, and their training was ended, on a sample of 50,000 validation windows. The validation comparison therefore favours the networks slightly. On the other 97% of the validation windows the result is the same: 2.709 to 2.711 km/h for the three runs of the Transformer, whose error there differs from the one on all windows by less than 0.001, against 2.757 km/h for XGBoost.

### History of the test period

The test period had already been used to evaluate the existing models, and their results were known when the networks were designed. All choices about the networks were made on validation data. The finished networks were then scored on the test period once, and a second run with other settings is refused. Even so, the test results are less independent than those on data that nobody has seen.

## Inputs

Each window becomes a sequence of 36 steps of five minutes, from 55 minutes before the forecast time to 120 minutes after it. Steps after the forecast time hold no reading. They only contain what is known in advance.

| Input | Steps |
| --- | --- |
| Reading of the sensor | Up to the forecast time |
| Speed yesterday and a week earlier at the same local time, averaged over 25 minutes | All |
| Usual speed for the time of the week, from training data | All |
| Latest usable speed and free-flow speed | The same value at all steps |
| Whether each of the four speeds above is known | All |
| Time of day and of the week, weekend, US federal holiday, position in the sequence | All |

Speeds are given as the difference from the latest speed, and the networks forecast the change from it, like the other models.

**Scaling.** Averages and spreads come from 200,000 training windows. A missing value becomes zero after scaling and is marked as unknown.

**Leakage.** `audit` replaces all readings after six forecast times by random values and rebuilds all statistics and inputs. None of 1,141,380 values changed, and all six times reacted to a change of the present reading. The saved networks also repeated 406,944 stored validation forecasts exactly after the later readings had been replaced.

## Networks

| Network | Structure | Parameters |
| --- | --- | --- |
| GRU | One recurrent layer of width 64 that reads the sequence in order | 16,716 |
| Temporal convolution | Four blocks of two causal convolutions with dilations 1, 2, 4 and 8, width 64 | 100,748 |
| Transformer | Two attention layers with four heads, width 64 | 71,308 |

Each network answers all four horizons at once from its state at the target step.

**Loss and intervals.** The networks learn the 10%, 50% and 90% quantiles with the quantile loss. The middle one is the forecast. The network gives the distances to the two limits, which are always positive, so the quantiles cannot cross. Changes are divided by their usual size at each horizon, so that long horizons do not dominate. Missing targets do not count in the loss. The current rule for windows requires every target, so none is missing in this data. The limits are then calibrated in the [same way](forecasting.md#prediction-intervals) as for the trees.

**Training.** AdamW with a weight decay of 0.0001, batches of 1,024 windows, gradients limited to a length of 1, and a learning rate that falls along a cosine curve. Training ends after 6 epochs, or earlier after two epochs without a lower validation error, and the best epoch is kept. There is no dropout: a trial showed that it took about 60% of the training time, and the networks are small compared with the number of windows.

### Settings

Each network was trained with the same four settings on 200,000 windows for up to 4 epochs. The value is the error on the validation sample, averaged over the horizons, in km/h:

| Width | Learning rate | GRU | Temporal convolution | Transformer |
| --- | --- | --- | --- | --- |
| 32 | 0.001 | 3.427 | 2.884 | 3.188 |
| 32 | 0.003 | 3.042 | 2.815 | 2.879 |
| 64 | 0.001 | 3.142 | 2.821 | 2.969 |
| **64** | **0.003** | **2.912** | **2.772** | **2.807** |

The best setting is the largest width and learning rate for all three, and most final runs were best in their last epoch. Larger networks or longer training might lower the error further. This was not tried, to respect the time limit.

### Time and memory

All runs used a laptop processor with 8 cores (AMD Ryzen 7 7840U). Only the batches being used are in memory, and one thread prepares the next one.

| Step | Computing time |
| --- | --- |
| Trial runs | 9 min |
| Tuning, 12 runs | 27 min |
| Final training, 9 runs | 177 min |
| **Total** | **3.5 h** |

On the clock, the runs took 4.8 hours, because the computer went to sleep several times. The limit was 5 hours. Training times in the tables use the typical epoch, so that such pauses do not count. Peak memory was 1.4 GB in training and 2.5 GB in the evaluation. Forecasting all validation and test windows took another 34 minutes.

## Results

Test period, 3,257,051 windows per horizon. Figures of the networks are averages of three training runs that differ only in the seed, ± one standard deviation.

### Average error

Mean absolute error in km/h:

| Model | 15 min | 30 min | 60 min | 120 min |
| --- | --- | --- | --- | --- |
| Last value | 2.62 | 3.58 | 5.01 | 7.36 |
| Same time last week | 4.60 | 4.60 | 4.60 | 4.60 |
| Weekday-time average | 4.21 | 4.21 | 4.22 | 4.22 |
| Ridge regression | 2.48 | 3.10 | 3.59 | 3.86 |
| Random Forest | 2.24 | 2.79 | 3.21 | 3.45 |
| LightGBM | 2.13 | 2.63 | 2.99 | 3.23 |
| XGBoost | 2.13 | 2.62 | 2.99 | 3.23 |
| GRU | 2.14 ± 0.003 | 2.61 ± 0.002 | 2.95 ± 0.003 | 3.17 ± 0.007 |
| Temporal convolution | 2.12 ± 0.003 | 2.60 ± 0.003 | 2.93 ± 0.004 | 3.16 ± 0.008 |
| **Transformer** | 2.11 ± 0.002 | 2.57 ± 0.002 | 2.90 ± 0.005 | 3.15 ± 0.005 |

Root mean squared error in km/h:

| Model | 15 min | 30 min | 60 min | 120 min |
| --- | --- | --- | --- | --- |
| LightGBM | 4.50 | 5.88 | 6.80 | 7.28 |
| XGBoost | 4.46 | 5.85 | 6.76 | 7.27 |
| GRU | 4.55 ± 0.002 | 5.94 ± 0.006 | 6.83 ± 0.004 | 7.27 ± 0.010 |
| Temporal convolution | 4.53 ± 0.005 | 5.95 ± 0.014 | 6.84 ± 0.016 | 7.30 ± 0.006 |
| Transformer | 4.52 ± 0.005 | 5.92 ± 0.002 | 6.80 ± 0.017 | 7.28 ± 0.015 |

XGBoost keeps the lowest root mean squared error up to 60 minutes. The networks are more often close to the actual speed, but not better where errors are large.

### Comparison with XGBoost

Reduction of the mean absolute error in percent, with 95% intervals from a paired bootstrap of whole days. Errors of one day are related, so each of the 10,000 samples draws days and uses the same ones for both models. The errors of the three runs are averaged first, so the intervals cover the choice of days and not that of the seed.

| | Average | 15 min | 30 min | 60 min | 120 min |
| --- | --- | --- | --- | --- | --- |
| **Validation** | | | | | |
| GRU | 0.8 (0.5 to 1.1) | −0.6 (−0.7 to −0.4) | 0.6 (0.3 to 0.9) | 1.4 (1.0 to 1.8) | 1.4 (0.9 to 1.8) |
| Temporal convolution | 1.4 (1.1 to 1.7) | 0.5 (0.3 to 0.6) | 1.2 (0.9 to 1.5) | 1.9 (1.6 to 2.3) | 1.7 (1.4 to 2.0) |
| Transformer | 1.8 (1.5 to 2.0) | 0.6 (0.4 to 0.8) | 1.9 (1.6 to 2.1) | 2.6 (2.2 to 3.0) | 1.7 (1.2 to 2.1) |
| **Test** | | | | | |
| GRU | 0.9 (0.4 to 1.7) | −0.6 (−0.9 to −0.3) | 0.4 (−0.1 to 0.9) | 1.4 (0.8 to 2.1) | 1.9 (1.0 to 3.4) |
| Temporal convolution | 1.4 (0.9 to 2.1) | 0.3 (0.1 to 0.6) | 1.0 (0.6 to 1.4) | 1.9 (1.3 to 2.6) | 2.1 (1.3 to 3.2) |
| Transformer | 2.0 (1.4 to 2.9) | 0.6 (0.3 to 0.9) | 1.9 (1.3 to 2.5) | 2.9 (2.1 to 3.8) | 2.3 (1.3 to 3.8) |

### Congested periods

Observed speeds below 70% of free flow. Mean absolute error in km/h:

| Model | 15 min | 30 min | 60 min | 120 min |
| --- | --- | --- | --- | --- |
| XGBoost | 7.87 | 11.19 | 13.73 | 15.12 |
| GRU | 7.99 ± 0.003 | 11.21 ± 0.038 | 13.61 ± 0.063 | 14.87 ± 0.196 |
| Temporal convolution | 7.91 ± 0.020 | 11.09 ± 0.015 | 13.50 ± 0.072 | 14.84 ± 0.037 |
| Transformer | 7.90 ± 0.039 | 11.09 ± 0.013 | 13.46 ± 0.091 | 14.74 ± 0.058 |

On the test period, the Transformer is 2.0% (1.0 to 3.0) better than XGBoost at 60 minutes and 2.5% (1.6 to 3.5) at 120 minutes. At 15 and 30 minutes the difference is not clear. Errors in congestion remain about 4 to 5 times as large as overall.

### Intervals

Share of the speeds inside the 80% interval:

| Model | 15 min | 30 min | 60 min | 120 min |
| --- | --- | --- | --- | --- |
| **All windows** | | | | |
| XGBoost | 79.8% | 79.7% | 79.2% | 78.7% |
| GRU | 79.8% | 79.6% | 79.4% | 79.0% |
| Temporal convolution | 79.7% | 79.4% | 79.1% | 78.8% |
| Transformer | 79.7% | 79.5% | 79.3% | 78.9% |
| **Congested periods** | | | | |
| XGBoost | 76.3% | 73.8% | 71.2% | 69.6% |
| GRU | 76.6% | 74.5% | 73.0% | 72.6% |
| Temporal convolution | 76.7% | 74.4% | 72.8% | 72.0% |
| Transformer | 76.6% | 74.6% | 72.9% | 72.4% |

The intervals are still too narrow in congestion. Before calibration, the networks' intervals contained 80% to 82% of the validation speeds.

### Congestion levels

Share of the observed readings of each [level](alerts.md#congestion-levels) that were forecast with it:

| | Severe | Congested | Slow | Free | Average |
| --- | --- | --- | --- | --- | --- |
| **15 min** | | | | | |
| XGBoost | 83.6% | 60.7% | 60.8% | 98.7% | 75.9% |
| GRU | 83.8% | 59.7% | 60.4% | 98.7% | 75.6% |
| Temporal convolution | 84.7% | 59.5% | 60.6% | 98.7% | 75.9% |
| Transformer | 84.6% | 59.8% | 61.1% | 98.7% | 76.0% |
| **30 min** | | | | | |
| XGBoost | 73.5% | 53.3% | 54.9% | 98.2% | 70.0% |
| GRU | 74.7% | 52.6% | 54.5% | 98.3% | 70.0% |
| Temporal convolution | 76.0% | 52.5% | 54.8% | 98.3% | 70.4% |
| Transformer | 76.2% | 52.2% | 55.0% | 98.3% | 70.4% |
| **60 min** | | | | | |
| XGBoost | 66.3% | 48.3% | 50.1% | 98.0% | 65.7% |
| GRU | 68.6% | 48.4% | 49.8% | 98.1% | 66.2% |
| Temporal convolution | 69.8% | 48.2% | 50.4% | 98.1% | 66.6% |
| Transformer | 70.4% | 47.5% | 50.6% | 98.2% | 66.7% |
| **120 min** | | | | | |
| XGBoost | 62.9% | 45.7% | 45.5% | 97.9% | 63.0% |
| GRU | 65.9% | 45.5% | 45.6% | 98.1% | 63.8% |
| Temporal convolution | 66.4% | 45.5% | 45.8% | 98.1% | 64.0% |
| Transformer | 67.1% | 44.5% | 45.9% | 98.1% | 63.9% |

The Transformer finds more severe readings than XGBoost at every horizon, and fewer of the level congested. The 95% interval of the difference in the average is −0.0 to 0.2 points at 15 minutes, which is not clear, and 0.3 to 0.7, 0.8 to 1.2 and 0.7 to 1.2 points at the longer horizons.

### Size and speed

| Model | Parameters | Size | Training | Forecast of all sensors |
| --- | --- | --- | --- | --- |
| LightGBM | | 158.7 MB | 8.0 min | 72 ms |
| XGBoost | | 162.0 MB | 9.6 min | 64 ms |
| GRU | 16,716 | 0.07 MB | 9.1 min | 10 ms |
| Temporal convolution | 100,748 | 0.41 MB | 18.5 min | 15 ms |
| Transformer | 71,308 | 0.30 MB | 31.4 min | 18 ms |

Size, training and forecast of the trees include the LightGBM models for the interval. Training is one run without tuning. A forecast covers all horizons and includes the preparation of the inputs.

## Choice of the model

The rule was fixed in the code before the comparison: a network replaces XGBoost only if the 95% interval of its advantage on the validation period, averaged over the horizons, lies above zero. If several networks pass, the one with the largest advantage is used.

All three networks passed, and the Transformer had the largest advantage. It was better than XGBoost on all 19 days of the validation period. Of its three training runs, the one with seed 42 has the lowest validation error (2.707 km/h) and is saved as version 2.0.0. The test results played no part in this choice, and they confirm it.

What speaks against the change:

- The advantage is statistically clear but small. Nobody would notice 0.05 km/h in a single forecast.
- The root mean squared error is higher, by 0.04 km/h on average.
- The importance of inputs can no longer be calculated with exact SHAP values.

### Forecast Center

`replay` stores the forecasts of the chosen network with the [existing replay](forecasting.md#replay) as a run of its own. It takes about two minutes and needs another 285 MB. A second load changes nothing. If no network passes the rule, it refuses to run.

The forecasts of XGBoost stay in the database. The Forecast Center shows the run that was loaded last, so this command returns to XGBoost:

```powershell
.\.venv-forecasting\Scripts\python.exe -m forecasting replay
```

The comparison of all models is stored in `traffic.forecast_model_comparisons` for both runs. The page always names the model that makes the forecasts shown.

**Main factors.** For the network, a group of inputs is exchanged between 10,000 validation windows, and the average movement of the forecast is measured. The speeds of the last hour matter most (8.6 km/h), followed by the usual speed until the target time (2.7 km/h) and the speeds yesterday (1.4 km/h). In congested periods these are 19.9, 11.8 and 5.0 km/h. Inputs are related, so the amounts do not add up and cannot be compared with SHAP values.

## Limitations

- The reason for the advantage was not examined. The trees learn one change per horizon from 49 summary values, while the networks see whole sequences. Trees without neighbouring sensors, or with more than 800 rounds, were not trained for this comparison.
- Three seeds give only a rough idea of the spread between training runs.
- Validation data ends the training, selects the settings and the model, and calibrates the intervals.
- Exact figures can differ on another processor or with another version of PyTorch.
- All [limitations of the existing models](forecasting.md#limitations) about data, season, sensors and unusual events apply here as well.
