# Routing

CityFlow plans routes by car on the [road network](road-network.md) of the configured city. The Route Planner at `/routes` compares up to three routes by time, distance and estimated CO₂ and shows what a road closure changes.

**Times are estimates without live traffic.** They rest on mapped and assumed speeds and on general allowances for junctions, not on measurements in the city.

The figures on this page describe Thrissur with a radius of 8 km and OpenStreetMap data from 31 December 2026. Response times were measured on a development computer.

## Graph in memory

The API reads the network from PostgreSQL when the first route is requested and keeps it in memory. This takes about 2.5 seconds. Once a minute it checks whether a newer network has been loaded, and replaces the old one if so. If PostgreSQL becomes unavailable later, routing continues with the network in memory.

| | |
| --- | --- |
| Points | 24,726 |
| Arcs, which are roads by direction of travel | 56,588 |
| Permitted turns between arcs | 104,499 |
| Memory of the graph | About 44 MB |
| Memory with the weights of the three objectives | About 58 MB |

`GET /api/v1/routes/info` returns the current numbers. Each process of the API holds its own copy.

## Driving rules

`data_pipeline network` reads gates, traffic signals and turn restrictions from the saved extract and stores them next to the roads, which stay unchanged.

**Gates.** The most specific access tag decides, in the order `motorcar`, `motor_vehicle`, `vehicle`, `access`:

| Access | Rule | Handling | On stored roads |
| --- | --- | --- | --- |
| Closed | `private`, `no` or a similar value, or `locked=yes` without an access tag | Nobody can pass. Both sides of the road stay reachable | 6 |
| Open | `yes`, `permissive`, `destination` or a similar value | Passed without delay | 5 |
| Unclear | No access tag for vehicles | Passed with a delay of 60 seconds. The route names the gate as possibly closed | 19 |

Another 94 gates are on roads that are not stored, mostly private driveways. Unclear gates are not blocked because some of them are on through roads. Two are at a railway crossing on Choorakkattukara Road, and blocking them would cut the road. `/routes/info` lists the position of every unclear gate. Opening hours of gates are not considered.

**Turn restrictions.** Restrictions that forbid a turn (`no_`) or permit only one (`only_`) are applied. All three in the area are used:

| Restriction | From | To |
| --- | --- | --- |
| No right turn | Sankara Iyer Road | Mahatma Gandhi Road |
| No right turn | Westfort Road | Sankara Iyer Road |
| No U-turn | State Highway 69 | Sitaram Mill Road |

The pipeline reports restrictions that it cannot apply: those that span more than one junction, are limited to certain times or vehicles, or name a road that passes through the junction undivided. Only three restrictions are mapped, so many real ones are probably missing.

**Turning round** is possible only at the end of a two-way road, at a closed gate and nowhere else. A route may use such an end to avoid a forbidden turn if every other way takes longer.

**One-way roads without a way on.** Two streets are mapped as one-way and end without a connection:

| Street | OpenStreetMap | Position |
| --- | --- | --- |
| Rose Street | Way 803209274, point 7513313147 | 10.52209° N, 76.24338° E |
| Kunnath Lane | Way 806034381, point 8842134981 | 10.49061° N, 76.21560° E |

A real street cannot trap its traffic, so the direction or a missing connection is probably a mapping error. Which of the two applies could not be confirmed without a visit. The data is left as it is. Routing follows it: a route can end on these streets, but one that starts there fails with a message that says why.

## Search

Both algorithms work on arcs instead of points, because a turn restriction depends on the road a driver comes from.

- **Dijkstra** examines roads in the order of their cost from the start.
- **A\*** adds an estimate of the remaining cost: the straight line to the destination times the lowest cost per metre of any road in the network. For travel time, that is the highest speed. The remaining route cannot be cheaper, so the estimate is admissible and the result is optimal.

The straight line is measured on a plane, which can be slightly longer than the true distance. The estimate is therefore lowered by the largest such deviation of any road, 0.08%.

Both were compared on 800 random pairs of places. The costs were equal for all of them. For 20 pairs, neither found a route.

| Objective | A\* (median) | Dijkstra (median) |
| --- | --- | --- |
| Fastest | 71 to 81 ms | 134 to 149 ms |
| Shortest | 22 to 27 ms | 116 to 131 ms |
| Lowest CO₂ | 26 to 44 ms | 114 to 135 ms |

A\* examines about a third of the arcs. The API uses it by default. `algorithm=dijkstra` selects the other.

**Objectives.** `fastest` minimises the estimated time, `shortest` the distance and `lowest_emissions` the estimated CO₂, both with the time lost at junctions where it matters.

**Live speeds later.** All costs come from `build_weights` in `backend/app/routing/weights.py`, which takes one speed for each arc. Live speeds can replace the stored ones there. The estimate of A\* is derived from the same speeds, so it stays valid when they change.

## Start and destination

A place is moved to the nearest point on a road, also between two junctions. From there a route may leave in both directions, or in one if the road is one-way. If start and destination are on the same one-way road and the destination lies behind the start, the route goes round.

A place farther than `ROUTING_SNAP_LIMIT_M` from a road, 250 m by default, is rejected. So is a place outside the area. The nearest road counts even if it belongs to a part without a connection. The message then says so, and a place nearby has to be chosen.

## Alternatives

After the best route is found, its roads become 40% more expensive and the search runs again, up to eight times. A route is offered only if all of these hold:

- It shares at most 60% of its length with each route already chosen, measured on the shorter of the two.
- It costs at most 1.4 times as much as the best route.
- No part that leaves the best route costs more than 1.8 times the part it replaces.
- It uses no road twice.

If fewer routes meet these limits, fewer are returned. Of 39 random trips within about 5 km of the centre, 27 had three routes, 9 had two and 3 had one.

## Closures

A request can close up to 20 road segments, in both directions. A segment is the part of a road between two junctions. Nothing is stored, and other requests are not affected. The response also contains the best route without the closures, so both can be compared. Start and destination cannot be on a closed segment.

## Travel time

Time is the length divided by the [mapped or assumed speed](road-network.md#mapped-and-assumed-values), plus these allowances:

| Cause | Seconds | Basis |
| --- | --- | --- |
| Turn at a junction | 0 to 7.5, rising with the angle | OSRM |
| Turn across oncoming traffic | Up to 2 more, not at roundabouts | OSRM |
| Turning round | 20 more | OSRM |
| Gate with unclear access | 60 | OSRM |
| Traffic signals | 15, once for neighbouring signals | Assumption |

The values marked OSRM come from the [car profile](https://github.com/Project-OSRM/osrm-backend/blob/master/profiles/car.lua) of the open routing engine OSRM. Its curve for turns is 7.5 / (1 + e^(6.5 − 13 × angle / 180)). A small factor of OSRM that treats left and right turns differently is left out. None of the values was measured in Thrissur. Only 18 signals are mapped in the area.

Every route states `assumed_speed_share`, the part of its length without a mapped speed. The median of the random trips was 57%.

## Emissions

CO₂ is estimated for an **average petrol car in the United Kingdom in 2015**:

> litres per km = 0.45195 / v + 0.09605 − 0.0010941 v + 0.0000072460 v², with v in km/h

One litre stands for 2.229 kg of CO₂ equivalent from the exhaust. Both come from the [TAG Data Book](https://www.gov.uk/government/publications/tag-data-book) v2.04 of the UK Department for Transport, December 2026, tables A 1.3.8 and A 3.3, under the [Open Government Licence v3.0](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/). The curve holds from 10 to 130 km/h. Speeds outside this range use its limits. Time lost at junctions uses the first term, which is fuel per hour, 0.45 litres.

The curve is meant for average speeds of whole trips. Here it is applied to each road. Indian vehicles, fuel, air conditioning, hills and congestion are not reflected. **The values are for comparing routes only** and not for reporting emissions.

## Checked trips

Ten trips were planned with the default settings and compared with the public demonstration server of [OSRM](https://project-osrm.org/), an independent engine that also uses OpenStreetMap data but its own speeds.

| Trip | CityFlow | OSRM | Main roads |
| --- | --- | --- | --- |
| Railway station – north of Swaraj Round | 2.0 km, 3.0 min | 1.9 km, 3.0 min | Kuruppam Road, Swaraj Round |
| Railway station – zoo | 3.9 km, 5.7 min | 3.6 km, 5.3 min | Ikkanda Warrier Road, Museum Road |
| Sakthan bus stand – Viyyur | 5.4 km, 9.4 min | 5.6 km, 8.3 min | Swaraj Round, Shornur road |
| Ayyanthole – Mannuthy | 10.8 km, 14.8 min | 10.7 km, 14.1 min | Westfort Road, Thrissur - Mannuthy Road |
| Ollur – Punkunnam | 8.8 km, 10.8 min | 8.9 km, 11.9 min | High Road, Sankara Iyer Road |
| Olari – zoo | 7.8 km, 10.5 min | 8.6 km, 11.1 min | Kanjani road, Sitaram Mill Road |
| Punkunnam – Kuriachira | 6.1 km, 8.1 min | 6.1 km, 8.0 min | Sankara Iyer Road, High Road |
| Viyyur – Kuttanellur | 10.1 km, 16.9 min | 10.2 km, 13.8 min | Sitaram Mill Road, Mannamangalam Road |
| Swaraj Round, south-east to south-west | 0.5 km, 0.6 min | 0.5 km, 0.7 min | Clockwise, the short way |
| Swaraj Round, south-west to south-east | 1.4 km, 2.0 min | 1.4 km, 2.2 min | Clockwise, the long way |

No route used a road against its direction, and all routes on Swaraj Round ran clockwise. The two Viyyur trips pass a gate with unclear access, which explains one minute of the difference.

**Not confirmed:** real travel times, which will usually be longer in the centre by day. The mapped speed of 50 km/h on Swaraj Round is not realistic in normal traffic. Also not confirmed are current one-way rules, temporary traffic arrangements, the state of the gates and turn bans that are not mapped. The places were chosen by coordinates from general knowledge of the city, not from an address list.

## API

`GET /api/v1/routes`

| Parameter | Values |
| --- | --- |
| `start_latitude`, `start_longitude`, `destination_latitude`, `destination_longitude` | Required, in degrees |
| `objective` | `fastest` (default), `shortest` or `lowest_emissions` |
| `alternatives` | Most routes besides the best one, 0 to 2, by default 2 |
| `closed` | Number of a road segment to close. Can be repeated up to 20 times |
| `algorithm` | `a_star` (default) or `dijkstra` |

Each route has its geometry, distance, time, CO₂, road names, steps, share of assumed speeds, overlap with the first route and gates with unclear access.

| Status | Reason |
| --- | --- |
| 404 | No legal route. The message says whether the start, the destination or a closure is the reason |
| 422 | A parameter is not valid, or a place is outside the area, too far from a road or on a closed road |
| 503 | The network is not loaded or the database is unavailable, or the search exceeded `ROUTING_TIMEOUT_SECONDS`, 5 by default |

At most two routes are planned at the same time, and other requests wait within the same time limit. The median response time for random trips was 0.22 seconds for up to three routes (95% within 0.75 seconds) and 0.04 seconds for one. With four requests at a time the median was 0.68 seconds. Responses are not cached.

## Limitations

- Routes are for cars. Limits on height, weight and width are ignored.
- Real traffic, the time of day, road works and road condition are not known.
- 94% of the road length has an assumed speed.
- Steps use the names in OpenStreetMap, which vary in spelling and are missing for most small roads. Exits of a roundabout count only roads that can be entered.
- Places outside the area cannot be chosen, and routes never leave it, even if that were faster.
