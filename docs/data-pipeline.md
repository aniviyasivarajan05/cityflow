# Data pipeline

The pipeline imports PEMS-BAY, a public dataset of freeway speeds. It verifies the source files, checks and cleans the readings, and stores them as Parquet and in PostgreSQL.

**The data covers the San Francisco Bay Area in California, not Thrissur. It contains speeds only and has no vehicle counts.** It is stored with the label `historical` and must not be presented as live or local traffic.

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
| `clean` | Cleaned Parquet files and `splits.json` |
| `load` | Tables in the `traffic` schema of PostgreSQL |
| `report` | `quality-report.md` and `quality-report.json` |

A stage that cannot continue prints the reason and exits with code 1. Every stage can be repeated: valid downloads are skipped, files are replaced, and the database ends up with the same rows. Database access uses the `POSTGRES_*` variables in `.env`. `load` applies the Alembic migrations first. To apply them alone:

```powershell
.\.venv-pipeline\Scripts\python.exe -m alembic -c data_pipeline\alembic.ini upgrade head
```

Everything below `data/` is ignored by Git.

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

Unordered timestamps, gaps, empty values, zeros, speeds below 0 or above 100 mph, flat readings, sudden changes and repeated days are reported as warnings.

**Time zone.** The source has local times without a zone. They are read as `America/Los_Angeles` and stored in UTC. On 12 March 2017 clocks went from 02:00 to 03:00. The source has no readings in that hour, so the series is continuous in UTC.

**Unit.** The files do not name a unit. The median speed from 01:00 to 05:00, when traffic flows freely, is 66.9. That fits freeways with a 65 mph limit. Read as km/h it would be 42 mph, which is far too slow. Speeds are therefore in mph, and km/h is stored alongside, using 1.609344 km per mile.

## Cleaning rules

The source files are never changed. These readings are treated as missing:

| Issue | Rule |
| --- | --- |
| `missing` | No value |
| `zero` | Exactly 0. Zeros occur at only four times, at 81 to 217 sensors at once and between normal speeds, so they mark lost data and not stopped traffic |
| `out_of_range` | Below 0 or above 100 mph |
| `flat` | The value has not changed for more than 12 readings, which is one hour. The first 12 are kept, because the fault cannot be recognised earlier |

Gaps of up to three readings (15 minutes) take the last accepted reading before them. Filling uses past values only, so no later information reaches an earlier time. A longer gap stays missing from its first reading. A gap that contains a flat reading also stays missing, since filling it would restore the stuck value.

A short gap can only be told from a long one once it has ended. A live system that uses the same rule must wait up to 15 minutes or accept that the first readings of a long gap are filled.

Low speeds and sudden changes are kept, because congestion causes both.

Days that copy an earlier day of the same sensor exactly keep their values and are marked `repeated_day`. They are probably substitutes for lost data. Exclude them when measuring forecast accuracy, since copied days are easy to predict.

**Periods.** `splits.json` divides the times in order, without shuffling: the first 70% for training, the next 10% for validation and the last 20% for testing.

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
| `repeated_day` | Whether the day copies an earlier one |

`sensors.parquet` and `connections.parquet` hold the sensors and their connections.

### PostgreSQL

| Table | Content |
| --- | --- |
| `traffic.data_sources` | Source, licence, checksums, time range and `historical` label |
| `traffic.sensors` | Sensors with PostGIS points (WGS 84) |
| `traffic.sensor_connections` | Directed connections and their weights |
| `traffic.hourly_speeds` | Mean, lowest and highest speed per sensor and UTC hour, with the number of observed, filled and missing readings |

An hour without any accepted reading is kept with empty speeds. A load runs in one transaction. It updates rows that differ, adds new ones and removes those that are no longer in the files, so a failed load leaves the previous data in place.

## Limitations

- The data describes Californian freeways in 2017. It says nothing about roads, vehicles or driving in Thrissur.
- There are no vehicle counts, occupancy values or incidents.
- The files give no accuracy or confidence values, and the source does not mark values that were estimated before publication.
- Six sensors consist almost entirely of days copied from earlier weeks. The quality report lists them in its JSON version.
- The flat rule can remove genuine readings if traffic keeps exactly the same speed for more than an hour, for example at night.
- Connection weights express closeness by road, from 0 to 1. They are not distances, and connections below about 0.1 are absent from the source.
- Hourly means weigh each reading equally, because there are no counts to weigh them by.
