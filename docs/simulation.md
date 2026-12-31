# Traffic simulation

CityFlow simulates a weekday in central Thrissur from 06:00 to 22:00 with [Eclipse SUMO](https://eclipse.dev/sumo/), which moves every vehicle on its own.

**The results are not measurements.** There are no traffic counts for the city, so the number of vehicles, their times and their routes are assumptions. The simulation shows how traffic could spread over the roads if the assumptions held. It is not calibrated and must not be used for travel decisions, traffic planning or safety assessments.

The figures on this page belong to version `d0c0e9a14c1a` of the simulation and to OpenStreetMap data from 31 December 2026.

## Commands

Commands are for PowerShell and start from the project root. The [road network](road-network.md) must have been built and loaded, and PostgreSQL must be running.

```powershell
py -3.12 -m venv .venv-simulation
.\.venv-simulation\Scripts\python.exe -m pip install -r simulation\requirements-dev.txt
.\.venv-simulation\Scripts\python.exe -m simulation run
```

SUMO 1.29.0 is installed as a Python package with programs for Windows. Nothing is installed outside the virtual environment, and `SUMO_HOME` is set for the started programs only.

| Stage | Result below `data/simulation/` |
| --- | --- |
| `network` | SUMO network, `results.json` with all checks and `guessed-junctions.csv` in `network/` |
| `test` | Six short runs of the morning peak at the same time and an estimate of the total time |
| `simulate` | Performs `test`, then the reference run and one day for each seed in `runs/` |
| `summarise` | Values by segment and 15 minutes, for each seed and over all seeds, in `results/` |
| `load` | Tables in the `simulation` schema of PostgreSQL, after applying the Alembic migrations |
| `report` | `simulation-report.md` in `results/`, with all junctions on main roads that rest on a guess |

`run` performs all of them. Each stage can also be run alone, for example `simulation load`. Finished runs are kept and repeated only if the roads, an assumption or the trips change. Loading the same results twice changes nothing. Everything below `data/` is ignored by Git and takes about 220 MB.

If the estimate is above 60 minutes, the runs do not start. Reduce the area, the trips or the seeds in [`assumptions.toml`](../simulation/assumptions.toml) then.

## Network

The study area is a circle of 1.5 km around the centre of Swaraj Round. It holds 1,836 road segments with 129.5 km, all roads of the routing network with any part inside the circle. Ten segments without a connection inside the area are left out. At 61 junctions, roads continue outside the area.

The roads come from the extract of the [road network](road-network.md#source-and-licence), and its checksum is compared. No other version was downloaded. Each stored segment is written as a road of its own under its stored number, with the stored direction, lanes and speed, and converted with `netconvert`.

### Checks

The `network` stage stops if traffic drives on the right, if Swaraj Round is not a clockwise ring, if a turn restriction is not respected or if less than 95% of the length is matched.

| Check | Result |
| --- | --- |
| Side of the road | Lanes are left of the middle on all 2,431 two-way edges that are long enough to tell |
| Swaraj Round | Closed ring of 22 edges, clockwise |
| Turn restrictions | 3 in the area, all respected |
| Gates | 1 open, 4 unclear, 0 closed. As in the route planner, unclear gates can be passed, here without the extra time |
| Permitted turns | 5,695 |
| – missing at a stored junction | 0 |
| – missing for turning round between carriageways | 27. The route planner permits some of these |
| – missing inside joined junctions | 10 |

Vehicles turn round at dead ends only, like in the route planner. SUMO also keeps buses and trucks out of 25 tight turns.

### Matching

A SUMO edge belongs to a segment only if its number, its direction and its shape agree. The shape may differ by 2 m, and the ends may be up to 40 m away where junctions were joined. Everything else stays without a match and is reported. A segment counts as matched only if every permitted direction has an edge and none was refused.

| | Segments | Length |
| --- | --- | --- |
| Matched | 1,718 | 128.2 km, 99.0% |
| Inside a joined junction | 118 | 1.4 km, 1.0% |

`netconvert` joins junctions that are close to each other. Short segments between them become part of the junction and have no traffic of their own. Two matched segments have no results, because no vehicle can reach them.

### Guessed lanes and signals

OpenStreetMap holds no lane markings for the area and few lane counts. At 886 junctions the lanes or the signals therefore rest on a guess, 372 of them on main roads:

- At 875 junctions at least one road has an assumed number of lanes.
- At all 886 the turns permitted from each lane are chosen by `netconvert`.
- 7 junction points have signals. The positions are mapped, one on Swaraj Round and six at Patturaikal Junction. Their timing is not known, so SUMO uses signals that react to waiting vehicles. Signals that are not mapped are missing.

`guessed-junctions.csv` lists all of them with their position, roads and kind of guess.

Two-way roads with one lane in total get a narrow lane of 1.6 m for each direction. Opposite vehicles pass without slowing down, so these streets are faster than in reality.

## Demand

All assumptions are in [`simulation/assumptions.toml`](../simulation/assumptions.toml). Each is marked as `sourced`, with a link, or `assumed`. The City Traffic page lists all of them.

| Assumption | Value | Basis |
| --- | --- | --- |
| Trips from 06:00 to 22:00 | 90,000 | Assumed |
| Peaks | 09:00 to 10:45 and 16:30 to 18:15 | Sourced, [Thrissur 2000 and 2004](https://www.adb.org/sites/default/files/project-documents//32300-02-thrissur-ind-tacr.pdf) |
| Peak hour | 10% of the day. The highest hourly share used is 9.5% | Sourced, same report. The other hours are assumed |
| Two-wheelers and cars | 60% and 27% | Sourced, [Kochi 2024](https://www.onmanorama.com/news/kerala/2024/07/23/kerala-metro-city-kochi-crawls-peak-hour-traffic.html) |
| Autorickshaws, buses and trucks | 9%, 2% and 2% | Assumed |
| Through trips of cars and trucks | 16% and 66% | Sourced, Thrissur 2000, for trips between cities |
| Through trips of other vehicles | Two-wheelers 12%, autorickshaws 5%, buses 100% | Assumed |
| Vehicle sizes | Medians by vehicle | Sourced, [an Indian city road](https://arxiv.org/abs/2608.00602); buses assumed |
| Driving behaviour | Close to the defaults of SUMO | Assumed |

Through trips enter and leave at the edge of the area. Local trips lead into the area, out of it or stay inside, with more inbound trips in the morning and more outbound trips in the evening. Inside, trips start and end in proportion to the road length, twice as often within 700 m of the centre. At the edge, main roads have a higher weight. Buses and trucks stay on main and minor through roads.

70% of the drivers avoid queues: they check every five minutes for the fastest route in the traffic of the last minutes. The others take the fastest route on empty roads.

### Adjustments

The number of trips was chosen once, after test runs of the morning peak: 60,000 trips gave almost no queues, 120,000 gave queues that kept growing, and 90,000 lie between them. The demand was not changed afterwards to improve the results.

A first set of runs was discarded. A truck started on a road that it could not leave, because SUMO closes some tight turns to large vehicles. Starts and destinations of buses and trucks now take these turns into account, and all seeds were repeated.

## Runs

Each seed gives one simulated day with trips, vehicles and driving behaviour of its own. The same seed gives the same result. The runs start at 05:30, and the 30 minutes before 06:00 are not part of the results. Two-wheelers and autorickshaws can ride side by side and pass queues, as lanes are divided into strips of 0.8 m.

Measured on a laptop with 8 cores (Ryzen 7 7840U) and up to 6 runs at the same time:

| | Time |
| --- | --- |
| Short test, six times 40 minutes of the peak | 1.5 minutes |
| Estimate for all runs | 22 minutes |
| Reference run | 5 minutes |
| Each of the five seeds, at the same time | 17 minutes |
| Total with the test | 19 minutes |

### Problems

SUMO vehicles can get stuck. After standing for five minutes a vehicle is moved on ("teleported"). Overlapping vehicles are counted and drive on. The numbers include the warm-up.

| Seed | 101 | 102 | 103 | 104 | 105 |
| --- | --- | --- | --- | --- | --- |
| Vehicles requested | 91,260 | 91,260 | 91,260 | 91,260 | 91,260 |
| Never entered | 2 | 0 | 2 | 2 | 2 |
| Still driving at 22:00 | 139 | 151 | 157 | 144 | 160 |
| Teleported | 152 | 139 | 142 | 172 | 232 |
| Overlapping vehicles | 251 | 241 | 213 | 213 | 245 |
| Emergency stops | 811 | 877 | 815 | 881 | 885 |
| Gridlock, in minutes | 0 | 0 | 0 | 0 | 0 |

- Up to 0.25% of the vehicles were teleported, mostly while giving way at junctions without signals. The delay there is therefore too low for a few vehicles and too high for those behind them.
- Most overlaps happen inside junctions, where the lateral movement of narrow vehicles is coarse. They are errors of the model and say nothing about safety.
- Emergency stops happen when a vehicle reaches the end of a lane from which its turn is not possible, which is a result of the guessed lanes.
- The vehicles that never entered were due in the last second before 22:00. None waited for space.
- Gridlock means that at least half of 100 or more vehicles stand. It did not occur.
- Every road that can be reached had traffic in the average of the seeds. 381 of 1,716 segments never have enough vehicles for a speed.

## Results

The slowest 15 minutes of each period, as mean ± standard deviation between the five seeds:

| Start | Average speed | Vehicles on the roads | Standing | Congested length |
| --- | --- | --- | --- | --- |
| 09:45 | 26.8 ± 2.0 km/h | 740 ± 38 | 164 ± 48 | 9.9 ± 0.4% |
| 13:45 | 34.0 ± 1.5 km/h | 343 ± 16 | 27 ± 14 | 3.0 ± 0.7% |
| 17:30 | 29.9 ± 1.7 km/h | 611 ± 34 | 93 ± 29 | 8.0 ± 0.9% |

The spread covers chance within the model only. The error from wrong assumptions is not known and can be much larger.

### Comparison with published values

The only published figures for Swaraj Round are about 25 years old. They were not used to adjust the simulation.

| Swaraj Round, peak | Published | Simulated |
| --- | --- | --- |
| Speed | 14.5 km/h (2004) | 37 to 38 km/h |
| Traffic in the peak hour | 5,919 passenger car units (estimate for 2004) | about 1,540 vehicles on the busiest segment |

The units differ, and the simulated value is the average from 09:00 to 11:00. Even so, the simulation has far less traffic on the ring and is much faster. Pedestrians, parked vehicles, stopping buses and autorickshaws slow down traffic there and are not simulated. Speeds should be read as differences between roads and times and not as absolute values.

## Definitions

| Value | Definition |
| --- | --- |
| Speed | Distance driven by all vehicles divided by their time on the segment, both directions together |
| Free flow | The same speed in a reference run with single vehicles, five for each road and direction. It includes slowing down for bends, junctions and signals |
| Speed ratio | Speed divided by free flow. It can exceed 1 by chance |
| Vehicles | Vehicles that enter or start on the segment in 15 minutes. On a divided edge, the busiest part counts |
| Queue | Average number of standing vehicles, slower than 0.1 m/s |
| Waiting time | Standing time divided by the number of vehicles |
| Congested | Slower than 70% of free flow, as in Traffic Analytics |
| Too few vehicles | Fewer than 5 vehicles in 15 minutes on average. No speed is shown |

Each value is calculated for every seed first. PostgreSQL holds the mean and the standard deviation, `seed-intervals.parquet` the values of each seed.

| Table | Content |
| --- | --- |
| `simulation.runs` | Version, assumptions and results of the checks, one row for each road network |
| `simulation.seed_runs` | Vehicles and problems of each seed |
| `simulation.segments` | Segments of the area with free-flow speed or the reason for missing results |
| `simulation.segment_intervals` | Values by segment and 15 minutes |
| `simulation.network_intervals` | Values of the whole area by 15 minutes |

The results belong to one road network. After another one is loaded, the API returns 503 until the simulation has been repeated.

## Limitations

- Nothing is calibrated or validated, because there are no counts, travel times or signal timings.
- Pedestrians, parking, bus stops, road works, weather, events and police control are missing.
- Traffic that would drive around the area is not modelled, and routes outside it are unknown.
- Most lane counts and speeds are assumptions of the [road network](road-network.md).
- Drivers keep to lanes more than in real mixed traffic, and vehicles in opposite directions never hinder each other.
- One weekday is simulated. Weekends, holidays and festivals differ.

## Licences

| Part | Terms |
| --- | --- |
| Eclipse SUMO | [EPL-2.0](https://www.eclipse.org/legal/epl-2.0/) or GPL-2.0-or-later. It is installed as a package and run as a separate program. No part of it is included in this repository |
| Roads | © OpenStreetMap contributors, [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/) |

The SUMO network is derived from OpenStreetMap, so the terms described for the [road network](road-network.md#source-and-licence) apply to it as well. This is a summary and not legal advice.

## Sources

- Asian Development Bank, TA 4106-IND, City Report Thrissur, which cites surveys by NATPAC from 2000 and 2001 and a survey from 2004
- Onmanorama, 23 July 2024, on the draft Comprehensive Mobility Plan for Kochi
- Agrawal et al. (2026), Beyond Lanes, arXiv:2608.00602
- [SUMO documentation](https://eclipse.dev/sumo/docs/)
