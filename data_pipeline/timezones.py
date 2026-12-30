import pandas as pd

from data_pipeline.dataset import TIMEZONE
from data_pipeline.errors import PipelineError


def to_utc(local: pd.DatetimeIndex) -> pd.DatetimeIndex:
    """Interpret local clock times in the dataset's zone and convert them to UTC."""
    try:
        zoned = local.tz_localize(TIMEZONE, ambiguous="raise", nonexistent="raise")
    except ValueError as exc:
        # Raised for times inside the hour skipped in spring or repeated in autumn.
        raise PipelineError(
            f"A timestamp does not identify one moment in {TIMEZONE}: {exc}"
        ) from exc
    return zoned.tz_convert("UTC")
