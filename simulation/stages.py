"""The steps of a simulation, from the road network to the summary."""

import hashlib
import logging
from dataclasses import asdict, dataclass
from functools import cached_property, partial

import numpy as np
import pandas as pd

from data_pipeline.config import NetworkPaths, NetworkSettings
from data_pipeline.errors import PipelineError
from simulation.aggregation import (
    calculate_free_flow,
    calculate_seed,
    combine_edges,
    summarise_network,
    summarise_segments,
)
from simulation.assumptions import (
    END_HOUR,
    INTERVAL_MINUTES,
    START_HOUR,
    Assumptions,
    read_assumptions,
)
from simulation.config import SimulationPaths
from simulation.demand import (
    Terminals,
    build_terminals,
    find_usable_edges,
    generate_reference_trips,
    generate_trips,
    list_test_cars,
)
from simulation.errors import SimulationError
from simulation.matching import (
    Matcher,
    check_driving_side,
    check_ring,
    check_turns,
    list_guessed_junctions,
    list_ring,
    read_network,
)
from simulation.network import (
    NETCONVERT_OPTIONS,
    OsmWriter,
    RoadPoint,
    StudyArea,
    StudySegment,
    convert,
    count_links,
    read_study_area,
    write_types,
)
from simulation.outputs import (
    find_longest_gridlock,
    read_edges,
    read_steps,
    read_stops,
    read_test_cars,
    read_warnings,
    subtract_stops,
)
from simulation.roadside import (
    Crossing,
    Place,
    add_stops,
    download_places,
    find_bus_stops,
    find_crossings,
    get_places_paths,
    measure_crossing,
    read_places,
)
from simulation.roads import (
    LaneCorrection,
    UnclearLanes,
    correct_lanes,
    narrow_roads,
    read_corrections,
)
from simulation.runner import (
    RunFolder,
    estimate_minutes,
    run_parallel,
    simulate,
    simulate_day,
)
from simulation.state import read_json, write_json
from simulation.sumo import get_version

logger = logging.getLogger(__name__)

RING_NAME = "Swaraj Round"
SMALLEST_MATCHED_SHARE = 0.95
MOST_MINUTES = 60
# The short test covers the busiest time, which is the slowest to simulate.
TEST_START, TEST_END = 9 * 3600, 9 * 3600 + 40 * 60
TEST_RUNS = 6
REFERENCE_SEED = 100
# Junctions listed for each kind of warning. warnings.csv holds all.
MOST_LISTED = 10


@dataclass
class Workflow:
    paths: SimulationPaths
    network_paths: NetworkPaths
    assumptions: Assumptions

    @classmethod
    def create(cls) -> "Workflow":
        return cls(SimulationPaths(), NetworkPaths(), read_assumptions())

    @cached_property
    def stored_study(self) -> StudyArea:
        """The roads as they are stored."""
        try:
            return read_study_area(self.network_paths, self.assumptions)
        except PipelineError as exc:
            raise SimulationError(str(exc)) from exc

    @cached_property
    def corrections(self) -> tuple[list[LaneCorrection], list[UnclearLanes]]:
        corrections, unclear = read_corrections()
        return (corrections if self.assumptions["network.lane_corrections"] else []), unclear

    @cached_property
    def study(self) -> StudyArea:
        """The roads with corrected lanes and the assumptions for minor roads."""
        study = correct_lanes(self.stored_study, self.corrections[0])
        return narrow_roads(study, self.assumptions)

    @cached_property
    def matcher(self) -> Matcher:
        if not self.paths.net.exists():
            raise SimulationError("There is no SUMO network. Run the network stage first")
        return Matcher(self.study, read_network(self.paths.net))

    @cached_property
    def terminals(self) -> dict[str, Terminals]:
        return {
            "light": build_terminals(self.matcher, self.assumptions, "passenger"),
            "heavy": build_terminals(self.matcher, self.assumptions, "bus"),
        }

    @cached_property
    def places(self) -> list[Place]:
        """Mapped bus stops and crossings. They are requested once and then kept."""
        path, details = get_places_paths(self.network_paths)
        download_places(NetworkSettings(), path, details, self.assumptions.study_area)
        return read_places(path)

    @cached_property
    def roadside(self) -> dict:
        return read_json(self.paths.roadside)

    @cached_property
    def signals(self) -> dict[str, tuple[int, float, bool]]:
        """Lanes, seconds and importance of each crossing, by its number in SUMO."""
        return {
            row["signal"]: (row["links"], row["seconds"], row["central"])
            for row in self.roadside["crossings"]
        }

    @cached_property
    def ring(self) -> list[str]:
        """The edges of the ring for a lap, which starts on the longest one."""
        edges = list_ring(self.matcher.network, self.matcher, RING_NAME)
        lengths = [self.matcher.network.edges[edge].length_m for edge in edges]
        start = int(np.argmax(lengths)) if edges else 0
        return edges[start:] + edges[:start]

    def make_trips(self, seed: int) -> pd.DataFrame:
        trips = generate_trips(self.terminals, self.assumptions, seed)
        stops = self.roadside["bus_stops"]
        return add_stops(trips, self.matcher, stops, self.assumptions, seed)

    @cached_property
    def version(self) -> str:
        """Identifies the roads, the assumptions and the program behind a result."""
        return self.read_version()

    def read_version(self) -> str:
        """Reads the files again, which another process may have replaced."""
        parts = [
            self.paths.osm.read_bytes(),
            self.paths.types.read_bytes(),
            self.paths.roadside.read_bytes(),
            " ".join(NETCONVERT_OPTIONS).encode(),
            self.assumptions.version.encode(),
            get_version().encode(),
        ]
        return hashlib.sha256(b"\0".join(parts)).hexdigest()[:12]

    def get_folder(self, name: str) -> RunFolder:
        return RunFolder(self.paths.runs / self.version / name)

    def get_matches(self) -> pd.DataFrame:
        return pd.DataFrame(
            [
                (match.edge, match.segment, match.backward)
                for match in self.matcher.matches.values()
                if match.segment is not None and self.matcher.is_complete(match.segment)
            ],
            columns=["edge", "segment_id", "backward"],
        )

    def network(self) -> None:
        """Convert the roads, match the edges and check the result."""
        crossings, found = find_crossings(self.study, self.places, self.assumptions)
        by_segment: dict[int, list[float]] = {}
        for crossing in crossings:
            by_segment.setdefault(crossing.segment, []).append(crossing.position_m)
        parking = self.assumptions["roadside.parking_lane_streets"]
        writer = OsmWriter(self.study, by_segment, parking, self.assumptions.speed_factors)
        writer.write(self.paths.osm)
        width = self.assumptions["network.lane_width_m"]
        narrow = self.assumptions["network.narrow_roads"]["lane_width_m"]
        heavy = self.assumptions["demand.heavy_vehicle_classes"]
        write_types(self.paths.types, heavy, width, narrow)
        seconds = convert(
            self.paths.osm,
            self.paths.types,
            self.paths.net,
            writer.gate_ends,
            writer.crossing_nodes.values(),
            self.assumptions["network.open_lanes_below_m"],
        )
        for name in ("matcher", "terminals", "roadside", "signals", "ring", "version"):
            self.__dict__.pop(name, None)
        matcher, network = self.matcher, self.matcher.network
        roadside = self.describe_roadside(crossings, writer, found)
        guessed = list_guessed_junctions(network, matcher)
        pd.DataFrame(guessed).to_csv(self.paths.guessed_junctions, index=False)
        towards, onwards = find_usable_edges(network, "passenger")
        extract = read_json(self.network_paths.results)["extract"]
        gates = [p for p in self.study.points if p.kind == "gate" and self.is_inside(p)]
        results = {
            "study_area": self.assumptions.study_area,
            "extract": {"data_date": extract["data_date"], "sha256": extract["sha256"]},
            "converter_seconds": round(seconds, 1),
            "left_out": self.study.left_out,
            "gateways": len(self.study.gateways),
            "junctions": len(network.junctions),
            "matching": matcher.summarise(),
            "lefthand": network.lefthand,
            "driving_side": check_driving_side(network),
            "ring": check_ring(network, matcher, RING_NAME),
            "turns": check_turns(network, matcher),
            "gates": {
                access: sum(gate.access == access for gate in gates)
                for access in ("open", "closed", "unclear")
            },
            "roadside": roadside,
            "adjusted": self.describe_adjusted_roads(),
            "unusable_edges": len(network.edges) - len(towards & onwards),
            "guessed": {
                "junctions": len(guessed),
                "main_road_junctions": sum(row["main_road"] for row in guessed),
                "with_assumed_lanes": sum(row["roads_with_assumed_lanes"] > 0 for row in guessed),
                "turn_lanes": sum(row["turn_lanes_guessed"] for row in guessed),
                "signals": [row for row in guessed if row["signals"]],
            },
        }
        write_json(self.paths.network_results, results)
        check_network(results)
        matching = results["matching"]
        logger.info(
            "%d segments with %.1f km, %.1f%% of the length matched",
            matching["segments"],
            matching["length_km"],
            100 * matching["matched_length_share"],
        )

    def describe_adjusted_roads(self) -> dict:
        """Roads that differ from the stored ones. The road network page shows the lanes."""
        before = {segment.id: segment for segment in self.stored_study.segments}
        changed = [(before[segment.id], segment) for segment in self.study.segments]
        lengths = {
            row.osm_way_id: sum(
                new.length_m for _, new in changed if new.osm_way_id == row.osm_way_id
            )
            for row in (*self.corrections[0], *self.corrections[1])
        }

        def describe(rows: list) -> list[dict]:
            return [
                asdict(row) | {"length_m": round(lengths[row.osm_way_id], 1)}
                for row in rows
                if lengths[row.osm_way_id]
            ]

        def measure(chosen: list[StudySegment]) -> dict:
            km = sum(segment.length_m for segment in chosen) / 1000
            return {"segments": len(chosen), "length_km": round(km, 2)}

        corrections, unclear = self.corrections
        return {
            "lanes": describe(corrections),
            "unclear": describe(unclear),
            "narrow": measure([new for _, new in changed if new.lane_width_m]),
            "slower": measure([new for old, new in changed if new.speed_kmh < old.speed_kmh]),
        }

    def describe_roadside(
        self, crossings: list[Crossing], writer: OsmWriter, found: dict[str, int]
    ) -> dict:
        """Save the crossings and bus stops, and return how many were used."""
        segments = {segment.id: segment for segment in self.study.segments}
        width = self.assumptions["network.lane_width_m"]
        links = count_links(self.paths.net)
        rows, lost = [], 0
        for crossing in crossings:
            node = writer.crossing_nodes.get((crossing.segment, crossing.position_m))
            signal = str(node)
            if signal not in links:
                lost += 1
                continue
            rows.append(
                {
                    "signal": signal,
                    "links": links[signal],
                    "seconds": round(measure_crossing(segments[crossing.segment], width), 1),
                    "central": crossing.central,
                    "mapped": crossing.mapped,
                    "segment": crossing.segment,
                    "position_m": round(crossing.position_m, 1),
                }
            )
        stops, stop_counts = find_bus_stops(self.matcher, self.places, self.assumptions)
        if not self.assumptions["roadside.bus_dwell_seconds"]:
            stops = {}
        write_json(self.paths.roadside, {"crossings": rows, "bus_stops": stops})
        details = get_places_paths(self.network_paths)[1]
        return {
            "crossings": found | {"used": len(rows), "lost": lost},
            "bus_stops": stop_counts,
            "data_date": read_json(details)["data_date"] if details.exists() else None,
        }

    def is_inside(self, point: RoadPoint) -> bool:
        return any(
            point.segment_id == segment.id or point.junction_id in (segment.start, segment.end)
            for segment in self.study.segments
        )

    def test(self) -> dict:
        """Measure the speed on a short peak and estimate the time of all runs."""
        jobs = []
        for number in range(TEST_RUNS):
            seed = 900 + number
            trips = self.make_trips(seed)
            chosen = trips[trips["depart"].between(TEST_START, TEST_END)]
            jobs.append(
                partial(
                    simulate,
                    self.paths.net,
                    self.get_folder(f"test-{seed}"),
                    chosen,
                    self.assumptions,
                    seed,
                    TEST_START,
                    TEST_END,
                    TEST_START,
                    signals=self.signals,
                )
            )
        tests = run_parallel(jobs)
        reference = self.get_reference_trips()
        typical = sum(t["statistics"]["vehicle_seconds"] for t in tests) / sum(
            t["statistics"]["inserted"] for t in tests
        )
        estimate = estimate_minutes(
            tests,
            len(self.assumptions.seeds),
            # Each vehicle first drives to a road and then to an exit.
            2 * typical * len(reference),
            len(generate_trips(self.terminals, self.assumptions, self.assumptions.seeds[0])),
        )
        write_json(self.paths.runs / self.version / "estimate.json", estimate)
        logger.info(
            "%(vehicle_seconds_per_second)s vehicle seconds per second, about "
            "%(total_minutes)s minutes for all runs",
            estimate,
        )
        return estimate

    def get_reference_trips(self) -> pd.DataFrame:
        return generate_reference_trips(
            self.terminals,
            self.matcher.network,
            self.assumptions,
            REFERENCE_SEED,
            self.assumptions["results.reference_spacing_s"],
        )

    def simulate(self) -> None:
        """Run the reference and one day for each seed."""
        estimate = self.test()
        if estimate["total_minutes"] > MOST_MINUTES:
            raise SimulationError(
                f"All runs would take about {estimate['total_minutes']:.0f} minutes. Reduce the "
                "study area, the trips or the seeds in assumptions.toml"
            )
        net = self.paths.net
        jobs = [
            partial(
                simulate,
                net,
                self.get_folder("reference"),
                self.get_reference_trips(),
                self.assumptions,
                REFERENCE_SEED,
                0,
                None,
                0,
                None,
                # Free flow means a road without people, stops or other traffic.
                signals=self.signals,
                people=False,
            )
        ]
        for seed in self.assumptions.seeds:
            trips = self.make_trips(seed)
            jobs.append(
                partial(
                    simulate_day,
                    net,
                    self.get_folder(f"seed-{seed}"),
                    trips,
                    self.assumptions,
                    seed,
                    self.signals,
                    list_test_cars(self.ring, self.assumptions),
                )
            )
        run_parallel(jobs)

    def summarise(self) -> None:
        """Combine the runs and check them for problems."""
        matches = self.get_matches()
        reference = self.get_folder("reference")
        free_flow = calculate_free_flow(read_edges(reference.edges), matches)
        segments = {s.id: s for s in self.study.segments}
        lengths = pd.Series({number: s.length_m for number, s in segments.items()})
        seeds, runs, laps, warnings = [], [], [], []
        for seed in self.assumptions.seeds:
            folder = self.get_folder(f"seed-{seed}")
            result = read_json(folder.result)
            stops = read_stops(folder.stops, INTERVAL_MINUTES)
            edges = subtract_stops(read_edges(folder.edges), stops)
            seeds.append(calculate_seed(combine_edges(edges, matches), free_flow))
            laps.append(read_test_cars(folder.test_cars))
            vehicles = generate_trips(self.terminals, self.assumptions, seed)["vehicle"]
            warnings.append(read_warnings(folder.log, vehicles))
            runs.append(self.describe_seed(result, read_steps(folder.steps)))
        few = self.assumptions["results.few_vehicles"]
        table = summarise_segments(seeds)
        table["enough_vehicles"] = (table["vehicles"] >= few) & table["speed_kmh"].notna()
        area = summarise_network(
            seeds, lengths, few, self.assumptions["results.congestion_ratio"]
        )
        traffic = table.groupby("segment_id")["vehicles"].sum()
        used = {m.edge for m in self.matcher.matches.values() if m.segment in set(traffic.index)}
        empty = traffic[traffic == 0].index
        matched = {s.id for s in self.study.segments if self.matcher.is_complete(s.id)}
        unreached = sorted(matched - set(free_flow.index))

        self.paths.results.mkdir(parents=True, exist_ok=True)
        table.to_parquet(self.paths.intervals, index=False)
        area.to_parquet(self.paths.network_intervals, index=False)
        pd.concat(seeds, keys=self.assumptions.seeds, names=["seed"]).reset_index().to_parquet(
            self.paths.seed_intervals, index=False
        )
        self.write_segments(matched, free_flow)
        network = read_json(self.paths.network_results)
        summary = {
            "version": self.version,
            "sumo_version": get_version(),
            "network": network,
            "seeds": runs,
            "reference": read_json(reference.result),
            "estimate": read_json(self.paths.runs / self.version / "estimate.json"),
            "few_vehicles": few,
            "congestion_ratio": self.assumptions["results.congestion_ratio"],
            "start_minute": START_HOUR * 60,
            "end_minute": END_HOUR * 60,
            "roads": {
                "with_results": len(free_flow),
                "edges_with_results": len(used),
                "without_traffic": len(empty),
                "without_traffic_km": float(lengths.reindex(empty).sum()) / 1000,
                "never_reached": len(unreached),
                "never_reached_km": float(lengths.reindex(unreached).sum()) / 1000,
                "always_few_vehicles": int(
                    (~table.groupby("segment_id")["enough_vehicles"].any()).sum()
                ),
            },
            "peaks": describe_peaks(area),
            "ring": self.describe_ring(seeds, laps),
            "warnings": self.describe_warnings(warnings),
            "assumptions": self.assumptions.to_list(),
        }
        write_json(self.paths.summary, summary)
        for run in runs:
            logger.info("%s", {k: v for k, v in run.items() if k != "demand"})

    def describe_seed(self, result: dict, steps: pd.DataFrame) -> dict:
        statistics = result["statistics"]
        # The warm-up is simulated but not part of the results.
        steps = steps[steps["minute"] >= START_HOUR * 60]
        return {
            "seed": result["seed"],
            "wall_seconds": result["wall_seconds"],
            "requested": result["requested"],
            "test_cars": result["test_cars"],
            "crossing_groups": result["crossing_groups"],
            "inserted": statistics["inserted"],
            "never_entered": result["requested"] - statistics["inserted"],
            "unfinished": statistics["running"],
            "teleported": statistics["teleports"]["total"],
            "teleported_jam": statistics["teleports"]["jam"],
            "teleported_yield": statistics["teleports"]["yield"],
            "teleported_wrong_lane": statistics["teleports"]["wrongLane"],
            "collisions": statistics["collisions"],
            "emergency_stops": statistics["emergency_stops"],
            "gridlock_minutes": find_longest_gridlock(steps),
            "most_vehicles": int(steps["running"].max()),
            "average_trip_m": statistics["average_trip_m"],
            "average_trip_s": statistics["average_trip_s"],
            "average_loss_s": statistics["average_loss_s"],
            "demand": result["demand"],
        }

    def write_segments(self, matched: set[int], free_flow: pd.Series) -> None:
        rows = []
        for segment in self.study.segments:
            reason = None if segment.id in matched else self.matcher.explain(segment.id)
            if reason is None and segment.id not in free_flow.index:
                reason = "no vehicle can reach it"
            rows.append((segment.id, free_flow.get(segment.id), reason))
        pd.DataFrame(rows, columns=["segment_id", "free_flow_kmh", "problem"]).to_parquet(
            self.paths.segments, index=False
        )

    def describe_ring(self, seeds: list[pd.DataFrame], laps: list[pd.DataFrame]) -> list[dict]:
        """Speeds on the ring, for comparison with published values.

        The journey speed of the test cars is measured like in a speed and delay survey: the
        length of the ring divided by the time for a lap, with every stop on the way. The
        speed of all traffic is the distance driven by all vehicles divided by their time.
        """
        ring = [s.id for s in self.study.segments if s.name == RING_NAME]
        result = []
        for name, (first, last) in PEAKS.items():
            cars, traffic, busiest = [], [], []
            for seed, lap in zip(seeds, laps, strict=True):
                part = lap[lap["minute"].between(first, last - 1)]
                if len(part):
                    # Laps have the same length, so times are averaged and not speeds.
                    cars.append(len(part) / (1 / part["journey_kmh"]).sum())
                rows = seed.reset_index()
                rows = rows[rows["segment_id"].isin(ring) & rows["minute"].between(first, last - 1)]
                if rows["seconds"].sum():
                    traffic.append(3.6 * rows["metres"].sum() / rows["seconds"].sum())
                busiest.append(4 * rows.groupby("segment_id")["vehicles"].mean().max())
            result.append(
                {
                    "peak": name,
                    "laps": int(sum(lap["minute"].between(first, last - 1).sum() for lap in laps)),
                    **describe_spread("journey_kmh", cars),
                    **describe_spread("speed_kmh", traffic),
                    "busiest_vehicles_per_hour": float(np.mean(busiest)),
                }
            )
        return result

    def describe_warnings(self, warnings: list[pd.DataFrame]) -> list[dict]:
        """Average number per seed by junction, reason and vehicle type, most frequent first."""
        rows = pd.concat(warnings, ignore_index=True)
        rows["junction"] = rows["lane"].map(self.matcher.network.find_junction)
        keys = ["kind", "reason", "junction", "vehicles"]
        counts = rows.groupby(keys).size().div(len(warnings)).rename("per_seed").reset_index()
        places = {name: self.locate(name) for name in counts["junction"].unique()}
        for column in ("roads", "latitude", "longitude"):
            counts[column] = [places[name][column] for name in counts["junction"]]
        counts = counts.sort_values(["kind", "per_seed", *keys[1:]], ascending=False)
        counts.to_csv(self.paths.warnings, index=False)
        by_junction = counts.groupby(["kind", "junction"])["per_seed"].sum()
        result = []
        for kind, group in by_junction.groupby(level="kind"):
            for (_, name), number in group.nlargest(MOST_LISTED).items():
                part = counts[(counts["kind"] == kind) & (counts["junction"] == name)]
                result.append(
                    {
                        "kind": kind,
                        "junction": name,
                        **places[name],
                        "per_seed": float(number),
                        "reasons": sum_up(part, "reason"),
                        "vehicles": sum_up(part, "vehicles"),
                    }
                )
        return result

    def locate(self, junction: str) -> dict:
        network, matcher = self.matcher.network, self.matcher
        place = network.junctions[junction]
        longitude, latitude = matcher.projection.to_degrees(place.x, place.y)
        numbers = {
            matcher.matches[edge.id].segment
            for edge in network.edges.values()
            if junction in (edge.start, edge.end)
        }
        names = {matcher.segments[n].name for n in numbers if n is not None} - {None}
        return {
            "roads": ", ".join(sorted(names)) or "unnamed roads",
            "latitude": round(latitude, 5),
            "longitude": round(longitude, 5),
        }


def describe_spread(name: str, values: list[float]) -> dict[str, float | None]:
    """Average over the seeds and the standard deviation between them."""
    if not values:
        return {name: None, f"{name}_sd": None}
    spread = float(np.std(values, ddof=1)) if len(values) > 1 else None
    return {name: float(np.mean(values)), f"{name}_sd": spread}


def sum_up(rows: pd.DataFrame, column: str) -> dict[str, float]:
    totals = rows.groupby(column)["per_seed"].sum().sort_values(ascending=False)
    return {str(name): round(float(value), 1) for name, value in totals.items()}


PEAKS = {
    "morning": (9 * 60, 11 * 60),
    "midday": (13 * 60, 15 * 60),
    "evening": (17 * 60, 19 * 60),
}


def describe_peaks(area: pd.DataFrame) -> list[dict]:
    """The slowest 15 minutes of the morning, midday and evening."""
    rows = []
    for name, (first, last) in PEAKS.items():
        part = area[area["minute"].between(first, last - 1)]
        slowest = part.loc[part["speed_kmh"].idxmin()]
        rows.append({"peak": name, **{key: float(value) for key, value in slowest.items()}})
    return rows


def check_network(results: dict) -> None:
    """Stop if the converted network contradicts the rules of the road."""
    problems = []
    if not results["lefthand"] or results["driving_side"]["right"]:
        problems.append("traffic does not drive on the left")
    if not results["ring"]["clockwise"]:
        problems.append(f"{RING_NAME} is not a clockwise ring")
    if results["turns"]["restrictions_broken"]:
        problems.append("a turn restriction is not respected")
    if results["matching"]["matched_length_share"] < SMALLEST_MATCHED_SHARE:
        problems.append("too few roads were matched")
    if problems:
        raise SimulationError(f"The network cannot be used: {', '.join(problems)}")
