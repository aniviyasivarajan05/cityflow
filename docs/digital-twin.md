# Digital Twin

The Digital Twin closes roads in the [traffic simulation](simulation.md) of central Thrissur and compares the traffic with and without the closure. The page is at http://localhost:3000/digital-twin.

**The results are not measurements and not a forecast of real traffic.** They show what happens in the simulation if its assumptions hold. They must not be used to plan or approve a closure. **Emergency vehicle access is not modelled**, so the results say nothing about ambulances, the fire service or evacuation.

## Commands

Commands are for PowerShell and start from the project root. PostgreSQL and Redis must be running, and the [simulation](simulation.md#commands) must have been run once for the stored road network. An existing virtual environment needs the packages again, because the worker uses Redis:

```powershell
.\.venv-simulation\Scripts\python.exe -m pip install -r simulation\requirements-dev.txt
```

Start the worker, which runs the simulations, and leave its window open:

```powershell
.\.venv-simulation\Scripts\python.exe -m simulation worker
```

Ctrl+C stops it. A scenario that was running starts again with the next worker.

| Command | Task |
| --- | --- |
| `simulation worker` | Applies the migrations, stores the settings and runs waiting scenarios one after another |
| `simulation examples` | Adds the example scenarios at both demand levels to the queue, unless they have a result |
| `simulation setup` | Stores the settings alone. Needed after a change in `scenarios.toml` if no worker is started |

Demand levels, limits, seeds and examples are in [`simulation/scenarios.toml`](../simulation/scenarios.toml).

## Demand levels

Both levels are assumptions. Neither describes measured traffic.

| | Standard | Busy centre |
| --- | --- | --- |
| Trips a day | 90,000, as on the City Traffic page | 90,000 and 30,000 more that pass Swaraj Round on their way through the area |
| Groups of people at each central crossing in the busiest hour | 160 | 40 |
| Vehicles an hour on the busiest part of Swaraj Round, 17:00 to 18:00 | 1,463 | 2,214 |
| Speed on the Round | 17.5 km/h | 16.1 km/h |

The additional trips follow the same hours and vehicle mix. They run between two edges of the area and pass a point of the Round, chosen only where this makes the way at most 1.5 times as long. The other trips are the same at both levels.

Fewer people cross at this level because the crossings of the standard level were adjusted until the speed on the Round fitted the survey of 2004. They stand for all delays there, including those from missing vehicles. With more vehicles, that delay would count twice.

### Comparison with the estimate for 2004

The [city report on Thrissur](https://www.adb.org/sites/default/files/project-documents//32300-02-thrissur-ind-tacr.pdf) gives 5,919 passenger car units (PCU) in the peak hour of 2004 for the busier of two sections of Swaraj Round, in table 9-17. The comparison with the simulation needs care:

- **Not a count.** The value was projected from 4,870 PCU in 2000 with 5% growth a year.
- **Not an observed peak hour.** In both years it is exactly 10% of the daily traffic, so it appears to be a share and not a count of one hour. The clock time is not given.
- **Another unit.** PCU weigh vehicles by size. Two junctions counted in 2004 had 1.41 and 1.69 PCU per vehicle, so 5,919 PCU are roughly 3,500 to 4,200 vehicles.
- **Another day.** The daily value covers 24 hours, the simulated day 16.

The simulation counts vehicles. It has about 1,460 an hour at the standard level and 2,210 at "Busy centre", which is roughly 35 to 42% and 53 to 63% of the estimate. The gap is real, and neither the unit nor the hour explains it.

The standard level has slightly more traffic on the Round here than on the City Traffic page, with about 1,370 vehicles in the same hour. For the comparison, drivers without knowledge of the closure keep to a usual route that does not avoid queues.

"Busy centre" is the highest stable level that was found. Short runs from 16:40 to 18:20 with three seeds each led to it:

| Additional trips a day | Vehicles an hour, busiest part | Speed on the Round | Vehicles on the roads at 17:15, 17:45 and 18:15 | Teleported | Longest gridlock | Result |
| --- | --- | --- | --- | --- | --- | --- |
| 0 (standard) | 1,463 | 17.5 km/h | 759, 809, 645 | 24 | 0 min | Stable |
| 25,000 | 2,201 | 18.0 km/h | 1,231, 1,381, 1,375 | 71 | 0 min | Stable |
| **30,000** | **2,214** | **16.1 km/h** | **1,365, 1,613, 1,494** | **68** | **0 min** | **Highest stable level** |
| 35,000 | 2,308 | 13.9 km/h | 1,497, 1,880, 2,181 | 133 | 5 min | Keeps filling up in two of the three seeds |

Values are averages of the seeds, except for the longest gridlock. A gridlock is a time in which at least half of the vehicles stand. In runs before these with two seeds, 50,000 additional trips led to a gridlock within an hour, and 60 groups an hour at the crossings let the roads fill up with 35,000. The search took about 23 minutes of computing time, with up to six runs at a time.

## Scenarios

A scenario has a name, closed road segments, a closed direction for each if wanted, the start and end of the closure, a time window that is compared, and a demand level. The API checks it before it is queued, and the worker checks it again.

| Rule | Limit |
| --- | --- |
| Closed segments | 1 to 40, all inside the study area and with traffic in the chosen direction |
| Closure | 15 to 90 minutes, within the time window |
| Time window | 30 to 90 minutes between 06:30 and 21:30, in steps of 15 minutes |
| Isolated roads | At most 5% of the road length of the study area |
| Waiting scenarios | 10 |

A road is isolated if vehicles can no longer both reach and leave it. A larger isolated area is refused with its number of segments, length, share and some road names. A smaller one is accepted with a note, and its trips are counted as described below.

Two examples are included. They are invented for demonstration and are not official plans:

- **Municipal Office Road closed at Swaraj Round:** one segment of 74 m, from 17:00 to 18:00
- **Festival closure of Swaraj Round:** all 22 segments, from 17:00 to 18:00. This also cuts off 3.5 km (2.7%) of short roads that lead only to the Round

## Method

**Same traffic.** Each scenario runs with and without the closure for three seeds (101, 102 and 103). Both runs of a seed have the same trips, departure times, vehicles, informed drivers and people at the crossings. The run without the closure is kept and used again for other scenarios with the same window and demand level.

**Times.** A run starts 20 minutes before the window, so that the roads are filled, and ends 20 minutes after it, so that trips of the window can finish. Only trips that should start within the window are compared.

**Drivers.**

- 70% know of the closure (`routes.informed_share`, an assumption). They choose their way with it at the start, or look for another one within 5 minutes if they are already driving.
- 30% do not. They set out on their usual route, which is found on empty roads before any run and is the same with and without the closure. They notice the closure on the last roads before it, up to about 150 m ahead, or before a road that leads only to it. There they look for another way, and some have to drive back.
- Vehicles on a closed road or right before it at the start of the closure may still drive off. So may those that had a stop, an end or a planned point there in the 15 minutes before, because they can be later in this run, and any that are caught where they cannot turn around.
- Bus stops and stops at the kerb on closed roads are left out. The additional trips of "Busy centre" need not pass the Round while it is closed. Buses look for another way like other vehicles.
- Nobody changes the time, the destination or the means of transport.

**Trips that fail.** Every trip of the window has exactly one outcome, and all are shown:

| Outcome | Meaning |
| --- | --- |
| Completed | Arrived before the end of the run |
| Still driving at the end | Started but did not arrive |
| Waited to start until the end | Found no gap to enter the road |
| Could not start | The start was closed or isolated at that time |
| Could not reach the destination | The destination was closed or isolated. If the vehicle was already driving, it ends where it was at the start of the closure |

Averages over completed trips alone can hide the damage of a closure. Travel time, delay and distance therefore use only trips that were completed in both runs, and the number of trips that were not completed comes first. A second travel time includes unfinished trips up to the end of the run. It is a lower limit, because these trips would take longer.

**Control.** A road that only four vehicles used in three runs was closed for a check. Such a closure should change nothing. Travel time differed by −2 ± 5 s and no key figure was clear. An earlier version of the method had failed this check with −10 ± 7 s, because SUMO chose the usual routes itself in one of the two runs. Of the 1,714 roads, 22 passed the test described below by chance, 8 of them with at least 10 vehicles.

**Figures.** Travel time includes the wait to enter the road. Delay is the time lost against free driving, without stops on purpose. The queue length adds up the queues of all lanes, averaged over the window. Queues at a junction include those at crossings on the roads that lead to it. Stuck vehicles that SUMO moved on (teleported) are counted for the whole run.

**Random variation.** Each figure has the standard deviation between the seeds. The differences by seed are compared with zero in a paired t-test at 95%. A difference that does not pass is called not clear with 3 repetitions. It can be large and still not pass if it varies much between the seeds, so this does not prove that there is no effect. With hundreds of roads, a few pass by chance, as the control shows. Lists of roads contain only differences that pass and at least 10 vehicles in the window. A named road appears once, with its most affected segment. Junctions are listed in two groups, up to ten clear increases of the average queue first and then up to ten that are not clear, each of at least 1 m. The stored examples were compared before this rule and hold only the ten largest increases of both kinds, so smaller clear ones may be missing there.

## Results of the examples

Averages of three seeds ± standard deviation between them, for trips from 17:00 to 18:00. Bold differences are clear, the others are not clear with 3 repetitions:

| | One road, Standard | One road, Busy centre | Full Round, Standard | Full Round, Busy centre |
| --- | --- | --- | --- | --- |
| Trips in the hour | 7,894 | 10,504 | 7,894 | 10,504 |
| Not completed without the closure | 0 ± 0 | 164 ± 19 | 0 ± 0 | 164 ± 19 |
| Not completed with the closure | 47 ± 3 | 263 ± 128 | 813 ± 26 | 985 ± 89 |
| Change: could not start | **+28 ± 2** | **+28 ± 2** | **+484 ± 49** | **+484 ± 49** |
| Change: could not reach the destination | **+19 ± 2** | **+19 ± 2** | **+313 ± 27** | **+313 ± 27** |
| Change: still driving at the end | 0 ± 1 | +54 ± 109 | +15 ± 27 | +27 ± 94 |
| Change: trips not completed | **+47 ± 3** | +99 ± 109 | **+813 ± 26** | **+821 ± 91** |
| Change: travel time, s | +5 ± 17 | +18 ± 29 | +11 ± 20 | +25 ± 37 |
| Change: delay, s | +1 ± 16 | +11 ± 29 | −10 ± 19 | +11 ± 35 |
| Change: distance, m | **+36 ± 2** | **+43 ± 14** | **+142 ± 8** | +17 ± 23 |
| Change: travel time with unfinished trips, s | +5 ± 17 | +20 ± 38 | +13 ± 23 | +28 ± 42 |
| Change: length of all queues, m | +2 ± 81 | +24 ± 178 | −25 ± 87 | +175 ± 233 |
| Change: stopped vehicles | +2 ± 20 | +1 ± 63 | −2 ± 26 | +52 ± 71 |

In the simulation:

- **The damage appears in the trips that fail.** With the full Round closed, about 800 more trips are not completed at either level. Most start or end on a closed or isolated road. The average travel time of the other trips does not change clearly, so it would hide this.
- **Detours are longer in three of the four cases.** At the standard level, they add about 140 m to a trip with the full Round closed and 36 m with one road closed. At "Busy centre" with the full Round closed, the increase is not clear.
- **Traffic moves to smaller roads around the centre.** With the full Round closed, Kunnath Mana Lane goes from 509 to 1,264 vehicles an hour at the standard level, and from 740 to 1,678 at "Busy centre". Whether these lanes could carry that in reality is not known, see [below](#roads-that-gain-the-most-traffic).
- **"Busy centre" varies more.** About 160 trips are unfinished even without a closure, and the spread between the seeds is large. With this spread, a change of travel time would have to exceed about 70 to 90 seconds to pass the test.

### Roads that gain the most traffic

The ten entries with the largest clear increase, with the full Round closed at "Busy centre", in vehicles an hour for both directions together:

| Road, segment length | Class | Vehicles an hour, without → with | Change | Direction | Lanes in the simulation | Width of a lane | Buses and trucks |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Kunnath Mana Lane, 156 m | Tertiary | 740 → 1,678 | +938 ± 45 | Two-way (assumed) | 1 each way (assumed) | 3.5 m | Yes |
| Mannath Lane, 60 m | Tertiary | 533 → 1,387 | +854 ± 34 | Two-way (assumed) | 1 each way (assumed) | 3.5 m | Yes |
| St. Mary's College Road, 78 m | Tertiary | 271 → 993 | +722 ± 106 | Two-way (assumed) | 1 each way (assumed) | 3.5 m | Yes |
| Paliyam Road, 95 m | Unclassified | 318 → 1,039 | +721 ± 24 | Two-way (assumed) | 1 each way (assumed) | 3.5 m | Yes |
| Thekkemadam Road, 55 m | Residential | 157 → 831 | +674 ± 49 | Two-way (assumed) | 1 each way (assumed) | 1.75 m | No |
| Ikkanda Varrier Road, 207 m | Primary | 686 → 1,348 | +662 ± 108 | One-way (mapped) | 4 (mapped) | 3.5 m | Yes |
| Unnamed roundabout, 2 m | Primary | 491 → 1,092 | +601 ± 52 | One-way (mapped) | 2 (assumed) | 3.5 m | Yes |
| Unnamed roundabout, 9 m | Primary | 483 → 1,080 | +598 ± 46 | One-way (mapped) | 2 (assumed) | 3.5 m | Yes |
| Ikkanda Warrier Road, 117 m | Primary | 473 → 1,070 | +597 ± 45 | One-way (mapped) | 4 (mapped) | 3.5 m | Yes |
| Mahakavi Vyloppilli Sreedhara Menon Road, 70 m | Residential | 197 → 741 | +544 ± 23 | Two-way (assumed) | 1 each way (assumed) | 1.75 m | No |

Direction, lanes and vehicles are the same in the stored road network and in the simulation. What is mapped and what is assumed:

- **Width.** None of these roads has a width in OpenStreetMap, nor has any other road of the study area. The simulation uses 3.5 m for each lane, from a survey of two main roads in 2004. A two-way road with one lane in total has 1.75 m for each direction.
- **Lanes.** Mapped only on Ikkanda Varrier Road and Ikkanda Warrier Road. All others follow the [assumptions by road class](road-network.md), as do 83% of the road length of the study area.
- **Direction.** One-way traffic is mapped on Ikkanda Varrier Road, Ikkanda Warrier Road and the roundabout. The other roads have no direction in the source and count as two-way.
- **Vehicles.** No limits for vehicle types are mapped. Buses and trucks are allowed on all roads except residential ones, which is an assumption. That includes Kunnath Mana Lane, Mannath Lane and Paliyam Road.
- **Speed.** Assumed by road class on all of them.

These roads may therefore carry more traffic in the simulation than in reality:

- Kunnath Mana Lane, Mannath Lane, St. Mary's College Road and Paliyam Road are simulated as two full lanes with 7 m in total. If they are narrower, vehicles that meet would have to slow down or wait.
- On Thekkemadam Road and Mahakavi Vyloppilli Sreedhara Menon Road, both directions share 3.5 m, but vehicles that meet do not hinder each other in the simulation.
- Side streets have no parked vehicles, people crossing or stops at the kerb.
- Both carriageways of Ikkanda Varrier Road and Ikkanda Warrier Road are one-way with `lanes=4`, `lanes:forward=2` and `lanes:backward=2`. The four lanes probably count both carriageways, but the simulation uses four on each. This applies to 13 one-way carriageways with 4.6 km in the study area.

**Computing time** on a laptop with 8 cores (AMD Ryzen 7 7840U), for a window of one hour with three seeds:

| | Standard | Busy centre |
| --- | --- | --- |
| With new runs without the closure | 4.5 minutes | 8.4 minutes |
| With stored runs without the closure | 2.4 minutes | 4.6 minutes |

The page estimates the time of a new scenario from earlier ones.

## Background jobs

```text
Page ── API ──> PostgreSQL (scenarios, states, results)
         │              ▲
         └──> Redis ────┤
              (queue)   │
                 └──> Worker ──> up to six SUMO processes
```

The API checks a scenario, stores it and puts its id into a Redis list. It never runs SUMO or waits for it. The worker is a separate process that takes one scenario at a time.

| State | Meaning |
| --- | --- |
| `queued` | Waits for the worker |
| `running` | Is simulated. Progress is the simulated part of all runs |
| `finished` | Results are stored |
| `failed` | Ended with an error, which is shown, or reached the limit of 30 minutes |
| `cancelled` | Stopped on request |

- **Reuse.** An identical scenario with the same roads and assumptions is not simulated again. The name does not count. A unique index prevents duplicates.
- **Cancel.** A waiting scenario ends at once. The worker stops a running one within a few seconds. If no worker is running, the API ends it.
- **Restart.** PostgreSQL holds the state, so an emptied Redis loses nothing. An interrupted scenario is queued again when the worker starts. If the worker ends twice during the same scenario, the scenario fails, so that it cannot block the others.
- **One worker.** A lock in the database prevents a second one. On Windows, SUMO also ends if the worker is killed.
- **Standby.** While a scenario runs, the worker asks Windows not to go into standby. It changes no setting, and the request ends with the scenario. On battery, Windows may ignore it. A computer in standby computes very slowly, and that time counts towards the limit, so connect it to power for long scenarios.
- **Sign of life.** The worker renews a key in Redis every 3 seconds, which expires after 20 seconds. Without it, the page says that the worker is not running and shows the command.

Results are in the tables `scenarios`, `scenario_segments` and `twin_settings` of the `simulation` schema, added by migration `0008`. Files are below `data/simulation/scenarios/`. Those of a closure are removed after the comparison, and those of the six baselines used last are kept, at about 130 to 180 MB each.

## API

| Endpoint | Response |
| --- | --- |
| `GET /api/v1/digital-twin/info` | Release of SUMO (`program`), identifier of the roads and settings (`version`), demand levels with their measured computing time, limits and method |
| `GET /api/v1/digital-twin/roads` | Roads that can be closed, with their directions |
| `GET /api/v1/digital-twin/scenarios` | The latest 50 scenarios and the state of the worker |
| `POST /api/v1/digital-twin/scenarios` | 201 for a new scenario, 200 for an identical one, 422 with an explanation, 409 if too many wait, 503 without Redis |
| `GET /api/v1/digital-twin/scenarios/{id}` | State and, once finished, the comparison |
| `POST /api/v1/digital-twin/scenarios/{id}/cancel` | 409 if the scenario has already ended |

`direction` is `both`, `forward` or `backward`. Forward runs along the shape of the road. The page names it by the compass.

The API has no user accounts. Anyone who can reach it can start and cancel simulations, so it is meant for a local computer.

## Limitations

- All [limitations of the simulation](simulation.md#limitations) apply. It is not validated against counts.
- Emergency vehicles, evacuation and access for residents are not modelled.
- Traffic on the Round is below the estimate for 2004 at both levels, so real queues could be longer.
- Traffic does not leave the study area, so detours over the bypass and queues beyond the edge are missing.
- There are no signs, diversions, traffic police or changed signals, and drivers do not adapt over several days.
- During a festival, fewer or other trips would be made. The example keeps the usual demand of a weekday.
- Narrow roads may carry more traffic than in reality. Widths and most numbers of lanes are assumed, vehicles that meet do not slow each other down, and side streets have no roadside activity. Detours through them may therefore look easier than they would be.
- Three seeds show large and steady effects only.
