"""Generates the trips of a day from the assumptions. No count of real traffic is used."""

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

import igraph
import numpy as np
import pandas as pd

from simulation.assumptions import END_HOUR, START_HOUR, VEHICLES, Assumptions
from simulation.errors import SimulationError
from simulation.matching import Matcher, SumoNetwork

# SUMO knows no autorickshaw, so it uses a class that may drive on every road.
VEHICLE_CLASSES = {
    "two_wheeler": "motorcycle",
    "autorickshaw": "taxi",
    "car": "passenger",
    "bus": "bus",
    "truck": "truck",
}
HEAVY = {"bus", "truck"}
DIRECTIONS = ("inbound", "outbound", "internal")
MOST_ATTEMPTS = 200


@dataclass(frozen=True)
class Places:
    """Edges at which trips can start or end, with their weights."""

    edges: np.ndarray
    positions: np.ndarray
    weights: np.ndarray

    def draw(self, rng: np.random.Generator, count: int) -> np.ndarray:
        return rng.choice(len(self.edges), size=count, p=self.weights)


@dataclass(frozen=True)
class Terminals:
    """All places for one group of vehicles."""

    entries: Places
    exits: Places
    origins: Places
    destinations: Places


def find_usable_edges(network: SumoNetwork, vehicle_class: str) -> tuple[set[str], set[str]]:
    """Edges from which the main part can be reached, and edges that it can reach."""
    names = [e.id for e in network.edges.values() if vehicle_class in e.vehicle_classes]
    number = {name: index for index, name in enumerate(names)}
    links = [
        (number[start], number[end])
        for start in names
        for end in network.list_following(start, vehicle_class)
    ]
    graph = igraph.Graph(n=len(names), edges=links, directed=True)
    parts = graph.connected_components(mode="strong")
    if not names or max(parts.sizes()) < 2:
        raise SimulationError(f"The network has no connected roads for {vehicle_class}")
    seed = max(parts, key=len)[0]
    towards = {names[index] for index in graph.subcomponent(seed, mode="in")}
    onwards = {names[index] for index in graph.subcomponent(seed, mode="out")}
    return towards, onwards


def build_terminals(matcher: Matcher, assumptions: Assumptions, vehicle_class: str) -> Terminals:
    network, study = matcher.network, matcher.study
    towards, onwards = find_usable_edges(network, vehicle_class)
    gateway_weights = assumptions["demand.gateway_weights"]
    attraction = assumptions["demand.centre_attraction"]
    area = assumptions.study_area
    centre = matcher.projection.to_metres(np.array([[area["longitude"], area["latitude"]]]))[0]
    rows: dict[str, list[tuple[str, np.ndarray, float]]] = {
        name: [] for name in ("entries", "exits", "origins", "destinations")
    }
    for segment in study.segments:
        base = segment.road_class.removesuffix("_link")
        for match in matcher.by_segment.get(segment.id, []):
            edge = network.edges[match.edge]
            first, last = segment.start, segment.end
            if match.backward:
                first, last = last, first
            middle = edge.shape[len(edge.shape) // 2]
            weight = gateway_weights.get(base, 0.0)
            if first in study.gateways and edge.id in towards and weight:
                rows["entries"].append((edge.id, edge.shape[0], weight))
            if last in study.gateways and edge.id in onwards and weight:
                rows["exits"].append((edge.id, edge.shape[-1], weight))
            near = np.hypot(*(middle - centre)) <= attraction["radius_m"]
            local = edge.length_m * (attraction["factor"] if near else 1.0)
            # Nobody parks on a roundabout.
            if segment.roundabout:
                continue
            if edge.id in towards:
                rows["origins"].append((edge.id, middle, local))
            if edge.id in onwards:
                rows["destinations"].append((edge.id, middle, local))

    def gather(name: str) -> Places:
        if not rows[name]:
            raise SimulationError(f"The study area has no {name} for {vehicle_class}")
        edges, positions, weights = zip(*rows[name], strict=True)
        total = np.array(weights, dtype=float)
        return Places(np.array(edges), np.array(positions), total / total.sum())

    return Terminals(**{name: gather(name) for name in rows})


def draw_departures(rng: np.random.Generator, assumptions: Assumptions) -> np.ndarray:
    """Seconds after midnight. The warm-up continues the first hour backwards."""
    shares = np.array(assumptions["demand.hourly_shares"])
    total = assumptions["demand.daily_trips"]
    counts = rng.multinomial(total, shares)
    times = [
        (START_HOUR + hour) * 3600 + rng.uniform(0, 3600, count)
        for hour, count in enumerate(counts)
    ]
    warm_up = START_HOUR * 3600 - assumptions.start_seconds
    extra = round(total * shares[0] * warm_up / 3600)
    times.append(assumptions.start_seconds + rng.uniform(0, warm_up, extra))
    return np.sort(np.concatenate(times))


def get_period(seconds: np.ndarray) -> np.ndarray:
    hours = seconds / 3600
    return np.where(hours < 12, "morning", np.where(hours < 16, "midday", "evening"))


def draw_pairs(
    rng: np.random.Generator, start: Places, end: Places, count: int, shortest_m: float
) -> tuple[np.ndarray, np.ndarray]:
    """Draw places that are not next to each other."""
    origins, destinations = start.draw(rng, count), end.draw(rng, count)
    for _ in range(MOST_ATTEMPTS):
        distance = np.hypot(*(start.positions[origins] - end.positions[destinations]).T)
        close = np.flatnonzero(distance < shortest_m)
        if not len(close):
            return start.edges[origins], end.edges[destinations]
        origins[close] = start.draw(rng, len(close))
        destinations[close] = end.draw(rng, len(close))
    raise SimulationError("The study area is too small for the shortest trip")


def generate_trips(
    terminals: dict[str, Terminals], assumptions: Assumptions, seed: int
) -> pd.DataFrame:
    """One day of trips, the same for the same seed and assumptions."""
    rng = np.random.default_rng(seed)
    departures = draw_departures(rng, assumptions)
    count = len(departures)
    vehicles = rng.choice(VEHICLES, size=count, p=list(assumptions.vehicle_mix.values()))
    through = rng.random(count) < pd.Series(vehicles).map(assumptions.through_shares).to_numpy()
    periods = get_period(departures)
    kinds = np.where(through, "through", "internal").astype(object)
    for period, shares in assumptions["demand.local_directions"].items():
        rows = np.flatnonzero(~through & (periods == period))
        kinds[rows] = rng.choice(DIRECTIONS, size=len(rows), p=shares)
    origins, destinations = np.empty(count, dtype=object), np.empty(count, dtype=object)
    shortest = assumptions["demand.shortest_trip_m"]
    for heavy in (False, True):
        group = terminals["heavy" if heavy else "light"]
        in_group = np.isin(vehicles, sorted(HEAVY)) == heavy
        for kind, start, end in (
            ("through", group.entries, group.exits),
            ("inbound", group.entries, group.destinations),
            ("outbound", group.origins, group.exits),
            ("internal", group.origins, group.destinations),
        ):
            rows = np.flatnonzero(in_group & (kinds == kind))
            if len(rows):
                origins[rows], destinations[rows] = draw_pairs(
                    rng, start, end, len(rows), shortest
                )
    return pd.DataFrame(
        {
            "depart": np.round(departures, 1),
            "vehicle": vehicles,
            "kind": kinds,
            "origin": origins,
            "destination": destinations,
        }
    )


def generate_reference_trips(
    terminals: dict[str, Terminals],
    network: SumoNetwork,
    assumptions: Assumptions,
    seed: int,
    spacing_seconds: float,
) -> pd.DataFrame:
    """Single vehicles that visit every road at times of almost no traffic."""
    rng = np.random.default_rng(seed)
    mix = assumptions.vehicle_mix
    light = [name for name in VEHICLES if name not in HEAVY]
    parts = []
    usable = {}
    for group, vehicle_class in (("light", "passenger"), ("heavy", "bus")):
        towards, onwards = find_usable_edges(network, vehicle_class)
        usable[group] = towards & onwards
    for _ in range(assumptions["results.reference_vehicles"]):
        edges = np.array(sorted(usable["light"]))
        names = np.array(light + sorted(HEAVY))
        weights = np.array([mix[name] for name in names])
        vehicles = rng.choice(names, size=len(edges), p=weights / weights.sum())
        for index, (edge, vehicle) in enumerate(zip(edges, vehicles, strict=True)):
            if vehicle in HEAVY and edge not in usable["heavy"]:
                vehicles[index] = "car"
        heavy = np.isin(vehicles, sorted(HEAVY))
        origins, destinations = np.empty(len(edges), object), np.empty(len(edges), object)
        for flag, group in ((False, terminals["light"]), (True, terminals["heavy"])):
            rows = np.flatnonzero(heavy == flag)
            origins[rows] = group.entries.edges[group.entries.draw(rng, len(rows))]
            destinations[rows] = group.exits.edges[group.exits.draw(rng, len(rows))]
        part = pd.DataFrame(
            {"vehicle": vehicles, "origin": origins, "destination": destinations, "via": edges}
        )
        parts.append(part.sample(frac=1, random_state=int(rng.integers(2**31))))
    trips = pd.concat(parts, ignore_index=True)
    trips.insert(0, "depart", np.arange(len(trips)) * spacing_seconds)
    trips["kind"] = "reference"
    return trips


def describe_vehicles(assumptions: Assumptions) -> Iterable[str]:
    for name in VEHICLES:
        length, width = assumptions.sizes[name]
        speed, accel, decel, gap, standing = assumptions["vehicles.driving"][name]
        sideways = "arbitrary" if name in ("two_wheeler", "autorickshaw") else "center"
        yield (
            f'<vType id="{name}" vClass="{VEHICLE_CLASSES[name]}" length="{length}" '
            f'width="{width}" maxSpeed="{speed / 3.6:.2f}" accel="{accel}" decel="{decel}" '
            f'tau="{gap}" minGap="{standing}" minGapLat="0.3" latAlignment="{sideways}" '
            'speedFactor="normc(1,0.1,0.7,1.3)"/>'
        )


def write_trips(trips: pd.DataFrame, assumptions: Assumptions, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    via = trips["via"] if "via" in trips else [None] * len(trips)
    with path.open("w", encoding="utf-8", newline="\n") as file:
        file.write("<routes>\n")
        file.writelines(f"{line}\n" for line in describe_vehicles(assumptions))
        for number, (row, passing) in enumerate(zip(trips.itertuples(), via, strict=True)):
            # Trips from the edge of the area start at the beginning of the road.
            inside = row.kind in ("outbound", "internal")
            position = "random" if inside else "base"
            arrival = "random" if row.kind in ("inbound", "internal") else "max"
            extra = f' via="{passing}"' if passing else ""
            file.write(
                f'<trip id="{number}" type="{row.vehicle}" depart="{row.depart:.1f}" '
                f'from="{row.origin}" to="{row.destination}"{extra} departLane="best" '
                f'departPos="{position}" departSpeed="max" arrivalPos="{arrival}"/>\n'
            )
        file.write("</routes>\n")


def summarise_trips(trips: pd.DataFrame, assumptions: Assumptions) -> dict:
    """Count the trips from 06:00, without the warm-up."""
    counted = trips[trips["depart"] >= START_HOUR * 3600]
    hours = (counted["depart"] // 3600).astype(int)
    return {
        "trips": len(counted),
        "warm_up_trips": len(trips) - len(counted),
        "by_vehicle": {name: int((counted["vehicle"] == name).sum()) for name in VEHICLES},
        "by_kind": dict(sorted(Counter(counted["kind"]).items())),
        "by_hour": [int((hours == hour).sum()) for hour in range(START_HOUR, END_HOUR)],
    }
