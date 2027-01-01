# Model card: speed-forecast 2.0.0

| | |
| --- | --- |
| Task | Speed at a freeway sensor 15, 30, 60 and 120 minutes ahead, with an 80% interval |
| Model | Transformer with two attention layers and 71,308 parameters, one network for all horizons and the interval |
| Training data | PEMS-BAY, San Francisco Bay Area freeways, 1 January to 8 May 2017 |
| Data version | `514ec189248c` |
| Inputs | A sequence of 36 steps with 17 values from recent speeds, history and the calendar; no neighbouring sensors |
| Output | km/h |
| In use | Forecast Center, as a historical replay |

Version 1.0.0, which uses XGBoost, is described [below](#version-100).

## Intended use

- Studying speed forecasts on historical PEMS-BAY data
- A reference for later models on the same data

## Uses to avoid

- **Thrissur or any other place.** The model is trained on Bay Area freeways and is not validated for Thrissur. Roads, vehicles, driving behaviour and sensors differ, and it knows only the sensors it was trained on.
- Signal control, emergency response or any decision that affects safety
- Live operation, which has not been tested
- Conclusions about traffic volume, travel time or individual vehicles, which the data does not contain

## Method

The network learns from the same one million windows as version 1.0.0. Its settings, the number of epochs and the model were chosen on the validation period of 8 to 26 May 2017, which also calibrates the interval. It replaced XGBoost because its average error on that period was clearly lower, by 1.8% with a 95% interval of 1.5 to 2.0%. Of three training runs, the one with the lowest validation error is used. Filled and duplicated readings are never used as inputs or targets. See [deep-learning.md](deep-learning.md) for details.

The networks were scored once on the test period of 26 May to 1 July 2017. That period had already been used to evaluate version 1.0.0, so these results are less independent than those on unseen data.

## Results

Test period, 3,257,051 windows at each horizon and 317 sensors:

| | 15 min | 30 min | 60 min | 120 min |
| --- | --- | --- | --- | --- |
| Mean absolute error (km/h) | 2.11 | 2.57 | 2.90 | 3.15 |
| Mean absolute error (mph) | 1.31 | 1.60 | 1.80 | 1.96 |
| Root mean squared error (km/h) | 4.52 | 5.92 | 6.78 | 7.27 |
| Mean absolute percentage error | 2.8% | 3.6% | 4.3% | 4.8% |
| Mean absolute error of version 1.0.0 (km/h) | 2.13 | 2.62 | 2.99 | 3.23 |
| Best baseline, mean absolute error (km/h) | 2.62 | 3.58 | 4.22 | 4.22 |
| Improvement over the best baseline | 19.5% | 28.2% | 31.3% | 25.3% |
| 95% interval of the improvement | 18.5 to 20.4% | 26.3 to 29.8% | 27.7 to 36.2% | 21.9 to 29.8% |
| Speeds inside the 80% interval | 79.7% | 79.5% | 79.1% | 78.8% |
| Mean width of the interval (km/h) | 6.4 | 7.7 | 8.6 | 9.3 |

Congested periods, with speeds below 70% of free flow, are 6.9% of the windows:

| | 15 min | 30 min | 60 min | 120 min |
| --- | --- | --- | --- | --- |
| Mean absolute error (km/h) | 7.91 | 11.09 | 13.36 | 14.74 |
| Improvement over the best baseline | 12.0% | 18.9% | 18.7% | 10.3% |
| Speeds inside the 80% interval | 76.4% | 74.6% | 73.0% | 72.5% |

### Congestion levels

Share of the observed readings of each [level](alerts.md#congestion-levels) that the model forecasts with it, on the same test period. The baseline is the best simple method on validation data:

| | 15 min | 30 min | 60 min | 120 min |
| --- | --- | --- | --- | --- |
| Severe, below 50% of free flow | 84.5% | 76.2% | 70.7% | 67.3% |
| Congested, 50 to 70% | 59.9% | 52.2% | 47.5% | 44.2% |
| Slow, 70 to 85% | 61.1% | 55.1% | 51.1% | 46.5% |
| Free, 85% or more | 98.7% | 98.3% | 98.2% | 98.1% |
| Average of the levels | 76.0% | 70.5% | 66.8% | 64.0% |
| Average of the baseline | 73.9% | 66.1% | 61.5% | 61.5% |
| 95% interval of the difference (points) | 1.6 to 2.5 | 3.4 to 5.2 | 3.1 to 8.4 | 0.2 to 5.5 |

The limits of 50% and 85% are assumptions.

## Explanation

To find the main factors, a group of inputs is exchanged between windows and the movement of the forecast is measured. The speeds of the last hour matter most, followed by the usual speed until the target time and the speeds yesterday. The order is the same in congested periods, with larger effects. These values describe the model, not the causes of congestion. They cannot be compared with the SHAP values of version 1.0.0.

## Limitations

- The advantage over version 1.0.0 is small, about 0.05 km/h on average. Its root mean squared error is slightly higher, so large errors are not rarer.
- Errors in congestion are 3.7 to 4.7 times the overall error, and intervals are too narrow there. Forecasts for congested periods are on average 4 to 11 km/h too high, because unusual congestion is noticed late.
- The levels congested and slow are forecast correctly only about half of the time from 30 minutes on. At 120 minutes the model finds about as many severe readings as the same time last week.
- The model uses no neighbouring sensors, so it cannot see congestion that approaches from another place.
- The model is not used to find unusual traffic. The [alerts](alerts.md) compare readings with the normal speed of the training period.
- Accuracy differs between sensors. At 60 minutes the error ranges from 1.8 km/h at the 10th percentile to 9.9 km/h at the worst sensor. At 30 minutes, one sensor is no better than the baseline.
- The data is from 2017 and covers six months. Later changes in traffic are unknown to the model.
- Weather, incidents, roadworks and events are not inputs.
- Eight sensors with too little training data are not forecast.

## Version 1.0.0

Shown in the Forecast Center before version 2.0.0 and still the reference for comparisons. The intended use and the uses to avoid are the same.

| | |
| --- | --- |
| Task | Speed at a freeway sensor 15, 30, 60 and 120 minutes ahead, with an 80% interval |
| Model | XGBoost for the speed and LightGBM quantile models for the interval, one of each per horizon |
| Training data | PEMS-BAY, San Francisco Bay Area freeways, 1 January to 8 May 2017 |
| Data version | `514ec189248c` |
| Inputs | 49 features from recent speeds, history, neighbouring sensors and the calendar |
| Output | km/h |

### Method

Models learn from one million windows drawn at random from the training period. Parameters were tuned on blocks inside the training period, the model was selected on the following 18 days, and the test period of 26 May to 1 July 2017 was scored once. Filled and duplicated readings are never used as inputs or targets. See [forecasting.md](forecasting.md) for details.

### Results

Test period, 3,257,051 windows at each horizon and 317 sensors:

| | 15 min | 30 min | 60 min | 120 min |
| --- | --- | --- | --- | --- |
| Mean absolute error (km/h) | 2.13 | 2.62 | 2.99 | 3.23 |
| Mean absolute error (mph) | 1.32 | 1.63 | 1.86 | 2.01 |
| Root mean squared error (km/h) | 4.46 | 5.85 | 6.76 | 7.27 |
| Mean absolute percentage error | 2.8% | 3.7% | 4.5% | 5.0% |
| Best baseline, mean absolute error (km/h) | 2.62 | 3.58 | 4.22 | 4.22 |
| Improvement over the best baseline | 19.0% | 26.8% | 29.1% | 23.5% |
| 95% interval of the improvement | 17.8 to 20.0% | 24.6 to 28.5% | 25.8 to 33.8% | 20.5 to 27.3% |
| Speeds inside the 80% interval | 79.8% | 79.7% | 79.2% | 78.7% |
| Mean width of the interval (km/h) | 6.4 | 7.9 | 8.9 | 9.5 |

Congested periods, with speeds below 70% of free flow, are 6.9% of the windows:

| | 15 min | 30 min | 60 min | 120 min |
| --- | --- | --- | --- | --- |
| Mean absolute error (km/h) | 7.87 | 11.19 | 13.73 | 15.12 |
| Improvement over the best baseline | 12.4% | 18.2% | 16.4% | 7.9% |
| Speeds inside the 80% interval | 76.3% | 73.8% | 71.2% | 69.6% |

#### Congestion levels

Share of the observed readings of each [level](alerts.md#congestion-levels) that the model forecasts with it, on the same test period. The baseline is the best simple method on validation data:

| | 15 min | 30 min | 60 min | 120 min |
| --- | --- | --- | --- | --- |
| Severe, below 50% of free flow | 83.6% | 73.5% | 66.3% | 62.9% |
| Congested, 50 to 70% | 60.7% | 53.3% | 48.3% | 45.7% |
| Slow, 70 to 85% | 60.8% | 54.9% | 50.1% | 45.5% |
| Free, 85% or more | 98.7% | 98.2% | 98.0% | 97.9% |
| Average of the levels | 75.9% | 70.0% | 65.7% | 63.0% |
| Average of the baseline | 73.9% | 66.1% | 61.5% | 61.5% |
| 95% interval of the difference (points) | 1.4 to 2.4 | 2.9 to 4.8 | 2.0 to 7.2 | −0.8 to 4.3 |

The limits of 50% and 85% are assumptions. See [forecasting.md](forecasting.md#congestion-levels) for the confusion matrices.

### Explanation

SHAP values show that the forecast relies most on how the average speed for the time of the week changes until the target time. Next come the deviation of the current speed from that average, the speed yesterday at the target time and the current speed. The order is similar in congested periods, where effects are roughly three to four times as large. SHAP values describe the model, not the causes of congestion.

### Limitations

- Errors in congestion are 3.7 to 4.7 times the overall error, and intervals are too narrow there. The model mostly expects the usual pattern, so unusual congestion is noticed late.
- Forecasts between 80 and 90 km/h are on average 1.3 to 3.1 km/h too high, and forecasts below 40 km/h are 1.1 to 2.4 km/h too low.
- The levels congested and slow are forecast correctly only about half of the time from 30 minutes on. At 120 minutes the model is not clearly better than the same time last week, and from 60 minutes on it finds fewer severe readings than that baseline.
- The model is not used to find unusual traffic. The [alerts](alerts.md) compare readings with the normal speed of the training period.
- Accuracy differs between sensors. At 60 minutes the error ranges from 1.8 km/h at the 10th percentile to 10.1 km/h at the worst sensor. At 15 and 30 minutes, one and two sensors are no better than the baseline.
- The data is from 2017 and covers six months. Later changes in traffic are unknown to the model.
- Weather, incidents, roadworks and events are not inputs.
- Eight sensors with too little training data are not forecast.

## Data and attribution

Semin Kwak, "PEMS-BAY and METR-LA in csv", Zenodo, [doi:10.5281/zenodo.5146275](https://doi.org/10.5281/zenodo.5146275), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Cleaned and aggregated by CityFlow. The data contains average speeds and no personal information.
