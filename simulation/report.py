"""Writes the results of the simulation as a readable report."""

from collections.abc import Callable
from typing import Any

import pandas as pd

from data_pipeline.network.report import make_table
from simulation.config import SimulationPaths
from simulation.state import read_json

SEED_ROWS: tuple[tuple[str, str], ...] = (
    ("requested", "Vehicles requested, with warm-up"),
    ("inserted", "Vehicles that entered"),
    ("never_entered", "Vehicles that never entered"),
    ("unfinished", "Still driving at 22:00"),
    ("teleported", "Moved on after standing too long"),
    ("teleported_jam", "– in a queue"),
    ("teleported_yield", "– while giving way"),
    ("teleported_wrong_lane", "– in the wrong lane"),
    ("collisions", "Overlapping vehicles"),
    ("emergency_stops", "Emergency stops"),
    ("gridlock_minutes", "Longest gridlock in minutes"),
    ("most_vehicles", "Most vehicles at the same time"),
    ("average_trip_m", "Average trip in metres"),
    ("average_trip_s", "Average trip in seconds"),
    ("average_loss_s", "Average time lost in seconds"),
    ("wall_seconds", "Run time in seconds"),
)


def format_time(minute: float) -> str:
    return f"{int(minute) // 60:02}:{int(minute) % 60:02}"


def with_spread(row: dict[str, Any], name: str, form: Callable[[float], str]) -> str:
    return f"{form(row[name])} ± {form(row[f'{name}_sd'])}"


def describe_seeds(seeds: list[dict[str, Any]]) -> str:
    rows = [
        (label, *(f"{seed[name]:,.0f}" for seed in seeds)) for name, label in SEED_ROWS
    ]
    return make_table(("Measure", *(f"Seed {seed['seed']}" for seed in seeds)), rows)


def describe_ring(rows: list[dict[str, Any]]) -> str:
    def show(row: dict[str, Any], name: str) -> str:
        if row[name] is None:
            return "–"
        spread = row[f"{name}_sd"]
        return f"{row[name]:.1f}" + (f" ± {spread:.1f}" if spread is not None else "") + " km/h"

    return make_table(
        ("Peak", "Laps", "Journey speed of test cars", "Speed of all traffic", "Vehicles per hour"),
        [
            (
                row["peak"],
                row["laps"],
                show(row, "journey_kmh"),
                show(row, "speed_kmh"),
                f"{row['busiest_vehicles_per_hour']:,.0f}",
            )
            for row in rows
        ],
    )


def describe_warnings(rows: list[dict[str, Any]]) -> str:
    def join(parts: dict[str, float]) -> str:
        return ", ".join(f"{name} {number:g}" for name, number in parts.items())

    return make_table(
        ("Kind", "Junction", "Roads", "Per seed", "Reasons", "Vehicles"),
        [
            (
                row["kind"],
                f"`{row['junction']}`",
                row["roads"],
                f"{row['per_seed']:.1f}",
                join(row["reasons"]),
                join(row["vehicles"]),
            )
            for row in rows
        ],
    )


def write_report(paths: SimulationPaths) -> None:
    summary = read_json(paths.summary)
    network, roads = summary["network"], summary["roads"]
    matching, turns, guessed = network["matching"], network["turns"], network["guessed"]
    junctions = pd.read_csv(paths.guessed_junctions)
    main = junctions[junctions["main_road"]].fillna("")
    sections = [
        "# Simulated traffic of central Thrissur",
        "Results of a simulation that rests on assumptions. Nothing here is a measurement. "
        f"Eclipse SUMO {summary['sumo_version']}, roads and assumptions `{summary['version']}`. Roads © "
        "OpenStreetMap contributors, ODbL 1.0.",
        "## Network",
        make_table(
            ("Measure", "Value"),
            [
                ("Radius", f"{network['study_area']['radius_m']:,} m"),
                ("Road segments", f"{matching['segments']:,}"),
                ("Length", f"{matching['length_km']:.1f} km"),
                ("Matched length", f"{100 * matching['matched_length_share']:.1f}%"),
                ("SUMO edges", f"{matching['edges']:,}"),
                (
                    "Two-way edges with lanes on the left / right",
                    f"{network['driving_side']['left']:,} / {network['driving_side']['right']:,}",
                ),
                (
                    network["ring"]["name"],
                    "clockwise" if network["ring"]["clockwise"] else "not clockwise",
                ),
                ("Turn restrictions applied", turns["restrictions"]),
                ("Turn restrictions not respected", turns["restrictions_broken"]),
                ("Permitted turns", f"{turns['permitted_turns']:,}"),
                ("– missing at a stored junction", turns["missing_turns"]),
                ("– missing inside joined junctions", turns["missing_in_joined_junctions"]),
                ("– missing for turning back", turns["missing_turning_back"]),
            ],
        ),
        "## Crossings and bus stops",
        make_table(
            ("Measure", "Number"),
            [
                (f"{kind.replace('_', ' ').capitalize()}: {name.replace('_', ' ')}", number)
                for kind in ("crossings", "bus_stops")
                for name, number in network["roadside"][kind].items()
            ],
        ),
        "## Segments without a match",
        make_table(
            ("Reason", "Segments", "Length"),
            [
                (reason, part["segments"], f"{part['length_km']:.2f} km")
                for reason, part in matching["unmatched"].items()
            ],
        ),
        "## Runs",
        describe_seeds(summary["seeds"]),
        "## Roads",
        make_table(
            ("Measure", "Segments"),
            [
                ("With results", f"{roads['with_results']:,}"),
                (
                    f"Without any traffic ({roads['without_traffic_km']:.1f} km)",
                    f"{roads['without_traffic']:,}",
                ),
                ("Cannot be reached", f"{roads['never_reached']:,}"),
                ("Always too few vehicles", f"{roads['always_few_vehicles']:,}"),
            ],
        ),
        "## Slowest 15 minutes",
        "Average and standard deviation between seeds.",
        make_table(
            ("Peak", "From", "Speed", "Vehicles", "Standing", "Congested length"),
            [
                (
                    peak["peak"],
                    format_time(peak["minute"]),
                    with_spread(peak, "speed_kmh", "{:.1f}".format) + " km/h",
                    with_spread(peak, "vehicles", "{:,.0f}".format),
                    with_spread(peak, "queue_vehicles", "{:,.0f}".format),
                    with_spread(peak, "congested_share", "{:.1%}".format),
                )
                for peak in summary["peaks"]
            ],
        ),
        "## Swaraj Round",
        "Two hours from 09:00, 13:00 and 17:00. Test cars drive one lap and include every stop "
        "on the way. The speed of all traffic leaves out buses at stops and vehicles at the kerb.",
        describe_ring(summary["ring"]),
        "## Warnings by junction",
        f"Average number per seed at the junctions with the most warnings. "
        f"`{paths.warnings.name}` holds all.",
        describe_warnings(summary["warnings"]),
        "## Guessed junctions",
        f"At {guessed['junctions']:,} junctions the lanes or signals rest on a guess, "
        f"{guessed['main_road_junctions']:,} of them on main roads. The list below holds the "
        f"main roads, `{paths.guessed_junctions.name}` all.",
        make_table(
            ("Junction", "Latitude", "Longitude", "Roads", "Assumed lanes", "Signals"),
            [
                (
                    f"`{row.junction}`",
                    row.latitude,
                    row.longitude,
                    row.roads or "–",
                    row.roads_with_assumed_lanes,
                    "plan guessed" if row.signals else "none",
                )
                for row in main.itertuples()
            ],
        ),
    ]
    paths.report.parent.mkdir(parents=True, exist_ok=True)
    paths.report.write_text("\n\n".join(sections) + "\n", encoding="utf-8")
