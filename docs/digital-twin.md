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
| Vehicles an hour on the busiest part of Swaraj Round, 17:00 to 18:00 | 1,551 | 2,328 |
| Speed on the Round | 18.1 km/h | 15.1 km/h |

The additional trips follow the same hours and vehicle mix. They run between two edges of the area and pass a point of the Round, chosen only where this makes the way at most 1.5 times as long. The other trips are the same at both levels.

Fewer people cross at this level because the crossings of the standard level were adjusted until the speed on the Round fitted the survey of 2004. They stand for all delays there, including those from missing vehicles. With more vehicles, that delay would count twice.

### Comparison with the estimate for 2004

The [city report on Thrissur](https://www.adb.org/sites/default/files/project-documents//32300-02-thrissur-ind-tacr.pdf) gives 5,919 passenger car units (PCU) in the peak hour of 2004 for the busier of two sections of Swaraj Round, in table 9-17. The comparison with the simulation needs care:

- **Not a count.** The value was projected from 4,870 PCU in 2000 with 5% growth a year.
- **Not an observed peak hour.** In both years it is exactly 10% of the daily traffic, so it appears to be a share and not a count of one hour. The clock time is not given.
- **Another unit.** PCU weigh vehicles by size. Two junctions counted in 2004 had 1.41 and 1.69 PCU per vehicle, so 5,919 PCU are roughly 3,500 to 4,200 vehicles.
- **Another day.** The daily value covers 24 hours, the simulated day 16.

The simulation counts vehicles. It has about 1,550 an hour at the standard level and 2,330 at "Busy centre", which is roughly 37 to 44% and 55 to 67% of the estimate. The gap is real, and neither the unit nor the hour explains it.

The standard level has slightly more traffic on the Round here than on the City Traffic page, with about 1,440 vehicles in the same hour. For the comparison, drivers without knowledge of the closure keep to a usual route that does not avoid queues.

"Busy centre" is the highest stable level that was found. Short runs from 16:40 to 18:20 with three seeds each led to it. After the [correction of the roads](simulation.md#correction-of-the-roads), all levels except the highest were tested again:

| Additional trips a day | Vehicles an hour, busiest part | Speed on the Round | Vehicles on the roads at 17:15, 17:45 and 18:15 | Teleported | Longest gridlock | Result |
| --- | --- | --- | --- | --- | --- | --- |
| 0 (standard) | 1,551 | 18.1 km/h | 743, 745, 634 | 17 | 0 min | Stable |
| 25,000 | 2,300 | 17.7 km/h | 1,177, 1,361, 1,355 | 55 | 0 min | Stable |
| **30,000** | **2,328** | **15.1 km/h** | **1,359, 1,639, 1,584** | **95** | **2 min** | **Highest stable level, close to the limit** |
| 35,000, earlier roads | 2,308 | 13.9 km/h | 1,497, 1,880, 2,181 | 133 | 5 min | Keeps filling up in two of the three seeds |

Values are averages of the seeds, except for the longest gridlock. A gridlock is a time in which at least half of the vehicles stand. On the earlier roads, 30,000 additional trips gave 2,214 vehicles an hour, 16.1 km/h, 68 teleports and no gridlock. The level is kept, so that results before and after the correction have the same demand. It is now closer to its limit: one of the three seeds has a gridlock of 2 minutes. In earlier runs with two seeds, 50,000 additional trips led to a gridlock within an hour, and 60 groups an hour at the crossings let the roads fill up with 35,000.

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

**Control.** `simulation control` closes the least used road from 17:00 to 18:00, which should change nothing. On the corrected roads, travel time differed by −7 ± 20 s with 5 seeds and by +13 ± 10 s with 3 seeds, and no key figure was clear. So chance alone can change the average travel time by 10 to 20 seconds, and smaller effects cannot be recognised. An earlier version of the method had failed this check on the earlier roads with −10 ± 7 s, because SUMO chose the usual routes itself in one of the two runs. Of the 1,714 roads, 48 passed the test described below with 5 seeds and 79 with 3, nearly all with at least 10 vehicles. See [alerts.md](alerts.md#closing-an-almost-unused-road) for all figures.

**Figures.** Travel time includes the wait to enter the road. Delay is the time lost against free driving, without stops on purpose. The queue length adds up the queues of all lanes, averaged over the window. Queues at a junction include those at crossings on the roads that lead to it. Stuck vehicles that SUMO moved on (teleported) are counted for the whole run.

**Random variation.** Each figure has the standard deviation between the seeds. The differences by seed are compared with zero in a paired t-test at 95%. A difference that does not pass is called not clear with 3 repetitions. It can be large and still not pass if it varies much between the seeds, so this does not prove that there is no effect. With hundreds of roads, a few pass by chance, as the control shows. Lists of roads contain only differences that pass and at least 10 vehicles in the window. A named road appears once, with its most affected segment. Junctions are listed in two groups, up to ten clear increases of the average queue first and then up to ten that are not clear, each of at least 1 m.

## Results of the examples

Averages of three seeds ± standard deviation between them, for trips from 17:00 to 18:00. Bold differences are clear, the others are not clear with 3 repetitions:

| | One road, Standard | One road, Busy centre | Full Round, Standard | Full Round, Busy centre |
| --- | --- | --- | --- | --- |
| Trips in the hour | 7,894 | 10,504 | 7,894 | 10,504 |
| Not completed without the closure | 0 ± 0 | 242 ± 93 | 0 ± 0 | 242 ± 93 |
| Not completed with the closure | 46 ± 3 | 261 ± 87 | 816 ± 34 | 1,003 ± 157 |
| Change: could not start | **+28 ± 2** | **+28 ± 2** | **+485 ± 46** | **+485 ± 46** |
| Change: could not reach the destination | **+18 ± 3** | **+18 ± 3** | **+313 ± 30** | **+313 ± 30** |
| Change: still driving at the end | 0 ± 0 | −26 ± 136 | +19 ± 22 | −33 ± 206 |
| Change: trips not completed | **+46 ± 3** | +19 ± 134 | **+816 ± 34** | **+761 ± 250** |
| Change: travel time, s | +10 ± 9 | +31 ± 53 | **+21 ± 1** | +28 ± 41 |
| Change: delay, s | +6 ± 9 | +23 ± 50 | **−7 ± 1** | +8 ± 39 |
| Change: distance, m | **+36 ± 5** | **+52 ± 14** | **+151 ± 7** | +18 ± 12 |
| Change: travel time with unfinished trips, s | +10 ± 9 | +29 ± 57 | **+23 ± 4** | +26 ± 59 |
| Change: length of all queues, m | +36 ± 53 | +186 ± 303 | +13 ± 7 | +280 ± 198 |
| Change: stopped vehicles | +6 ± 14 | +38 ± 89 | +3 ± 5 | +72 ± 76 |

In the simulation:

- **The damage appears in the trips that fail.** With the full Round closed, about 760 to 820 more trips are not completed. Most start or end on a closed or isolated road. The average travel time of the other trips changes by less than half a minute, so it would hide this.
- **Detours are longer in three of the four cases.** At the standard level, they add about 150 m to a trip with the full Round closed and 36 m with one road closed. At "Busy centre" with the full Round closed, the increase is not clear.
- **Travel time rises clearly in one case.** With the full Round closed at the standard level, completed trips take about 21 s longer. Their delay falls by 7 s, so the longer way outweighs the lost time. Both changes are small.
- **Traffic moves to smaller roads around the centre.** With the full Round closed, Kunnath Mana Lane goes from 259 to 923 vehicles an hour at the standard level, and from 365 to 1,271 at "Busy centre". Whether these lanes could carry that in reality is not known, see [below](#roads-that-gain-the-most-traffic).
- **"Busy centre" varies more.** About 240 trips are unfinished even without a closure, and the spread between the seeds is large. With this spread, a change of travel time would have to exceed about 100 to 130 seconds to pass the test.

### Before and after the correction of the roads

The same scenarios, trips and seeds, before (`73ab3cb6d959`) and after (`1f99bcf6b7fe`) the [correction of lanes and minor roads](simulation.md#correction-of-the-roads):

| | One road, Standard | One road, Busy centre | Full Round, Standard | Full Round, Busy centre |
| --- | --- | --- | --- | --- |
| Not completed without the closure, before | 0 ± 0 | 164 ± 19 | 0 ± 0 | 164 ± 19 |
| Not completed without the closure, **after** | 0 ± 0 | 242 ± 93 | 0 ± 0 | 242 ± 93 |
| Change: trips not completed, before | **+47 ± 3** | +99 ± 109 | **+813 ± 26** | **+821 ± 91** |
| Change: trips not completed, **after** | **+46 ± 3** | +19 ± 134 | **+816 ± 34** | **+761 ± 250** |
| Change: travel time, s, before | +5 ± 17 | +18 ± 29 | +11 ± 21 | +25 ± 37 |
| Change: travel time, s, **after** | +10 ± 9 | +31 ± 53 | **+21 ± 1** | +28 ± 41 |
| Change: delay, s, before | +1 ± 16 | +11 ± 29 | −10 ± 19 | +11 ± 35 |
| Change: delay, s, **after** | +6 ± 9 | +23 ± 50 | **−7 ± 1** | +8 ± 39 |
| Change: distance, m, before | **+36 ± 2** | **+43 ± 14** | **+142 ± 8** | +17 ± 23 |
| Change: distance, m, **after** | **+36 ± 5** | **+52 ± 14** | **+151 ± 7** | +18 ± 12 |
| Change: length of all queues, m, before | +3 ± 81 | +24 ± 178 | −25 ± 87 | +175 ± 233 |
| Change: length of all queues, m, **after** | +36 ± 53 | +186 ± 303 | +13 ± 7 | +280 ± 198 |
| Change: stopped vehicles, before | +2 ± 20 | +1 ± 63 | −2 ± 26 | +52 ± 71 |
| Change: stopped vehicles, **after** | +6 ± 14 | +38 ± 89 | +3 ± 5 | +72 ± 76 |
| Teleported without the closure, before | 24 ± 11 | 68 ± 14 | 24 ± 11 | 68 ± 14 |
| Teleported without the closure, **after** | 17 ± 18 | 95 ± 59 | 17 ± 18 | 95 ± 59 |
| Teleported with the closure, before | 24 ± 7 | 108 ± 57 | 50 ± 44 | 128 ± 59 |
| Teleported with the closure, **after** | 22 ± 3 | 75 ± 13 | 46 ± 14 | 185 ± 41 |
| Overlaps without the closure, before | 10 ± 6 | 50 ± 2 | 10 ± 6 | 50 ± 2 |
| Overlaps without the closure, **after** | 15 ± 3 | 58 ± 9 | 15 ± 3 | 58 ± 9 |
| Overlaps with the closure, before | 15 ± 6 | 64 ± 6 | 9 ± 1 | 41 ± 2 |
| Overlaps with the closure, **after** | 17 ± 5 | 76 ± 3 | 11 ± 3 | 68 ± 12 |

**What stays the same**

- Closing the full Round makes about 800 trips fail at both levels, nearly all because they start or end on a closed or isolated road.
- Closing one road at the standard level makes about 46 trips fail and adds 36 m to a trip.
- At "Busy centre", closing one road has no clear effect on the number of trips not completed.

**What has changed**

- **Travel time with the full Round closed at the standard level.** The change was not clear before (+11 ± 21 s) and is clear now (+21 ± 1 s). The size is similar. The three seeds agree more closely, which can be chance with so few repetitions.
- **Delay in the same case.** The small decrease is now clear (−7 ± 1 s instead of −10 ± 19 s).
- **"Busy centre" is less steady.** Without a closure, 242 ± 93 instead of 164 ± 19 trips are not completed, and more vehicles are teleported. Its results are less certain than before.
- **Lanes named "Lane" and Paliyam Road carry less.** With the full Round closed at "Busy centre", Mannath Lane has 783 instead of 1,387 vehicles an hour, Kunnath Mana Lane 1,271 instead of 1,678 and Paliyam Road 764 instead of 1,039 on the segment listed earlier. Ikkanda Varrier Road and Ikkanda Warrier Road carry about as much as before with half the lanes.

### Roads that gain the most traffic

The ten entries with the largest clear increase, with the full Round closed at "Busy centre", in vehicles an hour for both directions together:

| Road, segment length | Class | Vehicles an hour, without → with | Change | Direction | Lanes in the simulation | Width of a lane | Buses and trucks |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Kunnath Mana Lane, 156 m | Tertiary | 365 → 1,271 | +906 ± 47 | Two-way (assumed) | 1 each way (assumed) | 2.75 m | Yes |
| Ikkanda Varrier Road, 70 m | Primary | 605 → 1,387 | +781 ± 86 | One-way (mapped) | 2 (corrected, 4 mapped) | 3.5 m | Yes |
| St. Mary's College Road, 78 m | Tertiary | 314 → 1,023 | +709 ± 47 | Two-way (assumed) | 1 each way (assumed) | 3.5 m | Yes |
| Thekkemadam Road, 55 m | Residential | 153 → 784 | +631 ± 29 | Two-way (assumed) | 1 each way (assumed) | 1.75 m | No |
| Mannath Lane, 60 m | Tertiary | 167 → 783 | +616 ± 6 | Two-way (assumed) | 1 each way (assumed) | 2.75 m | Yes |
| Unnamed roundabout, 9 m | Primary | 529 → 1,127 | +598 ± 53 | One-way (mapped) | 2 (assumed) | 3.5 m | Yes |
| Unnamed roundabout, 2 m | Primary | 539 → 1,117 | +578 ± 58 | One-way (mapped) | 2 (assumed) | 3.5 m | Yes |
| Ikkanda Warrier Road, 117 m | Primary | 511 → 1,087 | +576 ± 69 | One-way (mapped) | 2 (corrected, 4 mapped) | 3.5 m | Yes |
| Unnamed roundabout, 4 m | Primary | 538 → 1,111 | +573 ± 14 | One-way (mapped) | 2 (assumed) | 3.5 m | Yes |
| Paliyam Road, 112 m | Unclassified | 239 → 771 | +531 ± 62 | Two-way (assumed) | 1 each way (assumed) | 2.75 m | Yes |

Direction and vehicles are the same in the stored road network and in the simulation. So are the lanes, except on Ikkanda Varrier Road and Ikkanda Warrier Road, where two of the four mapped lanes belong to the opposite direction. What is mapped and what is assumed:

- **Width.** None of these roads has a width in OpenStreetMap, nor has any other road of the study area. The simulation uses 3.5 m for each lane, from a survey of two main roads in 2004, and 2.75 m on [minor roads](simulation.md#minor-roads), which is an assumption. A two-way road with one lane in total has 1.75 m for each direction.
- **Lanes.** Mapped only on Ikkanda Varrier Road and Ikkanda Warrier Road. All others follow the [assumptions by road class](road-network.md), as do 83% of the road length of the study area.
- **Direction.** One-way traffic is mapped on Ikkanda Varrier Road, Ikkanda Warrier Road and the roundabout. The other roads have no direction in the source and count as two-way.
- **Vehicles.** No limits for vehicle types are mapped. Buses and trucks are allowed on all roads except residential ones, which is an assumption. That includes Kunnath Mana Lane, Mannath Lane and Paliyam Road.
- **Speed.** Assumed by road class on all of them.

These roads may therefore carry more traffic in the simulation than in reality:

- Kunnath Mana Lane, Mannath Lane and Paliyam Road are simulated with 5.5 m in total and St. Mary's College Road with 7 m. If they are narrower, vehicles that meet would have to slow down or wait.
- On Thekkemadam Road and Mahakavi Vyloppilli Sreedhara Menon Road, both directions share 3.5 m, but vehicles that meet do not hinder each other in the simulation.
- Side streets have no parked vehicles, people crossing or stops at the kerb.

**Computing time** on a laptop with 8 cores (AMD Ryzen 7 7840U), for a window of one hour with three seeds:

| | Standard | Busy centre |
| --- | --- | --- |
| With new runs without the closure | 5.0 minutes | 10.8 minutes |
| With stored runs without the closure | 3.4 minutes | 6.8 minutes |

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

- **Replaced roads.** After the roads or settings change, earlier scenarios are marked as outdated and are not opened by default. A new result removes the outdated one of the same scenario. A running worker has to be started again: it refuses scenarios of other roads, and the worker and `simulation examples` stop if the stored weekday belongs to other roads.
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
- There are no signs, diversions, traffic police or changed signals (the separate [signal comparison](signals.md) does not include closures), and drivers do not adapt over several days.
- During a festival, fewer or other trips would be made. The example keeps the usual demand of a weekday.
- Narrow roads may carry more traffic than in reality. Widths and most numbers of lanes are assumed, vehicles that meet do not slow each other down, and side streets have no roadside activity. Detours through them may therefore look easier than they would be.
- Three seeds show large and steady effects only.
