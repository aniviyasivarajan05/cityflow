"""Signal plans: Webster's calculation, the decisions of each plan and the common rules.

Every plan only asks for the next phase. `SignalHead` decides whether the rules allow it, so
the shortest and longest green, amber and all red are the same for all plans.
"""

import math
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field
from typing import Any, Protocol

from simulation.errors import SimulationError
from simulation.signals import Rules, SignalJunction, SignalSettings, find_conflicts

DEFAULT, FIXED, ACTUATED, MAX_PRESSURE = "default", "fixed", "actuated", "max_pressure"
PLANS = (DEFAULT, FIXED, ACTUATED, MAX_PRESSURE)
# Without vehicle detectors, only a fixed plan is possible.
NEED_DETECTORS = (DEFAULT, ACTUATED, MAX_PRESSURE)


@dataclass(frozen=True)
class SignalPlan:
    """Times in seconds, by phase."""

    kind: str
    shortest: tuple[int, ...]
    longest: tuple[int, ...]
    green: tuple[int, ...] = ()  # Fixed plan
    cycle: int | None = None
    flow_ratios: tuple[float, ...] = ()
    calculated_cycle: float | None = None
    gap: float | None = None  # Default and vehicle-actuated plan
    decision: int | None = None  # Max-pressure plan
    turn_shares: Mapping[str, Mapping[str, float]] = field(default_factory=dict)
    saturation: Mapping[str, float] = field(default_factory=dict)  # Vehicles a second

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# Webster's method


def calculate_cycle(lost_s: float, flow_ratio: float) -> float:
    """Cycle with the least delay after Webster (1958): (1.5 L + 5) / (1 - Y)."""
    if not 0 <= flow_ratio < 1:
        raise SimulationError("Webster's formula needs a sum of flow ratios below 1")
    return (1.5 * lost_s + 5) / (1 - flow_ratio)


def split_green(
    total: int, ratios: Sequence[float], shortest: Sequence[int], longest: Sequence[int]
) -> tuple[int, ...]:
    """Divide whole seconds of green in proportion to the flow ratios, within the limits."""
    if total < sum(shortest):
        raise SimulationError("The cycle is too short for the shortest green times")
    fixed: dict[int, float] = {}
    while True:
        free = [i for i in range(len(ratios)) if i not in fixed]
        rest = total - sum(fixed.values())
        weight = sum(ratios[i] for i in free)
        parts = {
            i: rest * ratios[i] / weight if weight else rest / len(free) for i in free
        }
        # Phases that are too short are settled first, because they take time from the others.
        low = {i: float(shortest[i]) for i in free if parts[i] < shortest[i]}
        high = {i: float(longest[i]) for i in free if parts[i] > longest[i]}
        if not low and not high:
            break
        fixed |= low or high
        if len(fixed) == len(ratios):
            parts = {}
            break
    exact = [fixed.get(i, parts.get(i, 0.0)) for i in range(len(ratios))]
    green = [math.floor(value + 1e-9) for value in exact]
    order = sorted(range(len(exact)), key=lambda i: (green[i] - exact[i], i))
    for i in order[: round(sum(exact)) - sum(green)]:
        green[i] += 1
    return tuple(green)


def calculate_fixed_plan(
    ratios: Sequence[float], shortest: Sequence[int], settings: SignalSettings
) -> SignalPlan:
    """A fixed plan after Webster from the highest flow ratio of each phase."""
    rules, count = Rules.of(settings), len(ratios)
    start_loss = settings["start_loss_s"]
    lost, total = count * (start_loss + rules.all_red), sum(ratios)
    calculated = None
    cycle = longest_cycle = settings["longest_cycle_s"]
    if total < settings["highest_flow_ratio"]:
        calculated = calculate_cycle(lost, total)
        step = settings["cycle_step_s"]
        cycle = min(step * math.ceil(calculated / step), longest_cycle)
        least = sum(shortest) + count * rules.change
        cycle = max(cycle, step * math.ceil(least / step))
    # Traffic also uses a part of the amber. Without it the green would be the effective green.
    longest = (rules.longest_green,) * count
    green = split_green(cycle - count * rules.change, ratios, shortest, longest)
    return SignalPlan(
        kind=FIXED,
        shortest=tuple(shortest),
        longest=longest,
        green=green,
        cycle=sum(green) + count * rules.change,
        flow_ratios=tuple(round(ratio, 4) for ratio in ratios),
        calculated_cycle=None if calculated is None else round(calculated, 1),
    )


@dataclass(frozen=True)
class ApproachVolume:
    """Traffic of an approach in one hour, from simulations."""

    vehicles: float
    car_units: float
    exits: Mapping[str, float]


def get_flow_ratios(
    junction: SignalJunction, volumes: Mapping[str, ApproachVolume], settings: SignalSettings
) -> list[float]:
    """The highest flow ratio of each phase. Roads with green in several phases do not count."""
    ratios = [0.0] * len(junction.phases)
    for edge, approach in junction.approaches.items():
        phases = junction.list_phases(edge)
        if len(phases) == 1 and edge in volumes:
            capacity = approach.lane_count * settings["saturation_pcu_per_lane"]
            ratios[phases[0]] = max(ratios[phases[0]], volumes[edge].car_units / capacity)
    return ratios


def build_plans(
    junction: SignalJunction,
    volumes: Mapping[str, ApproachVolume],
    settings: SignalSettings,
    gap: float,
    decision: int,
) -> dict[str, SignalPlan]:
    """Every plan of a junction. A hypothetical signal has no default plan."""
    count, rules = len(junction.phases), Rules.of(settings)
    shortest = tuple(junction.get_shortest_green(p, settings) for p in range(count))
    highest = (rules.longest_green,) * count
    fixed = calculate_fixed_plan(get_flow_ratios(junction, volumes, settings), shortest, settings)
    factor = settings["longest_green_factor"]
    shares, saturation = {}, {}
    for edge, approach in junction.approaches.items():
        volume = volumes.get(edge)
        exits = dict.fromkeys(link.exit for link in junction.links if link.approach == edge)
        total = sum(volume.exits.get(name, 0) for name in exits) if volume else 0
        shares[edge] = {
            name: volume.exits.get(name, 0) / total if total else 1 / len(exits) for name in exits
        }
        units = volume.car_units / volume.vehicles if volume and volume.vehicles else 1.0
        saturation[edge] = (
            approach.lane_count * settings["saturation_pcu_per_lane"] / units / 3600
        )
    plans = {
        FIXED: fixed,
        ACTUATED: SignalPlan(
            kind=ACTUATED,
            shortest=shortest,
            longest=tuple(
                min(max(math.ceil(factor * green), least), rules.longest_green)
                for green, least in zip(fixed.green, shortest, strict=True)
            ),
            gap=gap,
        ),
        MAX_PRESSURE: SignalPlan(
            kind=MAX_PRESSURE,
            shortest=shortest,
            longest=highest,
            decision=decision,
            turn_shares=shares,
            saturation=saturation,
        ),
    }
    if junction.durations:
        plans[DEFAULT] = get_default_plan(junction, settings)
    return plans


def get_default_plan(junction: SignalJunction, settings: SignalSettings) -> SignalPlan:
    """The plan that the network tool wrote: greens end at a gap, within the same limits."""
    phases = range(len(junction.phases))
    shortest = tuple(
        max(settings["default_shortest_s"], junction.get_shortest_green(p, settings))
        for p in phases
    )
    longest = min(settings["default_longest_s"], settings["longest_green_s"])
    return SignalPlan(
        kind=DEFAULT,
        shortest=shortest,
        longest=tuple(max(longest, least) for least in shortest),
        gap=settings["default_gap_s"],
    )


# Decisions while a signal runs


@dataclass(frozen=True)
class Reading:
    """What detectors see in one second: standing vehicles, and vehicles near the stop line."""

    standing: Mapping[str, int] = field(default_factory=dict)  # By approach
    near: Mapping[str, bool] = field(default_factory=dict)
    beyond: Mapping[str, int] = field(default_factory=dict)  # Standing vehicles by exit


class Control(Protocol):
    def choose(self, phase: int, green_s: int, reading: Reading) -> int | None:
        """The next phase, or None to stay."""


class FixedControl:
    def __init__(self, plan: SignalPlan) -> None:
        self.green = plan.green

    def choose(self, phase: int, green_s: int, reading: Reading) -> int | None:
        return (phase + 1) % len(self.green) if green_s >= self.green[phase] else None


class ActuatedControl:
    """Green lasts while vehicles follow each other, and then goes to the next phase."""

    def __init__(self, plan: SignalPlan, junction: SignalJunction) -> None:
        self.gap, self.empty_s, self.phase = plan.gap, 0, None
        count = len(junction.phases)
        # Only roads that lose their green can hold it.
        self.holding = [
            [
                edge
                for edge in junction.approaches
                if junction.is_served(edge, p) and not junction.is_served(edge, (p + 1) % count)
            ]
            for p in range(count)
        ]

    def choose(self, phase: int, green_s: int, reading: Reading) -> int | None:
        if phase != self.phase:
            self.phase, self.empty_s = phase, 0
        busy = any(reading.near.get(edge) for edge in self.holding[phase])
        self.empty_s = 0 if busy else self.empty_s + 1
        return (phase + 1) % len(self.holding) if self.empty_s >= self.gap else None


def calculate_pressures(
    junction: SignalJunction, plan: SignalPlan, reading: Reading
) -> list[float]:
    """Pressure of each phase after Varaiya (2013).

    For every way with green, the standing vehicles that want to use it minus those beyond the
    junction, times the vehicles that can pass in a second.
    """
    ways = [
        {
            (link.approach, link.exit)
            for link in junction.links
            if link.index in phase
        }
        for phase in junction.phases
    ]
    pressures = []
    for phase in ways:
        total = 0.0
        for edge, exit_edge in sorted(phase):
            share = plan.turn_shares[edge][exit_edge]
            waiting = share * reading.standing.get(edge, 0) - reading.beyond.get(exit_edge, 0)
            total += share * plan.saturation[edge] * waiting
        pressures.append(total)
    return pressures


class MaxPressureControl:
    """Green goes to the phase with the highest pressure, checked every few seconds."""

    def __init__(self, plan: SignalPlan, junction: SignalJunction, rules: Rules) -> None:
        self.plan, self.junction = plan, junction
        count = len(junction.phases)
        self.red_s = [0] * count
        # Each other phase that waits may need its shortest green first.
        turn = max(plan.shortest) + rules.change
        self.overdue_s = rules.longest_red - rules.change - (count - 2) * turn

    def choose(self, phase: int, green_s: int, reading: Reading) -> int | None:
        others = [p for p in range(len(self.red_s)) if p != phase]
        oldest = max(others, key=lambda p: (self.red_s[p], -p))
        if self.red_s[oldest] >= self.overdue_s:
            return oldest
        pressures = calculate_pressures(self.junction, self.plan, reading)
        best = max(others, key=lambda p: (pressures[p], self.red_s[p], -p))
        if green_s >= self.plan.longest[phase]:
            return best
        since = green_s - self.plan.shortest[phase]
        if since >= 0 and since % self.plan.decision == 0 and pressures[best] > pressures[phase]:
            return best
        return None

    def count_red(self, green: int | None) -> None:
        self.red_s = [0 if p == green else s + 1 for p, s in enumerate(self.red_s)]


def create_control(plan: SignalPlan, junction: SignalJunction, rules: Rules) -> Control:
    if plan.kind == FIXED:
        return FixedControl(plan)
    if plan.kind == MAX_PRESSURE:
        return MaxPressureControl(plan, junction, rules)
    return ActuatedControl(plan, junction)


class SignalHead:
    """Shows the phases of a plan and keeps the rules, whatever the plan asks for."""

    def __init__(self, junction: SignalJunction, plan: SignalPlan, rules: Rules) -> None:
        self.junction, self.plan, self.rules = junction, plan, rules
        self.control = create_control(plan, junction, rules)
        self.phase, self.green_s = 0, 0
        self.next: int | None = None
        self.change_s = 0
        self.state = junction.describe_state(junction.phases[0])

    def step(self, reading: Reading) -> str:
        """Advance by a second and return the state for it."""
        if self.next is None:
            self.green_s += 1
            self.consider(reading)
        else:
            self.change_s += 1
            if self.change_s >= self.rules.change:
                self.phase, self.next, self.green_s = self.next, None, 0
        if isinstance(self.control, MaxPressureControl):
            self.control.count_red(self.phase if self.next is None else None)
        self.state = self.describe()
        return self.state

    def consider(self, reading: Reading) -> None:
        wanted = self.control.choose(self.phase, self.green_s, reading)
        if self.green_s < self.plan.shortest[self.phase]:
            return
        if wanted is None and self.green_s >= self.plan.longest[self.phase]:
            wanted = (self.phase + 1) % len(self.junction.phases)
        if wanted is not None and wanted != self.phase:
            self.next, self.change_s = wanted, 0

    def describe(self) -> str:
        current = self.junction.phases[self.phase]
        if self.next is None:
            return self.junction.describe_state(current)
        # Ways with green in both phases keep it.
        kept = current & self.junction.phases[self.next]
        amber = current - kept if self.change_s < self.rules.amber else ()
        return self.junction.describe_state(kept, amber)


# Check of what a signal really showed


def check_states(
    states: Sequence[str], junction: SignalJunction, plan: SignalPlan, rules: Rules
) -> list[str]:
    """Violations of the rules in the states of consecutive seconds."""
    problems = []
    phases = {junction.describe_state(phase): p for p, phase in enumerate(junction.phases)}
    last_open: dict[int, int] = defaultdict(lambda: -(10**6))
    amber_s: dict[int, int] = defaultdict(int)
    runs: list[tuple[int, int]] = []
    pairs: dict[int, set[int]] = defaultdict(set)
    for a, b in junction.conflicts:
        pairs[a].add(b)
        pairs[b].add(a)
    before = states[0] if states else ""
    for second, state in enumerate(states):
        green = [i for i, light in enumerate(state) if light in "Gg"]
        if found := find_conflicts(green, junction):
            problems.append(f"second {second}: conflicting ways {found} have green together")
        for i, light in enumerate(state):
            was = before[i]
            if was in "Gg" and light == "r":
                problems.append(f"second {second}: way {i} changes to red without amber")
            if was == "y" and light != "y" and amber_s[i] != rules.amber:
                problems.append(f"second {second}: way {i} had {amber_s[i]} seconds of amber")
            amber_s[i] = amber_s[i] + 1 if light == "y" else 0
            if light in "Gg" and was not in "Gg":
                late = [j for j in pairs[i] if second - last_open[j] <= rules.all_red]
                if late:
                    problems.append(f"second {second}: way {i} opens too early after {late}")
            if light != "r":
                last_open[i] = second
        phase = phases.get(state)
        if phase is not None:
            if runs and before == state:
                runs[-1] = (phase, runs[-1][1] + 1)
            else:
                runs.append((phase, 1))
        before = state
    # The first and the last green may be cut off.
    for phase, seconds in runs[1:-1]:
        if not plan.shortest[phase] <= seconds <= plan.longest[phase]:
            problems.append(f"phase {phase + 1} had {seconds} seconds of green")
    return problems


def list_greens(states: Sequence[str], junction: SignalJunction) -> list[tuple[int, int, int]]:
    """Phase, first second and length of every green."""
    phases = {junction.describe_state(phase): p for p, phase in enumerate(junction.phases)}
    greens: list[tuple[int, int, int]] = []
    before = None
    for second, state in enumerate(states):
        if (phase := phases.get(state)) is not None:
            if state == before:
                greens[-1] = (phase, greens[-1][1], greens[-1][2] + 1)
            else:
                greens.append((phase, second, 1))
        before = state
    return greens
