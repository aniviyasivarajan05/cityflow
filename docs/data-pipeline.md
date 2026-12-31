# Data pipeline

The pipeline imports PEMS-BAY, a public dataset of freeway speeds. It verifies the source files, checks and cleans the readings, and stores them as Parquet and in PostgreSQL.

**The data covers the San Francisco Bay Area in California, not Thrissur. It contains speeds only and has no vehicle counts.** It is stored with the label `historical` and must not be presented as live or local traffic.

The separate `network` command imports the road network of the city from OpenStreetMap. It is described in [road-network.md](road-network.md). The rest of this page is about PEMS-BAY.

## Source and licence

| | |
| --- | --- |
| Dataset | PEMS-BAY, from "PEMS-BAY and METR-LA in csv" |
| Record | [Zenodo 5146275](https://zenodo.org/records/5146275), DOI [10.5281/zenodo.5146275](https://doi.org/10.5281/zenodo.5146275) |
| Licence | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| Period | 1 January to 30 June 2017, local time |
| Content | Speeds of 325 sensors every five minutes |

| File | Content | MD5 |
| --- | --- | --- |
| `PEMS-BAY.csv` | Speeds, one column per sensor | `c8dea58987a5882e946217c22fdb8256` |
| `PEMS-BAY-META.csv` | Location and road of each sensor | `6427ca7d8b37140535886dd66d6f0211` |
| `adj_mx_bay.pkl` | Connection weights between sensors | `55d25daceac847312b7748c59ded6f77` |

### Attribution

Use this text wherever the data or results derived from it are shown:

> PEMS-BAY traffic speeds: Semin Kwak, "PEMS-BAY and METR-LA in csv", Zenodo, doi:10.5281/zenodo.5146275, CC BY 4.0. Cleaned and aggregated by CityFlow.

The record asks for this paper to be cited: Li, Y., Yu, R., Shahabi, C. and Liu, Y. (2018), "Diffusion Convolutional Recurrent Neural Network: Data-Driven Traffic Forecasting", ICLR 2018.

## Commands

Commands are for PowerShell and start from the project root. The pipeline has its own virtual environment, separate from the backend.

```powershell
py -3.12 -m venv .venv-pipeline
.\.venv-pipeline\Scripts\python.exe -m pip install -r data_pipeline\requirements-dev.txt
docker compose up -d --wait
.\.venv-pipeline\Scripts\python.exe -m data_pipeline run
```

`run` performs all stages in order. Each stage is also a command of its own:

| Command | Result |
| --- | --- |
| `download` | Source files in `data/raw/pems-bay/` |
| `validate` | Findings in `data/processed/pems-bay/validation.json` |
| `clean` | Cleaned Parquet files, `copied-days.csv`, `partial-copies.csv`, `splits.json` and `cleaning.json` (rules used and comparison of flat limits) |
| `analyse` | Free-flow speeds, congestion and time patterns in `data/processed/pems-bay/analysis/` |
| `load` | Tables in the `traffic` schema of PostgreSQL |
| `report` | `quality-report.md` and `quality-report.json` |

A stage that cannot continue prints the reason and exits with code 1. Every stage can be repeated: valid downloads are skipped, files are replaced, and the database ends up with the same rows. Database access uses the `POSTGRES_*` variables in `.env`. `load` applies the Alembic migrations first. To apply them alone:

```powershell
.\.venv-pipeline\Scripts\python.exe -m alembic -c data_pipeline\alembic.ini upgrade head
```

Everything below `data/` is ignored by Git.

### Settings

These optional variables in `.env` adjust the rules. After a change, run `validate`, `clean`, `analyse`, `load` and `report` again.

| Variable | Default | Meaning |
| --- | --- | --- |
| `PIPELINE_FLAT_LIMIT_HOURS` | 1 | Hours without change after which a reading counts as stuck, from 0.25 to 24 |
| `PIPELINE_NIGHT_START_HOUR`, `PIPELINE_NIGHT_END_HOUR` | 22, 7 | Local hours between which steady traffic is kept |
| `PIPELINE_INPUT_READINGS` | 12 | Input readings of a forecast window |
| `PIPELINE_HORIZON_READINGS` | 12 | Target readings of a forecast window |
| `PIPELINE_FREE_FLOW_PERCENTILE` | 85 | Percentile of low-traffic speeds used as free-flow speed |
| `PIPELINE_FREE_FLOW_MIN_NIGHTS` | 12 | Nights of usable readings a sensor needs for a free-flow speed |

## Download

Files are streamed to a temporary name and renamed only when their MD5 matches. Connection failures, timeouts, server errors and checksum mismatches are retried, up to four attempts in total.

Python pickle files can run code when they are opened. `adj_mx_bay.pkl` is therefore opened only after its checksum passes, by a reader that accepts three NumPy names and refuses everything else. Its content is then stored as Parquet.

## Validation

These problems stop the pipeline:

- a missing file or a wrong checksum
- unreadable values or missing sensor columns
- sensors that differ between the three files, repeat, or have no valid location
- connection weights outside 0 to 1
- repeated timestamps, or timestamps off the five-minute grid
- times that do not exist, or exist twice, in the source time zone
- night speeds that do not fit miles per hour

Unordered timestamps, gaps, empty values, zeros, speeds below 0 or above 100 mph, flat readings, sudden changes and copied days are reported as warnings.

**Time zone.** The source has local times without a zone. They are read as `America/Los_Angeles` and stored in UTC. On 12 March 2017 clocks went from 02:00 to 03:00. The source has no readings in that hour, so the series is continuous in UTC.

**Unit.** The files do not name a unit. The median speed from 01:00 to 05:00, when traffic flows freely, is 66.9. That fits freeways with a 65 mph limit. Read as km/h it would be 42 mph, which is far too slow. Speeds are therefore in mph, and km/h is stored alongside, using 1.609344 km per mile.

## Cleaning rules

The source files are never changed. These readings are treated as missing:

| Issue | Rule |
| --- | --- |
| `missing` | No value |
| `zero` | Exactly 0. Zeros occur at only four times, at 81 to 217 sensors at once and between normal speeds, so they mark lost data and not stopped traffic |
| `out_of_range` | Below 0 or above 100 mph |
| `flat` | The value has not changed for more than one hour, except in steady night traffic. The first hour is kept, because the fault cannot be recognised earlier |

Gaps of up to three readings (15 minutes) take the last accepted reading before them. Filling uses past values only, so no later information reaches an earlier time. A longer gap stays missing from its first reading. A gap that contains a flat reading also stays missing, since filling it would restore the stuck value.

A short gap can only be told from a long one once it has ended. A live system that uses the same rule must wait up to 15 minutes or accept that the first readings of a long gap are filled.

Low speeds and sudden changes are kept, because congestion causes both.

**Periods.** `splits.json` divides the times in order, without shuffling: the first 70% for training, the next 10% for validation and the last 20% for testing.

### Flat readings

Limits of 1, 2, 3 and 6 hours were compared. The quality report has the full figures.

| Limit | Over limit | Steady night, kept | Removed | Sensors |
| --- | --- | --- | --- | --- |
| 1 h | 80,740 | 28,875 | 51,865 | 154 |
| 2 h | 58,674 | 14,623 | 44,051 | 128 |
| 3 h | 48,026 | 8,888 | 39,138 | 117 |
| 6 h | 29,352 | 1,146 | 28,206 | 103 |

Unchanged periods have two different causes:

- **At night** they fit light traffic. They occur at sensors that often repeat a value at night (typically 46% of night readings), stay within 0.3 mph of the usual night speed of the sensor and rarely coincide with other sensors.
- **By day** they fit faults. Repeats are uncommon there, the value is 2.9 mph off the usual speed, and 57% of the periods start and end at the same moment as one of another sensor. About 90% of neighbouring readings kept changing meanwhile.

No limit alone separates the two: 6 hours still removes some night traffic and misses daytime faults such as 27.7 mph for almost six hours. The pipeline therefore uses 1 hour and never removes a night reading in free flow (55 mph or more) whose unchanged value began the same night. If the value lasts into the day, readings are removed from the end of the night.

### Copied days

A sensor-day is marked `duplicated` if it copies another one. All speeds keep their values. A copy is one of these:

- at least 90% of the readings equal those of an earlier day of the same sensor at the same local time. Most copies match exactly. Others differ in a few readings, such as a zero.
- all readings equal those of an earlier day of another sensor, and the day has more than 5 different speeds. Stuck sensors at the same speed are not copies.
- all readings equal those of another sensor on the same day, again with more than 5 different speeds. Every sensor involved is marked, because it is unknown which one is genuine.

In the first two cases the earlier day stays unmarked.

Days with less than 23 hours of readings are not compared. `copied-days.csv` lists every copy with its source and match, and the quality report lists every pair of days with its period.

**Sensors with the same day.** 181 sensor-days of 68 sensors equal another sensor on the same day, all from 1 to 7 January 2017. They form 335 pairs. The pairs were compared by distance, road connection and behaviour on other days:

- They are 7 m to 20.7 km apart, and only 41 of the 335 pairs are connected by road.
- On other days the same pairs typically agree in 1% to 2% of their readings, and never in more than 12.5%. For 37 pairs there are too few other days to compare.

Even neighbouring sensors do not normally show equal speeds all day, so none of the matches is plausible as traffic, and all are marked.

**Partial copies.** Thirteen sensor-days match an earlier day of the same sensor in 60% to 90% of their readings. They are listed as a warning in the quality report and in `partial-copies.csv`. Two of them are marked, because they copy another sensor exactly. The other eleven stay in the analysis.

### Training and scoring

| Column | Rule |
| --- | --- |
| `usable_target` | The reading is observed and not duplicated. Only these readings may be predicted, in training, validation and testing |
| `usable_window` | Marks the last input reading of a window that may be used. No input reading is duplicated, every target is usable, and the window lies in one period |

Models must select their samples with `usable_window`, and `data_pipeline/usability.py` implements the rule for other window lengths. Missing input readings are allowed and must be handled by the model.

The rule applies to each sensor on its own. Copies occur on 174 of 181 days, so leaving out whole days for all sensors would leave almost no data. A model that also reads other sensors must mask their `duplicated` readings.

## Traffic analysis

The `analyse` stage uses observed readings that are not duplicated. Filled, missing and invalid readings are left out, and so are sensors without a free-flow speed. That leaves 16,178,543 of 16,937,700 readings (95.5%) and 319 of 325 sensors. Hours and weekdays follow local time in `America/Los_Angeles`.

### Definitions

| Term | Definition |
| --- | --- |
| Free-flow speed | 85th percentile of the speeds of a sensor from 22:00 to 05:00, for sensors with at least 12 nights of usable readings |
| Speed ratio | Observed speed ÷ free-flow speed of the same sensor |
| Congested | Speed ratio below 0.70, which includes the levels congested and severe |
| Congestion rate | Congested readings ÷ analysed readings |
| Average speed | Sum of the analysed speeds ÷ number of analysed readings |
| Coverage | Analysed readings ÷ all expected readings |
| Speed ratio of a period | Average speed ÷ free-flow speed |

The hours from 22:00 to 05:00 have the lowest congestion of the day. A high percentile represents drivers who are not held up, and unlike the maximum it does not depend on a few extreme readings.

### Congestion threshold

At weekday peaks (07:00 to 10:00 and 15:00 to 19:00) the readings form a large group near free flow and a wide, slower group. The threshold should lie between the two:

| Speed ratio | Weekday peak readings |
| --- | --- |
| 0.55 to 0.60 | 2.55% |
| 0.60 to 0.65 | 2.45% |
| 0.65 to 0.70 | 2.64% |
| 0.70 to 0.75 | 2.97% |
| 0.75 to 0.80 | 3.96% |
| 0.80 to 0.85 | 6.31% |

Readings are rarest around 0.60 to 0.70 and increase steadily above. 0.70 is the upper end of this gap. It marks 26.2% of weekday peak readings as congested but only 0.17% in low-traffic hours. The gap is shallow, so the exact value is a choice: with 0.60 the overall congestion rate is 5.3%, with 0.70 it is 6.9% and with 0.80 it is 9.5%. The quality report compares all of them.

The limit is part of the [congestion levels](alerts.md#congestion-levels), which all pages share. It is defined in `shared/congestion-levels.json` and is no longer a setting of the pipeline.

### Time patterns

| Result | Method |
| --- | --- |
| Weekday and weekend difference | Difference of the averages of daily values, so every day weighs the same. It can differ slightly from averages over all readings. The 95% interval comes from 10,000 bootstrap samples that draw whole days, because readings of one day are not independent |
| Trend | Linear change of the daily average, with a separate level for each weekday. The interval comes from resampling whole weeks |
| Daily and weekly seasonality | The hourly network average is split into a centred weekly average, a repeating pattern and a remainder. Strength is 1 − variance of the remainder ÷ variance of pattern and remainder, and not below 0 |
| Autocorrelation | Correlation of hourly averages with those 1, 24 and 168 hours earlier, for the network and as the median over sensors |

| Result | Value | 95% interval |
| --- | --- | --- |
| Average speed, weekdays and weekends | 98.7 and 105.2 km/h, difference −6.4 | −6.8 to −6.1 |
| Congestion rate, weekdays and weekends | 9.2% and 0.9%, difference 8.3 points | 7.9 to 8.6 |
| Trend per 30 days | 0.02 km/h, no detectable change | −0.17 to 0.22 |
| Strength of the daily and weekly pattern | 0.89 and 0.81 | |
| Network autocorrelation at 1, 24 and 168 hours | 0.84, 0.77 and 0.91 | |

## Storage

### Parquet

`data/processed/pems-bay/readings/` holds one folder per UTC month, such as `month=2017-01`.

| Column | Content |
| --- | --- |
| `sensor_id` | Sensor number in the source |
| `time_utc` | Start of the reading, in UTC |
| `source_speed_mph` | Value in the source file |
| `speed_mph`, `speed_kmh` | Cleaned speed, empty if missing |
| `quality` | `observed`, `filled` or `missing` |
| `issue` | Why the source value was not accepted, otherwise `none` |
| `duplicated` | Whether the reading belongs to a copied day |
| `usable_target`, `usable_window` | See [Training and scoring](#training-and-scoring) |

`sensors.parquet` and `connections.parquet` hold the sensors and their connections. The `analysis/` folder holds the results of the `analyse` stage.

### PostgreSQL

| Table | Content |
| --- | --- |
| `traffic.data_sources` | Source, licence, checksums, time range and `historical` label |
| `traffic.sensors` | Sensors with PostGIS points (WGS 84) and free-flow speed |
| `traffic.sensor_connections` | Directed connections and their weights |
| `traffic.hourly_speeds` | Mean, lowest and highest speed per sensor and UTC hour, from the analysed readings, with the number of observed, filled, missing, duplicated, analysed and congested readings |
| `traffic.daily_sensor_speeds` | Readings, congested readings and sum of speeds per sensor and local day |
| `traffic.network_hours` | The same for all sensors together, per hour |
| `traffic.daily_speed_bins` | Analysed readings per local day and 5 km/h speed step |
| `traffic.analysis_results` | Method and results for the whole period |

The same migrations create the tables `forecast_runs`, `forecast_sensors`, `speed_forecasts` and `observed_speeds`, which the [forecasting package](forecasting.md#replay) fills, and the [`network` schema](road-network.md#storage).

Sums and counts are stored so that any selection of days can be averaged with every reading weighing the same. An hour without any analysed reading is kept with empty speeds. A load runs in one transaction. It updates rows that differ, adds new ones and removes those that are no longer in the files, so a failed load leaves the previous data in place.

## Limitations

- The data describes Californian freeways in 2017. It says nothing about roads, vehicles or driving in Thrissur.
- There are no vehicle counts, occupancy values or incidents.
- The files give no accuracy or confidence values, and the source does not mark values that were estimated before publication.
- Six sensors consist almost entirely of copied days: 400109, 400804, 400842, 401391, 401908 and 404452. They have no usable windows for validation and testing.
- Copied days are probably substitutes for lost data, but the source does not say so. The first day of a series is not marked unless it equals another sensor, although it may be a substitute as well.
- Eleven partial copies stay in the analysis.
- The flat rule can remove genuine daytime readings if the speed stays exactly the same for more than an hour. In the other direction, 8,166 kept night readings belong to unchanged periods that last into the day, so some may be faulty.
- Connection weights express closeness by road, from 0 to 1. They are not distances, and connections below about 0.1 are absent from the source.
- Public holidays count as weekdays, which slightly reduces the weekday and weekend difference.
- Congestion is measured by speed alone. It does not show how many vehicles are delayed, and the average of the sensors is not the average of all drivers.
- The free-flow speed can exceed the speed limit, because it describes observed speeds.
- Intervals describe the variation between the days of this period. They do not cover other years or roads.
- Hourly means weigh each reading equally, because there are no counts to weigh them by.
