# Traffic simulation

CityFlow simulates a weekday in central Thrissur from 06:00 to 22:00 with [Eclipse SUMO](https://eclipse.dev/sumo/), which moves every vehicle on its own.

**The results are not measurements.** There are no traffic counts for the city, so the number of vehicles, their times and their routes are assumptions. The simulation shows how traffic could spread over the roads if the assumptions held. Some assumptions were adjusted to one speed survey from 2004, which is not a calibration. The results must not be used for travel decisions, traffic planning or safety assessments.

The figures on this page belong to the roads and assumptions with the identifier `9d0998462a8e`, to Eclipse SUMO 1.29.0 and to OpenStreetMap data from 31 December 2026.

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
| `report` | `simulation-report.md` in `results/`, with the warnings by junction and all junctions on main roads that rest on a guess |

`run` performs all of them. `simulation days` adds five normal days and five days with incidents for the [detection of unusual traffic](alerts.md#simulated-days), defined in `simulation/incidents.toml`. It takes about 40 minutes, and City Traffic does not use these days. `simulation control` checks in about 6 minutes that closing an almost unused road changes nothing. `simulation trials` is separate and compares settings on short runs, see [Adjustment](#adjustment). It takes about 35 minutes for all trials, or less with names, for example `simulation trials demand-base`.

Each stage can also be run alone, for example `simulation load`. Finished runs are kept and repeated only if the roads, an assumption or the trips change. Loading the same results twice changes nothing. Everything below `data/` is ignored by Git and takes about 350 MB, and 800 MB more after all trials.

If the estimate is above 60 minutes, the runs do not start. Reduce the area, the trips or the seeds in [`assumptions.toml`](../simulation/assumptions.toml) then.

## Network

The study area is a circle of 1.5 km around the centre of Swaraj Round. It holds 1,836 road segments with 129.5 km, all roads of the routing network with any part inside the circle. Ten segments without a connection inside the area are left out. At 61 junctions, roads continue outside the area.

The roads come from the extract of the [road network](road-network.md#source-and-licence), and its checksum is compared. No other version was downloaded. That extract holds only points on roads, and most bus stops are mapped beside them. Bus stops and crossings were therefore requested once from the same source and are kept in `data/raw/openstreetmap/roadside.json`. Each stored segment is written as a road of its own under its stored number, with the stored direction, lanes and speed, and converted with `netconvert`.

### Checks

The `network` stage stops if traffic drives on the right, if Swaraj Round is not a clockwise ring, if a turn restriction is not respected or if less than 95% of the length is matched.

| Check | Result |
| --- | --- |
| Side of the road | Lanes are left of the middle on all 2,461 two-way edges that are long enough to tell |
| Swaraj Round | Closed ring of 46 edges, clockwise. Crossings divide some roads into more edges |
| Turn restrictions | 3 in the area, all respected |
| Gates | 1 open, 4 unclear, 0 closed. As in the route planner, unclear gates can be passed, here without the extra time |
| Permitted turns | 5,803 |
| – missing at a stored junction | 0 |
| – missing for turning round between carriageways | 27. The route planner permits some of these |
| – missing inside joined junctions | 13 |

Vehicles turn round at dead ends only, like in the route planner. SUMO also keeps buses and trucks out of 25 tight turns.

### Corrected lanes

Thirteen one-way carriageways with 4.6 km carry `oneway=yes`, `lanes=4`, `lanes:forward=2` and `lanes:backward=2`. These tags contradict each other, because a one-way carriageway has no backward lanes. Each was compared with its opposite carriageway and the neighbouring sections. Eleven with 3.9 km are corrected to two lanes in [`road_corrections.toml`](../simulation/road_corrections.toml), which holds the evidence for each. The source data are unchanged.

| Road | Ways | Length | Evidence |
| --- | --- | --- | --- |
| Ikkanda Varrier Road | 1016631875 and 1016631877 | 925 m | Each is the opposite carriageway of the other, 7.5 m apart behind a median. Both have the same four lanes |
| Ikkanda Varrier Road | 1016631882 and 1016631883 | 336 m | The same, 10.6 m apart |
| Ikkanda Warrier Road | 1016631878 and 1016631881 | 1,406 m | The same, 7.8 m apart |
| Ikkanda Warrier Road | 1016631879 and 1016631880 | 707 m | The same, 6.7 m apart |
| Thrissur-Shornur Road | 366429203 and 777468145 | 332 m | The same, 10 m apart |
| TB Road | 1201843558 | 219 m | The opposite carriageway 1201843557 is 9.2 m away. The next section, 147395062, is two-way with the same four lanes |

Two are unclear and keep four lanes:

| Road | Way | Length | Why it is unclear |
| --- | --- | --- | --- |
| Kovilakam Padam Road | 24640033 | 343 m | The opposite carriageway has no mapped lanes, and the next section is one-way with the same contradictory tags |
| Unnamed road south of Mathrubhumi Roundabout | 366116621 | 302 m | The opposite carriageway and the next section have no mapped lanes |

The network stage stops if a corrected road is no longer mapped in this way. Crossings on corrected roads take less time, because the road is narrower.

### Minor roads

No road of the area has a mapped width. Two lanes of 3.5 m come from main roads and are too wide for minor roads. Where nothing is mapped, the simulation therefore uses the following values. All of them are assumptions:

| Two-way roads | Width for both directions | Speed | Before |
| --- | --- | --- | --- |
| Minor through roads (`unclassified`), such as Paliyam Road, and larger roads whose name ends in "Lane", such as Mannath Lane and Kunnath Mana Lane: 38 segments with 2.8 km | 5.5 m, 2.75 m each way | 25 km/h | 7 m, 30 or 40 km/h |
| Residential roads | 3.5 m, 1.75 m each way | 25 km/h | Unchanged |
| Service roads and living streets | 3.5 m, 1.75 m each way | 15 km/h | Unchanged |

- 5.5 m lies between one full lane and two. A bus of 2.5 m still fits into its half.
- Each direction keeps a lane of its own, so vehicles that meet can always pass and never block each other.
- 20 km/h on residential roads was tested and not used, see [Correction of the roads](#correction-of-the-roads).
- Speeds are part of the simulation only. The route planner keeps the speeds of the [road network](road-network.md).

### Matching

A SUMO edge belongs to a segment only if its number, its direction and its shape agree. The shape may differ by 2 m, and the ends may be up to 40 m away where junctions were joined. Everything else stays without a match and is reported. A segment counts as matched only if every permitted direction has an edge and none was refused.

| | Segments | Length |
| --- | --- | --- |
| Matched | 1,714 | 128.1 km, 98.9% |
| Inside a joined junction | 122 | 1.5 km, 1.1% |

`netconvert` joins junctions that are close to each other. Short segments between them become part of the junction and have no traffic of their own. Two matched segments have no results, because no vehicle can reach them.

### Guessed lanes and signals

OpenStreetMap holds no lane markings for the area and few lane counts. At 883 junctions the lanes or the signals therefore rest on a guess, 370 of them on main roads:

- At 872 junctions at least one road has an assumed number of lanes.
- At all 883 the turns permitted from each lane are chosen by `netconvert`.
- 8 junction points have signals. 7 of them are mapped in OpenStreetMap, one on Swaraj Round at Shornur Road and six at Patturaikal Junction. `netconvert` guessed the other one, on Swaraj Round at College Road, where no signal is mapped. The timing of all signals is not known, so SUMO uses signals that react to waiting vehicles. Real signals that are not mapped are missing. See [signals.md](signals.md) for a comparison of signal plans.

`guessed-junctions.csv` lists all of them with their position, roads and kind of guess.

On roads shorter than 30 m every lane leads to every exit, because a vehicle cannot change lanes on such a short road and would otherwise be trapped. Lanes are 3.5 m wide, half of the carriageways of 7 to 8 m surveyed in Thrissur in 2004 (table 9-18 of the city report), except on [minor roads](#minor-roads).

Two-way roads with one lane in total get a narrow lane of 1.75 m for each direction. Opposite vehicles pass without slowing down, so these streets are faster than in reality.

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
| Driving behaviour | Close to the defaults of SUMO, with smaller accepted gaps at junctions | Assumed |

Through trips enter and leave at the edge of the area. Local trips lead into the area, out of it or stay inside, with more inbound trips in the morning and more outbound trips in the evening. Inside, trips start and end in proportion to the road length, twice as often within 700 m of the centre. At the edge, main roads have a higher weight. Buses and trucks stay on main and minor through roads.

70% of the drivers avoid queues: they check every five minutes for the fastest route in the traffic of the last minutes. The others take the fastest route on empty roads.

### Roadside activity

| Cause of delay | How it is simulated | Origin |
| --- | --- | --- |
| People crossing | Groups hold up all lanes of a main road at random times, more often in busy hours | 78 crossings: 22 mapped, the others assumed every 75 m on seven named central streets |
| Buses at stops | Every bus stands in the outermost lane at each stop on its way, 25 s on average | 31 mapped stops within 15 m of a main road |
| Autorickshaws, cars, two-wheelers and trucks at the kerb | Trips that start or end on main roads within 700 m of the centre block the outermost lane for 5 to 30 s on average | Assumed |
| Parked vehicles | One of the three lanes of Swaraj Round is closed | Reports of [2004](https://www.adb.org/sites/default/files/project-documents//32300-02-thrissur-ind-tacr.pdf) and [2013](https://healthbridge.ca/dist/library/Livable_Cities_Thrissur_Report_2013.pdf) describe parking around the ring. The number of lanes is assumed |

- 12 mapped crossings are not on a main road, and 7 are too close to a junction or to another crossing. One of the 79 remaining places could not become a crossing in SUMO. 8 bus stops have no clear main road or too short a road. None of them was moved elsewhere.
- Swaraj Round, Municipal Office Road and High Road attract six times as many local trips as other roads of the same length, because the report of 2004 names them as the main places for parking. The total number of trips is unchanged.
- No factor lowers the speed limit. It was tried and rejected, see below.

### Adjustments of the demand

The number of trips was chosen once, after test runs of the morning peak: 60,000 trips gave almost no queues, 120,000 gave queues that kept growing, and 90,000 lie between them. It was not raised to create congestion.

A first set of runs was discarded. A truck started on a road that it could not leave, because SUMO closes some tight turns to large vehicles. Starts and destinations of buses and trucks now take these turns into account, and all seeds were repeated.

## Runs

Each seed gives one simulated day with trips, vehicles and driving behaviour of its own. The same seed gives the same result. The runs start at 05:30, and the 30 minutes before 06:00 are not part of the results. Two-wheelers and autorickshaws can ride side by side and pass queues, as lanes are divided into strips of 0.8 m.

Measured on a laptop with 8 cores (Ryzen 7 7840U) and up to 6 runs at the same time:

| | Time |
| --- | --- |
| Short test, six times 40 minutes of the peak | 2 minutes |
| Estimate for all runs | 24 minutes |
| Reference run | 6 minutes |
| Each of the five seeds, at the same time | 21 minutes |
| Total with the test | 23 minutes |

### Problems

SUMO vehicles can get stuck. After standing for five minutes a vehicle is moved on ("teleported"). Overlapping vehicles are counted and drive on. The numbers include the warm-up. The limits are the same as before, and no warning was switched off.

| Seed | 101 | 102 | 103 | 104 | 105 | All | Earlier roads, all | First version, all |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Vehicles requested, with 95 test cars | 91,355 | 91,355 | 91,355 | 91,355 | 91,355 | 456,775 | 456,775 | 456,300 |
| Never entered | 2 | 0 | 2 | 2 | 2 | 8 | 8 | 8 |
| Still driving at 22:00 | 155 | 153 | 168 | 153 | 157 | 786 | 778 | 751 |
| Teleported | 69 | 70 | 89 | 97 | 114 | 439 | 462 | 837 |
| Overlapping vehicles | 74 | 83 | 57 | 62 | 80 | 356 | 304 | 1,163 |
| Emergency stops | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 4,269 |
| Gridlock, in minutes | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |

"Earlier roads" is the version before the [correction of the roads](#correction-of-the-roads), and "first version" the one without roadside activity.

**Causes in the first version**

| Problem | Where | Vehicles | Reason | Change |
| --- | --- | --- | --- | --- |
| Emergency stops | 25 edges shorter than 30 m, 70% of the stops at Mathrubhumi Roundabout (2,150) and Manorama Roundabout (846) | Cars 2,400, two-wheelers 1,296, trucks 218, buses 192, autorickshaws 163 | The guessed lanes did not lead to every exit, and the road was too short to change lanes | Every lane of these short roads leads to every exit |
| Overlaps | 1,133 of 1,163 inside junctions, most at Museum Road with R C Bishop House Road (256) | 1,051 between a car and a two-wheeler | Lanes of 3.2 m were slightly too narrow for a car and a two-wheeler side by side | Lanes of 3.5 m |
| Teleports | R C Bishop House Road (268), Pipe Line Road (142), Shornur Road with Punkunnam Railway Station Road (38) | Mostly two-wheelers and cars | Drivers on minor roads waited for large gaps that never came | Drivers accept smaller gaps after waiting, and 10% pull out in front of vehicles slower than 4 m/s |

**What remains, as average per seed**

| Problem | Where | Vehicles | Reason |
| --- | --- | --- | --- |
| Teleports, 88 | Shornur Road with Punkunnam Railway Station Road (17), Swaraj Round with Shornur Road (12), Patturaikal Junction (9, 5 and 4), Museum Road with R C Bishop House Road (7), R C Bishop House Road (4) | Two-wheelers 55, cars 19, autorickshaws 8, buses 3, trucks 2 | About half give way without a gap, half stand in a queue. The signals nearby and all lanes at these junctions are guessed |
| Overlaps, 71 | Swaraj Round and its approaches (50), Museum Road with R C Bishop House Road (4) | Car and two-wheeler 26, two two-wheelers 17, autorickshaw and two-wheeler 7, two cars 5, bus and two-wheeler 4, others 13 | About four fifths happen on roads and not in junctions. A closer look at the earlier roads showed mostly partial overlaps, by 0.3 m sideways (median). Steps of half a second instead of one did not reduce them there, and only a fifth happened while people cross. The exact cause is open |

- The number of emergency stops fell because of the network, not because of slower traffic: they disappear in the trial `network-only`.
- In the short evening trials, teleports did not fall (10 ± 12 in the first version, 13 ± 8 with roadside activity and 7 ± 6 on the corrected roads, with 2, 3 and 3 seeds). The improvement on the first version shows over the whole day.
- About 0.1% of the vehicles are teleported. The delay is therefore too low for them and too high for those behind them.
- Overlaps are errors of the model and say nothing about road safety.
- The vehicles that never entered were due in the last second before 22:00. None waited for space.
- Gridlock means that at least half of 100 or more vehicles stand. It did not occur.
- Every road that can be reached had traffic in the average of the seeds. 460 of 1,712 segments never have enough vehicles for a speed.

`warnings.csv` in `results/` lists all warnings by junction, reason and vehicle type.

## Results

The slowest 15 minutes of each period, as mean ± standard deviation between the five seeds:

| Start | Average speed | Vehicles on the roads | Standing | Congested length |
| --- | --- | --- | --- | --- |
| 09:45 | 26.7 ± 0.9 km/h | 739 ± 45 | 104 ± 14 | 9.5 ± 1.3% |
| 14:45 | 31.4 ± 0.8 km/h | 359 ± 7 | 26 ± 7 | 6.8 ± 0.3% |
| 17:15 | 27.8 ± 1.1 km/h | 648 ± 13 | 83 ± 20 | 8.7 ± 0.3% |

The spread covers chance within the model only. The error from wrong assumptions is not known and can be much larger.

### Correction of the roads

Before and after the [corrected lanes](#corrected-lanes) and the assumptions for [minor roads](#minor-roads). Same demand and same five seeds:

| Normal weekday | Before | After |
| --- | --- | --- |
| Identifier | `1b9a24d03d77` | `9d0998462a8e` |
| Test cars on Swaraj Round, 09:00 to 11:00 | 19.3 ± 0.8 km/h | 18.4 ± 0.9 km/h |
| Test cars on Swaraj Round, 13:00 to 15:00 | 24.8 ± 1.3 km/h | 23.7 ± 1.6 km/h |
| Test cars on Swaraj Round, 17:00 to 19:00 | 21.0 ± 1.1 km/h | 19.5 ± 0.9 km/h |
| Swaraj Round, all traffic, morning / midday / evening | 18.0 / 24.0 / 19.3 km/h | 17.6 / 22.9 / 18.6 km/h |
| Busiest segment of the ring, morning / midday / evening | 1,298 / 1,006 / 1,324 vehicles/h | 1,356 / 1,066 / 1,403 vehicles/h |
| Whole area, slowest 15 minutes, morning / midday / evening | 27.1 / 31.8 / 28.2 km/h | 26.7 / 31.4 / 27.8 km/h |
| Teleported, all seeds | 462 | 439 |
| Overlapping vehicles, all seeds | 304 | 356 |
| Still driving at 22:00, all seeds | 778 | 786 |
| Never entered, all seeds | 8 | 8 |
| Emergency stops and gridlock | 0 | 0 |

- **The main conclusions hold.** Both peaks stay within the [plausible range](#comparison-with-the-survey-of-2004), midday stays above the off-peak value, and the simulation remains stable.
- **The ring is slightly busier and slower.** It carries 4 to 6% more vehicles and test cars are 1.0 to 1.5 km/h slower, because slower minor roads attract fewer drivers. Most of these changes in speed are about as large as the spread between seeds.
- **Overlapping vehicles rose by 17%.** Most are on Swaraj Round, which has more traffic. They remain an open weakness of the model.

The change was first tested on the evening peak with three seeds:

| Trial | Setting | Test cars, km/h | Ring, all traffic, km/h | Vehicles/h on the ring | Whole area, km/h | Standing | Still driving at 18:00 | Teleported | Overlaps |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `roads-before` | Mapped lanes and earlier widths and speeds | 20.4 ± 1.3 | 18.8 ± 1.0 | 1,359 | 28.5 ± 0.3 | 74 ± 5 | 762 ± 70 | 13 ± 8 | 10 ± 5 |
| `roads-lanes` | Corrected lanes only | 19.8 ± 1.5 | 18.2 ± 0.7 | 1,367 | 28.4 ± 0.3 | 74 ± 6 | 729 ± 77 | 11 ± 7 | 6 ± 5 |
| `roads-corrected` | **Corrected lanes and minor roads, chosen** | 19.9 ± 1.0 | 18.2 ± 0.2 | 1,445 | 28.4 ± 0.2 | 70 ± 1 | 710 ± 40 | 7 ± 6 | 10 ± 4 |
| `roads-slow-residential` | Also 20 instead of 25 km/h on residential roads | 17.8 ± 2.3 | 16.8 ± 0.2 | 1,477 | 26.0 ± 0.6 | 104 ± 13 | 806 ± 47 | 30 ± 14 | 16 ± 3 |

`roads-before` gives exactly the results of `demand-base` before the change. No calibration was needed, because the speed stayed within the plausible range. 20 km/h on residential roads was the first choice and is within the range too. It was dropped after the test, because no source supports the value and it had the largest effect of all changes, with four times as many teleports.

### Effect of the roadside activity

Same demand, same five seeds, both on the roads before their correction. The first version had no roadside activity.

| | Before | After |
| --- | --- | --- |
| Swaraj Round, all traffic, 09:00 to 11:00 | 37.8 ± 2.4 km/h | 18.0 ± 0.6 km/h |
| Swaraj Round, all traffic, 13:00 to 15:00 | 42.1 ± 0.8 km/h | 24.0 ± 0.5 km/h |
| Swaraj Round, all traffic, 17:00 to 19:00 | 40.1 ± 1.9 km/h | 19.3 ± 0.5 km/h |
| Swaraj Round, journey speed of test cars, 17:00 to 18:00 | 41.4 ± 0.4 km/h (2 seeds) | 20.4 ± 1.3 km/h (3 seeds) |
| Busiest segment of the ring, morning / midday / evening | 1,536 / 1,038 / 1,503 vehicles/h | 1,298 / 1,006 / 1,324 vehicles/h |
| Whole area, slowest 15 minutes, morning / midday / evening | 26.8 / 34.0 / 29.9 km/h | 27.1 / 31.8 / 28.2 km/h |
| Teleported, all seeds | 837 | 462 |
| Overlapping vehicles, all seeds | 1,163 | 304 |
| Emergency stops, all seeds | 4,269 | 0 |

All speeds of all traffic are distance divided by time. An earlier edition of this page gave 37 to 38 km/h, an average of speeds weighted by vehicles. With the present definition the same runs give the values above.

The ring is about half as fast, while the average of the whole area hardly changed. Traffic that avoids the slower centre and shorter waits at the other junctions offset each other there.

### Comparison with the survey of 2004

The [city report on Thrissur](https://www.adb.org/sites/default/files/project-documents//32300-02-thrissur-ind-tacr.pdf) of the Asian Development Bank gives in table 9-15, "Speed and Delay Characteristics at Selected Links", for Swaraj Round:

| | Published |
| --- | --- |
| Measure | Journey speed |
| Section | Swaraj Round, 2.00 km |
| Peak hour | 14.52 km/h |
| Off-peak hour | 21.43 km/h |
| Origin | "Primary Survey under ADB PPTA, 2004", a speed and delay survey |

The report does not state the clock time of the peak hour, the vehicle type, the number of runs or the method, and it does not define journey speed. By the usual definition, journey speed is the distance divided by the total time and includes every stop on the way. Elsewhere the report gives peak hours at junctions of 09:00 to 10:45 and 16:30 to 18:15.

For the same definition, a test car starts a lap of Swaraj Round every 10 minutes and its whole time counts. The test cars are not part of the demand. A car is assumed, as the vehicle of the survey is not known, and laps are measured over two hours, as the clock time is not known either.

| Journey speed | Survey 2004 | Simulated | Laps |
| --- | --- | --- | --- |
| Morning peak, 09:00 to 11:00 | 14.5 km/h for "peak hour" | 18.4 ± 0.9 km/h | 60 |
| Evening peak, 17:00 to 19:00 | 14.5 km/h for "peak hour" | 19.5 ± 0.9 km/h | 60 |
| Midday, 13:00 to 15:00 | 21.4 km/h for "off-peak hour" | 23.7 ± 1.6 km/h | 60 |

**Plausible range.** 14.5 to 21.4 km/h, the two values of the survey, is used as the range for the simulated peak. It is a rough guide only. The survey is more than 20 years old, and traffic, parking rules and the road surface may have changed in both directions. The upper part of the range fits better than the lower one, because the simulation has far less traffic: about 1,400 vehicles an hour on the busiest segment, against 5,919 passenger car units (PCU) an hour given for 2004. That value was not counted. It was projected from 2000 and is 10% of the daily traffic. With the 1.41 to 1.69 PCU per vehicle of two junctions counted in 2004, it is roughly 3,500 to 4,200 vehicles, so the simulation has about a third of it. The [Digital Twin](digital-twin.md#demand-levels) offers a second demand level with more traffic in the centre. Midday is above the off-peak value.

**This is not a validation.** The survey was used to choose the settings, so agreement with it proves nothing. No second value was found to test the result.

### Newer sources

No newer published speed for Swaraj Round was found, and no traffic count for it. The sources that could be opened and hold something about the centre:

| Source | Content | Use |
| --- | --- | --- |
| [IJTTE 2020, 10(1), 69–80](http://ijtte.com/uploads/2020-02-01/b2dd6d45-dea8-4a48ijtte.2020.10(1).07.pdf) | Observed passenger car units on ten roads of Thrissur, among them Municipal Office Road (141,918) and High Road (94,017). Period and date of the counts are not stated, and Swaraj Round is missing | Not used |
| [HealthBridge 2013, walkability in Thrissur](https://healthbridge.ca/dist/library/Livable_Cities_Thrissur_Report_2013.pdf) | Free parking of cars and motorcycles around Swaraj Round, and traffic at twice the capacity of the roads. No speeds | Reason for the closed lane |

Two studies from other places show that roadside activity alone can have an effect of this size:

- [Srivastava and Kumar 2023](https://doi.org/10.48084/etasr.5897): 27 to 32 km/h with little roadside activity and 13.4 to 16.8 km/h with much of it, on two-lane main roads in Varanasi.
- [A study of roadside parking](https://komunikacie.uniza.sk/pdfs/csl/2024/04/11.pdf): speeds 39 to 81% lower.

No published dwell time of buses in Kerala was found, so it is assumed.

### Adjustment

Settings were compared on short runs from 17:00 to 18:00 with a warm-up of 20 minutes. [`trials.toml`](../simulation/trials.toml) holds every setting that was tried, and `data/simulation/trials/results.json` the results. "Groups" are groups of people per hour at each central crossing. The first trials with all causes use 40 groups, crossings every 150 m and three times the attraction of the shopping streets. Speeds are in km/h, and the last three columns count problems per run. All trials in this table and the next used the roads before their [correction](#correction-of-the-roads). The three `demand` trials start from the chosen values, so repeating them now gives other results.

| Trial | Setting | Seeds | Test cars | Ring, all traffic | Vehicles/h on the ring | Teleported | Overlaps | Emergency stops |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `earlier` | Earlier version without causes at the roadside | 2 | 41.4 ± 0.4 | 38.8 ± 3.4 | 1,526 | 10 ± 12 | 24 ± 5 | 88 |
| `network-only` | Wider lanes and open lanes on short roads, no causes at the roadside | 2 | 41.5 ± 1.3 | 38.6 ± 2.1 | 1,504 | 27 ± 7 | 3 ± 1 | 0 |
| `all-causes` | All causes at the roadside with the first assumptions | 2 | 34.9 ± 0.1 | 33.1 ± 0.0 | 1,620 | 20 ± 7 | 4 ± 1 | 0 |
| `people-80` | 80 instead of 40 groups per hour at each central crossing | 2 | 30.7 ± 1.7 | 27.6 ± 2.2 | 1,512 | 42 ± 16 | 4 ± 2 | 0 |
| `people-80-every-100-m` | 80 groups and additional crossings every 100 m | 2 | 26.7 ± 0.5 | 24.4 ± 1.2 | 1,446 | 30 ± 30 | 8 ± 3 | 0 |
| `more-kerb-stops` | Twice the attraction of the shopping streets, so more vehicles stop there | 2 | 33.2 ± 1.4 | 30.2 ± 3.8 | 1,686 | 22 ± 27 | 6 ± 1 | 0 |
| `speed-60-percent` | Drivers aim for 60% of the speed limit on six central streets | 2 | 24.4 ± 1.0 | 24.3 ± 0.3 | 756 | 28 ± 2 | 4 ± 2 | 0 |
| `impatience-60` | Drivers accept the smallest gaps after 60 instead of 180 seconds | 2 | 35.7 ± 0.3 | 31.8 ± 0.6 | 1,602 | 20 ± 9 | 5 ± 0 | 0 |
| `impatience-60-gaps-half` | Also half the usual gap to vehicles with priority | 2 | 35.6 ± 0.1 | 32.1 ± 1.8 | 1,610 | 14 ± 8 | 4 ± 2 | 0 |
| `combined-a` | 60 groups, crossings every 100 m, full speed | 2 | 30.2 ± 0.9 | 26.8 ± 0.5 | 1,528 | 23 ± 1 | 5 ± 4 | 0 |
| `combined-b` | 60 groups, crossings every 100 m, 70% of the speed limit | 2 | 25.1 ± 0.7 | 24.2 ± 0.2 | 955 | 30 ± 23 | 4 ± 1 | 0 |
| `combined-c` | 60 groups, crossings every 100 m, 60% of the speed limit | 2 | 22.9 ± 0.2 | 21.3 ± 1.2 | 753 | 35 ± 7 | 5 ± 1 | 0 |
| `combined-d` | 40 groups, crossings every 150 m, 60% of the speed limit | 2 | 24.6 ± 1.2 | 24.4 ± 0.1 | 762 | 16 ± 11 | 3 ± 0 | 0 |
| `combined-e` | 80 groups, crossings every 100 m, 70% of the speed limit | 2 | 24.9 ± 1.0 | 22.9 ± 0.3 | 964 | 34 ± 16 | 4 ± 1 | 0 |
| `combined-f` | As combined-c, and smallest gaps after 30 seconds | 2 | 21.7 ± 1.5 | 22.0 ± 0.3 | 754 | 19 ± 10 | 4 ± 4 | 0 |
| `combined-g` | As combined-f with 80 groups | 2 | 21.7 ± 0.1 | 21.4 ± 0.2 | 750 | 19 ± 8 | 2 ± 1 | 0 |
| `combined-h` | As combined-f with 50% of the speed limit | 2 | 19.0 ± 0.2 | 19.3 ± 0.1 | 606 | 24 ± 14 | 6 ± 2 | 0 |
| `combined-i` | As combined-f with twice the attraction of the shopping streets | 2 | 21.9 ± 1.6 | 21.8 ± 0.0 | 809 | 18 ± 17 | 6 ± 1 | 0 |
| `volume-a` | 120 groups, crossings every 100 m, full speed | 2 | 23.3 ± 1.7 | 22.1 ± 1.3 | 1,362 | 27 ± 7 | 10 ± 3 | 0 |
| `volume-b` | 120 groups, crossings every 75 m, full speed | 2 | 22.5 ± 0.2 | 19.5 ± 1.0 | 1,360 | 32 ± 18 | 8 ± 1 | 0 |
| `volume-c` | As combined-f, and drivers prefer main roads | 2 | 21.0 ± 0.0 | 21.1 ± 0.1 | 1,204 | 56 ± 30 | 4 ± 1 | 0 |
| `volume-d` | As volume-b with twice the attraction of the shopping streets | 2 | 21.8 ± 0.4 | 20.3 ± 0.1 | 1,417 | 30 ± 4 | 6 ± 1 | 0 |
| `volume-e` | 160 groups, crossings every 75 m, full speed | 2 | 21.9 ± 0.5 | 19.2 ± 0.5 | 1,315 | 25 ± 14 | 4 ± 4 | 0 |
| `volume-f` | As volume-b with 80% of the speed limit | 2 | 22.3 ± 0.2 | 20.1 ± 0.6 | 1,092 | 10 ± 6 | 4 ± 2 | 0 |
| `forcing-a` | As volume-d, and drivers sometimes pull in front of slow vehicles with priority | 3 | 22.5 ± 0.4 | 20.4 ± 0.5 | 1,408 | 12 ± 5 | 7 ± 0 | 0 |
| `forcing-b` | As volume-d with a fifth of the usual gap after 10 seconds | 3 | 22.7 ± 0.7 | 20.2 ± 0.3 | 1,432 | 18 ± 11 | 11 ± 4 | 0 |
| `final-a` | As forcing-a with 160 groups | 3 | 20.4 ± 1.3 | 18.8 ± 1.0 | 1,359 | 13 ± 8 | 10 ± 5 | 0 |
| `final-b` | As forcing-a, and buses stand 35 instead of 25 seconds at a stop | 3 | 21.5 ± 0.7 | 19.5 ± 0.5 | 1,395 | 15 ± 9 | 10 ± 2 | 0 |
| `demand-base` | Chosen values with 90,000 trips | 3 | 20.4 ± 1.3 | 18.8 ± 1.0 | 1,359 | 13 ± 8 | 10 ± 5 | 0 |
| `demand-minus-20` | 20% fewer trips | 3 | 22.9 ± 1.3 | 20.4 ± 1.2 | 1,167 | 4 ± 4 | 5 ± 4 | 0 |
| `demand-plus-20` | 20% more trips | 3 | 18.2 ± 1.1 | 17.3 ± 0.6 | 1,502 | 17 ± 7 | 13 ± 2 | 0 |

- `final-a` was chosen. Its journey speed lies within the range without a lower speed limit, and the ring keeps about nine tenths of its traffic. The other settings within the range have less traffic on the ring or, like `volume-c`, longer queues and more teleports. `demand-base` repeats it with the values of `assumptions.toml` and gives the same result.
- A lower speed limit on central streets also reached the range, but up to half of the drivers then avoided the ring. This would distort scenarios with closed roads.
- The chosen values are at the high end: 160 groups an hour are one in 22 seconds, at crossings every 75 m. They probably stand in for causes that are missing, such as more traffic and vehicles that search for parking.
- With 2 or 3 seeds, differences of about 1 km/h or 10 teleports can be chance.

### Sensitivity to the demand

Evening peak from 17:00 to 18:00 with three seeds, all other values unchanged:

| Trips a day | Test cars, km/h | Ring, all traffic, km/h | Vehicles/h on the ring | Whole area, km/h | Standing | Teleported |
| --- | --- | --- | --- | --- | --- | --- |
| 72,000 (20% fewer) | 22.9 ± 1.3 | 20.4 ± 1.2 | 1,167 | 30.3 ± 0.6 | 42 ± 7 | 4 ± 4 |
| 90,000 (chosen) | 20.4 ± 1.3 | 18.8 ± 1.0 | 1,359 | 28.5 ± 0.3 | 74 ± 5 | 13 ± 8 |
| 108,000 (20% more) | 18.2 ± 1.1 | 17.3 ± 0.6 | 1,502 | 26.6 ± 0.6 | 120 ± 14 | 17 ± 7 |

20% more or fewer trips change the journey speed on the ring by about 2 km/h, about twice the spread between seeds. Standing vehicles react more strongly, by about −43% and +63%.

## Definitions

| Value | Definition |
| --- | --- |
| Speed | Distance driven by all vehicles divided by their time on the segment, both directions together. Time at a bus stop or at the kerb is left out, delay behind such a vehicle is included |
| Journey speed | Length of a lap of Swaraj Round divided by the whole time of a test car, with every stop on the way |
| Free flow | The same speed in a reference run with single vehicles, five for each road and direction. It includes slowing down for bends, junctions and signals, but no people crossing |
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

New results replace the old ones in one transaction, together with the settings of the Digital Twin. If a run stops before that, the pages keep showing the complete earlier results. Afterwards, scenarios of the earlier roads are marked as outdated. `load` refuses results that do not belong to the present roads and assumptions.

## Limitations

- The simulation is not validated. One speed survey from 2004 was used for adjustment, and there are no counts, newer travel times or signal timings.
- Traffic on the ring is about a third of the published estimate for 2004. Closing a road could therefore cause longer queues in reality than in the simulation.
- The numbers of people crossing, stops at the kerb and dwell times are assumptions. Side streets have no roadside activity.
- Pedestrians are not simulated one by one, and parked vehicles only take a lane. Vehicles that search for a parking space are missing.
- Buses have no timetables or lines. In 2000, about 8,900 bus trips a day used the main roads into the city. The simulation has about 1,900 buses.
- Road works, weather, events and police control are missing.
- Traffic that would drive around the area is not modelled, and routes outside it are unknown.
- Most lane counts and speeds are assumptions of the [road network](road-network.md).
- Eleven one-way carriageways have [corrected lanes](#corrected-lanes). Two more with 0.6 km keep four lanes, which may be too many. Other one-way roads with four mapped lanes and no split by direction were not judged, among them another part of Thrissur-Shornur Road.
- Widths and speeds of [minor roads](#minor-roads) are assumptions. No survey of them was found.
- Drivers keep to lanes more than in real mixed traffic, and vehicles in opposite directions never hinder each other.
- One weekday is simulated. Weekends, holidays and festivals differ.

## Licences

| Part | Terms |
| --- | --- |
| Eclipse SUMO | [EPL-2.0](https://www.eclipse.org/legal/epl-2.0/) or GPL-2.0-or-later. It is installed as a package and run as a separate program. No part of it is included in this repository |
| Roads, bus stops and crossings | © OpenStreetMap contributors, [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/) |

The SUMO network is derived from OpenStreetMap, so the terms described for the [road network](road-network.md#source-and-licence) apply to it as well. This is a summary and not legal advice.

## Sources

- Asian Development Bank, TA 4106-IND, City Report Thrissur, which cites surveys by NATPAC from 2000 and 2001 and a survey from 2004. Speeds in table 9-15
- The sources listed under [Newer sources](#newer-sources)
- Onmanorama, 23 July 2024, on the draft Comprehensive Mobility Plan for Kochi
- Agrawal et al. (2026), Beyond Lanes, arXiv:2608.00602
- [SUMO documentation](https://eclipse.dev/sumo/docs/)
