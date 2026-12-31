# Road network

CityFlow holds the drivable roads of the configured city as a directed graph of junctions and road segments. The network is the base for [routing](routing.md) and [simulation](simulation.md). It contains no routes, traffic volumes or measured speeds.

The figures on this page describe Thrissur with a radius of 8 km and OpenStreetMap data from 31 December 2026.

## Source and licence

| | |
| --- | --- |
| Source | [OpenStreetMap](https://www.openstreetmap.org/copyright), requested through the [Overpass API](https://wiki.openstreetmap.org/wiki/Overpass_API) |
| Licence | [Open Database Licence (ODbL) 1.0](https://opendatacommons.org/licenses/odbl/1-0/) |
| Attribution | © OpenStreetMap contributors |
| Data date | 2026-12-31 04:50:52 UTC |
| SHA-256 of the extract | `0cdde12774f132d3fb1a79d3fb4190f034432944a367785e7e7a38d2a82eb367` |

The attribution must stay visible wherever the network or results derived from it are shown. The Road Network page shows it on the map and at its foot, and the API returns it with the summary.

The stored graph is a database derived from OpenStreetMap. Anyone who distributes it, or makes it available to the public in a changed form, has to offer it under the ODbL as well. This is a summary and not legal advice.

## Commands

Commands are for PowerShell and start from the project root. They use the virtual environment of the [data pipeline](data-pipeline.md#commands), and PostgreSQL must be running.

```powershell
.\.venv-pipeline\Scripts\python.exe -m data_pipeline network
```

This performs all steps in about one minute. It is independent of `data_pipeline run`. Each step can also be run alone, for example `data_pipeline network load`:

| Step | Result |
| --- | --- |
| `download` | `roads.json` and `extract.json` in `data/raw/openstreetmap/` |
| `build` | `junctions.parquet`, `segments.parquet`, `road-points.parquet`, `turn-restrictions.parquet` and `results.json` in `data/processed/road-network/` |
| `load` | Tables in the `network` schema of PostgreSQL, after applying the Alembic migrations |
| `report` | `network-report.md` in `data/processed/road-network/` |

Everything below `data/` is ignored by Git.

### Download

Overpass is a shared public service. One request fetches all roads, and the answer is saved with its date, query and checksum. Later runs use the saved extract and make no request. A new request is made only if the city, the radius, the extract or its checksum changes, or with `--refresh`:

```powershell
.\.venv-pipeline\Scripts\python.exe -m data_pipeline network --refresh
```

The request names the application but no contact details. A failure is repeated at most twice, after 15 and 30 seconds or after the time the server asks for, up to two minutes. A failed request leaves the previous extract in place. The web application and the API never contact Overpass.

### Settings

| Variable | Default | Meaning |
| --- | --- | --- |
| `CITY_NAME`, `CITY_LATITUDE`, `CITY_LONGITUDE` | Thrissur | City and centre of the area |
| `NETWORK_RADIUS_KM` | 8 | Radius in kilometres, from 0.5 to 25 |
| `NETWORK_DRIVE_ON_LEFT` | true | Driving side, used to check the direction of roundabouts and for turns in routing |
| `OVERPASS_URL` | overpass-api.de | Address of the Overpass API |
| `OVERPASS_TIMEOUT_SECONDS` | 120 | Time limit of the request, from 10 to 600 |

## Building the graph

**Roads.** All classes for motor vehicles are used, from `motorway` to `service`, with their link roads. Tracks, footpaths and roads under construction are not requested. Roads closed to the public, car park aisles, private entrances and roads mapped as areas are left out and counted. The most specific access tag decides, so `motor_vehicle=yes` outweighs `access=private`.

**Junctions.** A road is cut wherever another road shares one of its points. Each point has one of four kinds:

| Kind | Meaning | Count |
| --- | --- | --- |
| `junction` | At least three segment ends meet | 14,881 |
| `dead_end` | One segment ends | 7,733 |
| `connector` | Two segments meet, for example where the speed limit or name changes | 1,904 |
| `boundary` | Beyond the radius, where the network is cut off | 180 |

**Levels.** Roads that cross without a shared point are not joined. If roads share a point at different levels (`layer`, `bridge` or `tunnel`), they are joined only if one of them ends there, as at the end of a bridge. If all of them pass through, each level gets a point of its own.

**Direction.** Segments of one-way roads run from start to end in the direction of traffic, also where the road is drawn the other way (`oneway=-1`). Roundabouts and motorways are one-way by the definition of their tags. Two-way roads are stored once and can be used in both directions.

**Edge.** Every segment with a part inside the radius is kept whole.

**Length.** Lengths follow the shape of the road on the WGS 84 ellipsoid. A load is rejected if the total differs from that of PostGIS by more than 0.01%.

**Routing network.** The largest strongly connected part is marked as routable. From every point in it, every other point can be reached. Other roads stay in the database with `routable = false`.

**Driving rules.** Gates, traffic signals and turn restrictions are stored next to the graph and do not change it. A gate is open, closed or unclear according to its access tags. [Routing](routing.md#driving-rules) applies these rules.

## Mapped and assumed values

Every direction, lane count, speed and bridge is stored with a mark that says whether it comes from OpenStreetMap or is an assumption. Missing names stay empty. Values that cannot be true, such as more than 8 lanes or a speed outside 5 to 130 km/h, count as missing.

| Value | Mapped share of the length | Otherwise |
| --- | --- | --- |
| Name | 19.4% | No name |
| Direction | 9.3% | Two-way |
| Lanes | 7.0% | See below |
| Speed limit | 6.0% | By road class |
| Bridge | 0.3% | Not a bridge |

Mappers rarely record the usual case, so a low share for direction and bridge does not mean that these values are often wrong.

**Assumed speeds** are estimates of the speed without traffic. **They are not legal speed limits** and must not be shown as such. They were chosen by judgement from the function of each class and are not measured:

| Class | km/h | Reason |
| --- | --- | --- |
| `motorway` | 100 | Separate carriageways without crossings |
| `trunk` | 80 | National highways, partly with crossings |
| `primary` | 50 | Main roads through built-up areas |
| `secondary`, `tertiary` | 40 | Narrower roads with frequent side roads |
| `unclassified` | 30 | Minor connecting roads, often one shared lane |
| `residential`, `road` | 25 | Access roads and roads of unknown class |
| `living_street`, `service` | 15 | Shared with people on foot, or yards |
| `motorway_link` | 50 | Curved ramps |
| `trunk_link` | 40 | Curved ramps |
| Other link roads | 30 | Short turns at junctions |

**Assumed lanes** count both directions together. One-way motorways, trunk and primary roads have 2 lanes and other one-way roads 1. Two-way residential roads, living streets, service roads, roads of unknown class and link roads have 1, all others 2.

**Corrected lanes.** Eleven one-way carriageways in the centre of Thrissur have four mapped lanes that count both directions of the road. The stored network keeps the mapped number. The [simulation](simulation.md#corrected-lanes) uses two, and the Road Network page shows two lanes marked as `corrected`, with the mapped number below. The page reads the corrections from the stored simulation, so they appear once it has been loaded. The route planner does not use lanes.

**Free-flow time** is the length divided by the mapped or assumed speed. It leaves out signals, turns and other traffic.

## Checks

`build` stops if a segment has no valid shape, is shorter than the straight line between its ends or refers to an unknown junction, or if less than half of the length is connected. Other findings are reported:

| Check | Result |
| --- | --- |
| Geometry | All 28,721 shapes are valid. 28 segments are shorter than 1 m, the longest has 3.7 km |
| Duplicates | None |
| Roundabouts | 22, all clockwise, as expected where traffic drives on the left |
| One-way ends | One-way roads end without a way on at 2 points inside the area (OpenStreetMap points 7513313147 and 8842134981). See [routing](routing.md#driving-rules) |
| Crossings | 20 at different levels are kept apart. No roads cross at the same level without a junction |
| Tags | 3 roads have a lane count that cannot be true |
| Driving rules | On stored roads, 6 gates are closed, 5 are open and 19 have no clear access. 94 more are on roads that are not stored. All 3 turn restrictions can be applied |

### Known places

These places were compared with their expected names, directions and connections. The comparison used the stored graph, the map and general knowledge of the city, not a visit.

| Place | Confirmed |
| --- | --- |
| Swaraj Round | Closed one-way ring, clockwise |
| Mahatma Gandhi Road | Meets Swaraj Round in the west with one carriageway per direction |
| Kuruppam Road | Meets Swaraj Round in the south-west, two-way |
| Palace Road | Meets Swaraj Round in the east |
| High Road | Enters Swaraj Round in the south-east, one-way |
| Thrissur - Shornur Road | Meets Swaraj Round in the north-west, two-way |
| College Road | Meets Swaraj Round in the south-east, two-way |
| Patturaikal Junction | One-way roundabout on the Shornur road |
| Sankara Iyyer Junction | Joins Mahatma Gandhi Road and Sankara Iyer Road |
| Shakthan Roundabout | Joins Municipal Office Road and TB Road |
| Manorama Roundabout | Joins High Road and Ikkanda Warrier Road |
| Ollur Junction | Joins High Road and Mannuthy-Palakkal Road |
| NH 544 at Mannuthy | One-way carriageways. The flyover is not joined to Mannuthi Bazar Road below |
| Poonkunnam overbridge | Not joined to the road below |

## Results

The network has 28,721 segments with 2,282.5 km. Of these, 89.9 km are one-way and 304 segments are bridges.

| Class | Length (km) | Class | Length (km) |
| --- | --- | --- | --- |
| Trunk | 22.4 | Unclassified | 300.6 |
| Primary | 78.5 | Residential | 1,400.9 |
| Secondary | 121.9 | Living street | 8.2 |
| Tertiary | 147.2 | Service | 199.2 |
| Link roads | 2.8 | Unknown class | 0.7 |

The routing network has 28,549 segments with 2,256.9 km, 98.9% of the length.

| Not part of routing | Number | Length |
| --- | --- | --- |
| Stored, not connected with the main part | 130 segments | 11.7 km |
| Stored, can only be entered or only be left | 42 segments | 14.0 km |
| Not stored, no public access for motor vehicles | 177 roads | 15.0 km |
| Not stored, car park aisles and private entrances | 20 roads | 1.1 km |

Most of the second group are one-way carriageways that the edge of the area cuts off, such as the ends of NH 544 (6.4 km) and the Thrissur-Kuttippuram road (3.7 km).

## Important junctions

Betweenness centrality is the share of fastest routes that pass through a junction. Routes run between all junctions, dead ends and edge points of the routing network, in both directions, at free-flow speed. Each pair of places counts the same. The value is divided by the number of pairs, so 20% means that one in five routes uses the junction.

**This measures the structure of the network and not traffic volume.** It does not know where people live, work or travel.

Neighbouring junctions on one road have almost the same value. The list therefore holds the 20 highest that are at least 500 m apart.

| Rank | Junction | Share of routes |
| --- | --- | --- |
| 1 | Ikkanda Varrier Road, R.S Road, Thrissur - Irinjalakkuda Road, Thrissur - Koorkancherry Road | 20.7% |
| 2 | Thrissur – Kuttippuram Road, 1.7 km north-west of the centre | 19.9% |
| 3 | Patturaikal Junction | 19.7% |
| 4 | Sankara Iyyer Junction | 17.6% |
| 5 | Achutha Menon Road, Sankara Iyer Road, Westfort Road | 15.9% |

## Storage

Migration `0005` creates the schema `network`:

| Table | Content |
| --- | --- |
| `network.networks` | One row per city with centre, radius, source, data date, checksum and results |
| `network.junctions` | Points with kind, number of ends, name, meeting roads and importance |
| `network.segments` | Lines with class, name, direction, lanes, speed, bridge, level and length |

Migration `0006` adds the driving rules:

| Table | Content |
| --- | --- |
| `network.road_points` | Gates with their access and traffic signals, each at a junction or within a segment |
| `network.turn_restrictions` | Forbidden and only permitted turns, with the reason if one cannot be applied |

Shapes use WGS 84 and have spatial indexes. The numbers of junctions and segments follow from those in OpenStreetMap, so they stay the same as long as the roads are not redrawn. A load runs in one transaction: it changes only rows that differ, removes those that are gone, and leaves the previous network in place if it fails. Loading the same files again changes nothing.

## API

See the [architecture](architecture.md#backend) for the behaviour of the endpoints under `/api/v1/network`. Vector tiles are made by PostGIS on request. Below zoom level 12 they leave out local and service roads, which could not be told apart.

## Limitations

- OpenStreetMap is made by volunteers. Roads can be missing, out of date or wrong, and names are spelled in different ways.
- 94% of the length has an assumed speed. Travel times and the importance of junctions depend on these assumptions.
- Junctions are points in the data. A crossing of two dual carriageways has four of them, and a roundabout one for each road that joins it. The count is higher than the number of junctions a driver would name.
- Each carriageway of a dual carriageway counts towards the length.
- The routing network, free-flow times and the importance of junctions do not consider turn restrictions, gates and signals. Only [routing](routing.md) does. Vehicle limits and temporary closures are not stored.
- Routes from and to places outside the area are missing, so junctions near the edge appear less important than they are.
- One-way carriageways that end at the edge are not part of the routing network. A larger radius includes them.
