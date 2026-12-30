# Model card: speed-forecast 1.0.0

| | |
| --- | --- |
| Task | Speed at a freeway sensor 15, 30, 60 and 120 minutes ahead, with an 80% interval |
| Model | XGBoost for the speed and LightGBM quantile models for the interval, one of each per horizon |
| Training data | PEMS-BAY, San Francisco Bay Area freeways, 1 January to 8 May 2017 |
| Data version | `514ec189248c` |
| Inputs | 49 features from recent speeds, history, neighbouring sensors and the calendar |
| Output | km/h |

## Intended use

- Studying speed forecasts on historical PEMS-BAY data
- A reference for later models on the same data

## Uses to avoid

- **Thrissur or any other place.** The model is trained on Bay Area freeways and is not validated for Thrissur. Roads, vehicles, driving behaviour and sensors differ, and it knows only the sensors it was trained on.
- Signal control, emergency response or any decision that affects safety
- Live operation, which has not been tested
- Conclusions about traffic volume, travel time or individual vehicles, which the data does not contain

## Method

Models learn from one million windows drawn at random from the training period. Parameters were tuned on blocks inside the training period, the model was selected on the following 18 days, and the test period of 26 May to 1 July 2017 was scored once. Filled and duplicated readings are never used as inputs or targets. See [forecasting.md](forecasting.md) for details.

## Results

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

## Explanation

SHAP values show that the forecast relies most on how the average speed for the time of the week changes until the target time. Next come the deviation of the current speed from that average, the speed yesterday at the target time and the current speed. The order is similar in congested periods, where effects are roughly three to four times as large. SHAP values describe the model, not the causes of congestion.

## Limitations

- Errors in congestion are 3.7 to 4.7 times the overall error, and intervals are too narrow there. The model mostly expects the usual pattern, so unusual congestion is noticed late.
- Forecasts between 80 and 90 km/h are on average 1.3 to 3.1 km/h too high, and forecasts below 40 km/h are 1.1 to 2.4 km/h too low.
- Accuracy differs between sensors. At 60 minutes the error ranges from 1.8 km/h at the 10th percentile to 10.1 km/h at the worst sensor. At 15 and 30 minutes, one and two sensors are no better than the baseline.
- The data is from 2017 and covers six months. Later changes in traffic are unknown to the model.
- Weather, incidents, roadworks and events are not inputs.
- Eight sensors with too little training data are not forecast.

## Data and attribution

Semin Kwak, "PEMS-BAY and METR-LA in csv", Zenodo, [doi:10.5281/zenodo.5146275](https://doi.org/10.5281/zenodo.5146275), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Cleaned and aggregated by CityFlow. The data contains average speeds and no personal information.
