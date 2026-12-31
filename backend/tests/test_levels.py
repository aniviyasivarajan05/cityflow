import json

from app.core.levels import CONGESTED_RATIO, LEVELS, LEVELS_FILE, LevelKey


def test_the_levels_come_from_the_shared_file() -> None:
    assert json.loads(LEVELS_FILE.read_text(encoding="utf-8"))["levels"] == LEVELS
    assert tuple(level["key"] for level in LEVELS) == LevelKey.__args__
    starts = [level["from_ratio"] for level in LEVELS]
    assert starts == sorted(starts) and starts[0] == 0
    assert CONGESTED_RATIO == 0.7
