"""Reads road attributes from OpenStreetMap tags and fills gaps with stated assumptions."""

import re
from dataclasses import dataclass

Tags = dict[str, str]

# Free-flow speeds in km/h where no speed limit is mapped. These are assumptions for the
# analysis and not legal limits. docs/road-network.md gives the reasons.
ASSUMED_SPEED_KMH = {
    "motorway": 100,
    "trunk": 80,
    "primary": 50,
    "secondary": 40,
    "tertiary": 40,
    "motorway_link": 50,
    "trunk_link": 40,
    "primary_link": 30,
    "secondary_link": 30,
    "tertiary_link": 30,
    "unclassified": 30,
    "residential": 25,
    "living_street": 15,
    "service": 15,
    "road": 25,
}
# Classes that are shown together, with link roads beside the road they belong to
GROUPS = {
    "motorway": "trunk",
    "unclassified": "local",
    "residential": "local",
    "living_street": "local",
    "road": "local",
}
# Narrow roads without separate lanes for the two directions
SINGLE_LANE = {"residential", "living_street", "service", "road"}
TWO_LANE_CARRIAGEWAY = {"motorway", "trunk", "primary"}

KMH_PER_MPH = 1.609344
SPEED_RANGE_KMH = (5, 130)
MOST_LANES = 8

OPEN = {"yes", "permissive", "destination", "designated", "official", "permit"}
CLOSED = {"no", "private", "agricultural", "forestry", "emergency"}
# From the most specific key to the most general one
ACCESS_KEYS = ("motorcar", "motor_vehicle", "vehicle", "access")
# Parts of car parks and private entrances, not public roads
PRIVATE_SERVICES = {"parking_aisle", "driveway", "drive-through", "emergency_access"}


@dataclass(frozen=True)
class Attributes:
    road_class: str
    road_group: str
    name: str | None
    ref: str | None
    # Every name and number, for the search
    search_text: str
    oneway: bool
    oneway_assumed: bool
    # Traffic runs against the order of the points in OpenStreetMap
    reversed: bool
    lanes: int
    lanes_assumed: bool
    speed_kmh: float
    speed_assumed: bool
    bridge: bool
    bridge_assumed: bool
    tunnel: bool
    roundabout: bool
    # Tags with a value that cannot be true or is not understood
    invalid: tuple[str, ...]


def get_group(road_class: str) -> str:
    base = road_class.removesuffix("_link")
    return GROUPS.get(base, base)


def find_exclusion(tags: Tags) -> str | None:
    """Return why a road is left out, or None if motor vehicles may use it."""
    for key in ACCESS_KEYS:
        value = tags.get(key)
        if value in CLOSED:
            return "no public access for motor vehicles"
        if value in OPEN:
            break
    if tags.get("service") in PRIVATE_SERVICES:
        return "car park aisle or private entrance"
    if tags.get("area") == "yes":
        return "mapped as an area"
    return None


def simplify_text(text: str) -> str:
    """Ignore case, spaces and punctuation, which vary between mapped names."""
    return "".join(character for character in text.casefold() if character.isalnum())


def parse_speed(value: str) -> float | None:
    match = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(km/h|kmh|mph)?", value.strip())
    if not match:
        return None
    speed = float(match[1]) * (KMH_PER_MPH if match[2] == "mph" else 1)
    lowest, highest = SPEED_RANGE_KMH
    return round(speed, 1) if lowest <= speed <= highest else None


def parse_lanes(value: str) -> int | None:
    lanes = int(value) if value.isascii() and value.isdigit() else 0
    return lanes if 1 <= lanes <= MOST_LANES else None


def assume_lanes(road_class: str, oneway: bool) -> int:
    """Lanes of the whole road, which is both directions unless it is one-way."""
    if oneway:
        return 2 if road_class in TWO_LANE_CARRIAGEWAY else 1
    return 1 if road_class in SINGLE_LANE or road_class.endswith("_link") else 2


def read_direction(tags: Tags) -> tuple[bool, bool, bool, bool]:
    """Return one-way, reversed, assumed and understood."""
    value = tags.get("oneway")
    if value in ("yes", "true", "1"):
        return True, False, False, True
    if value in ("-1", "reverse"):
        return True, True, False, True
    if value in ("no", "false", "0"):
        return False, False, False, True
    # Roundabouts and motorways are one-way by the definition of their tags.
    implied = tags.get("junction") in ("roundabout", "circular") or (
        tags["highway"] == "motorway"
    )
    return implied, False, not implied, value is None


def read_attributes(tags: Tags) -> Attributes:
    road_class = tags["highway"]
    oneway, is_reversed, oneway_assumed, understood = read_direction(tags)
    lanes = parse_lanes(tags["lanes"]) if "lanes" in tags else None
    speed = parse_speed(tags["maxspeed"]) if "maxspeed" in tags else None
    invalid = [
        key
        for key, wrong in (
            ("oneway", not understood),
            ("lanes", "lanes" in tags and lanes is None),
            ("maxspeed", "maxspeed" in tags and speed is None),
        )
        if wrong
    ]
    names = [
        tags[key]
        for key in ("name", "name:en", "alt_name", "old_name", "name:ml", "ref")
        if tags.get(key)
    ]
    return Attributes(
        road_class=road_class,
        road_group=get_group(road_class),
        name=tags.get("name") or tags.get("name:en") or None,
        ref=tags.get("ref") or None,
        search_text=" ".join(filter(None, map(simplify_text, names))),
        oneway=oneway,
        oneway_assumed=oneway_assumed,
        reversed=is_reversed,
        lanes=lanes or assume_lanes(road_class, oneway),
        lanes_assumed=lanes is None,
        speed_kmh=speed or ASSUMED_SPEED_KMH[road_class],
        speed_assumed=speed is None,
        bridge=tags.get("bridge", "no") != "no",
        bridge_assumed="bridge" not in tags,
        tunnel=tags.get("tunnel", "no") not in ("no", "culvert"),
        roundabout=tags.get("junction") in ("roundabout", "circular"),
        invalid=tuple(invalid),
    )


def read_level(tags: Tags) -> int:
    """Vertical position compared with roads that cross here."""
    try:
        return int(tags["layer"])
    except (KeyError, ValueError):
        if tags.get("bridge", "no") != "no":
            return 1
        return -1 if tags.get("tunnel", "no") not in ("no", "culvert") else 0
