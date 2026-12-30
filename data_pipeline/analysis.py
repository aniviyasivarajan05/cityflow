"""Calculates free-flow speeds, congestion and time patterns from the cleaned readings.

Arrays have one row per time and one column per sensor. Only readings that may be used as
targets are analysed, so filled, missing and duplicated readings never contribute.
"""

from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from data_pipeline.config import Rules
from data_pipeline.dataset import KMH_PER_MPH, READINGS_PER_HOUR, TIMEZONE
from data_pipeline.storage.parquet import Readings

# Hours of the local night in which congestion is rarest.
LOW_TRAFFIC_START_HOUR = 22
LOW_TRAFFIC_END_HOUR = 5
LOW_TRAFFIC_READINGS = 7 * READINGS_PER_HOUR

SPEED_BIN_KMH = 5
SPEED_BINS = 34  # Up to 170 km/h, above the highest accepted speed of 100 mph

COMPARED_RATIOS = (0.6, 0.65, 0.7, 0.75, 0.8)
RATIO_BIN = 0.05
LAGS_HOURS = (1, 24, 168)
HOURS_PER_WEEK = 168
MIN_SEASONALITY_WEEKS = 3
CONFIDENCE = 0.95
RESAMPLES = 10_000
TREND_RESAMPLES = 2_000
TREND_DAYS = 30


@dataclass(frozen=True)
class Analysis:
    sensors: pd.DataFrame
    hourly: pd.DataFrame
    daily: pd.DataFrame
    network_hours: pd.DataFrame
    speed_bins: pd.DataFrame
    results: dict[str, Any]


def calculate_free_flow(speeds: np.ndarray, hours: np.ndarray, rules: Rules) -> np.ndarray:
    """Return a high percentile of each sensor's speeds in low-traffic hours."""
    quiet = speeds[(hours >= LOW_TRAFFIC_START_HOUR) | (hours < LOW_TRAFFIC_END_HOUR)]
    minimum = rules.free_flow_min_nights * LOW_TRAFFIC_READINGS
    enough = np.isfinite(quiet).sum(axis=0) >= minimum
    free_flow = np.full(speeds.shape[1], np.nan)
    if enough.any():
        free_flow[enough] = np.nanpercentile(
            quiet[:, enough], rules.free_flow_percentile, axis=0
        )
    return free_flow


def add_up(values: np.ndarray, starts: np.ndarray) -> np.ndarray:
    return np.add.reduceat(values, starts, axis=0)


def summarise_periods(
    readings: Readings, speeds: np.ndarray, congested: np.ndarray, starts: np.ndarray
) -> dict[str, np.ndarray]:
    """Total the readings of consecutive periods that begin at the given rows."""
    known = np.isfinite(speeds)
    return {
        "analysed_readings": add_up(known.astype(np.int32), starts),
        "congested_readings": add_up(congested.astype(np.int32), starts),
        "total_readings": np.broadcast_to(
            np.diff(np.append(starts, len(speeds)))[:, None], (len(starts), speeds.shape[1])
        ),
        "speed_sum_kmh": add_up(np.where(known, speeds, 0) * KMH_PER_MPH, starts),
    }


def find_starts(labels: pd.Index) -> np.ndarray:
    return np.flatnonzero(np.append(True, labels[1:] != labels[:-1]))


def build_hourly(
    readings: Readings, speeds: np.ndarray, congested: np.ndarray, starts: np.ndarray
) -> pd.DataFrame:
    totals = summarise_periods(readings, speeds, congested, starts)
    analysed = totals["analysed_readings"]
    with np.errstate(invalid="ignore"):
        mean = totals["speed_sum_kmh"] / analysed / KMH_PER_MPH
    known = np.isfinite(speeds)
    lowest = np.minimum.reduceat(np.where(known, speeds, np.inf), starts, axis=0)
    highest = np.maximum.reduceat(np.where(known, speeds, -np.inf), starts, axis=0)
    columns = {
        "mean_speed_mph": np.round(mean, 2),
        "mean_speed_kmh": np.round(mean * KMH_PER_MPH, 2),
        "min_speed_mph": np.where(analysed > 0, lowest, np.nan),
        "max_speed_mph": np.where(analysed > 0, highest, np.nan),
        **{
            f"{name}_readings": add_up(mask.astype(np.int32), starts)
            for name, mask in readings.quality.items()
        },
        "duplicated_readings": add_up(readings.duplicated.astype(np.int32), starts),
        "analysed_readings": analysed,
        "congested_readings": totals["congested_readings"],
    }
    sensors = len(readings.sensor_ids)
    return pd.DataFrame(
        {
            "sensor_id": np.repeat(readings.sensor_ids, len(starts)),
            "hour_start": np.tile(readings.index[starts].tz_localize(None), sensors),
            **{name: values.T.ravel() for name, values in columns.items()},
        }
    )


def build_daily(
    readings: Readings,
    speeds: np.ndarray,
    congested: np.ndarray,
    local: pd.DatetimeIndex,
) -> pd.DataFrame:
    dates = local.normalize()
    starts = find_starts(dates)
    totals = summarise_periods(readings, speeds, congested, starts)
    sensors = len(readings.sensor_ids)
    return pd.DataFrame(
        {
            "sensor_id": np.repeat(readings.sensor_ids, len(starts)),
            "local_date": np.tile(dates[starts], sensors),
            **{name: values.T.ravel() for name, values in totals.items()},
        }
    )


def build_network_hours(
    readings: Readings,
    speeds: np.ndarray,
    congested: np.ndarray,
    starts: np.ndarray,
    local: pd.DatetimeIndex,
) -> pd.DataFrame:
    totals = summarise_periods(readings, speeds, congested, starts)
    return pd.DataFrame(
        {
            "hour_start": readings.index[starts].tz_localize(None),
            "local_date": local[starts].normalize(),
            "local_hour": local[starts].hour,
            "iso_weekday": local[starts].day_of_week + 1,
            **{name: values.sum(axis=1) for name, values in totals.items()},
        }
    )


def build_speed_bins(speeds: np.ndarray, local: pd.DatetimeIndex) -> pd.DataFrame:
    codes, dates = local.normalize().factorize()
    rows, columns = np.nonzero(np.isfinite(speeds))
    bins = (speeds[rows, columns] * KMH_PER_MPH // SPEED_BIN_KMH).astype(int)
    counts = np.bincount(
        codes[rows] * SPEED_BINS + bins, minlength=len(dates) * SPEED_BINS
    ).reshape(len(dates), SPEED_BINS)
    days, bins = np.nonzero(counts)
    return pd.DataFrame(
        {
            "local_date": dates[days],
            "from_kmh": bins * SPEED_BIN_KMH,
            "readings": counts[days, bins],
        }
    )


def get_interval(values: np.ndarray) -> list[float]:
    margin = 100 * (1 - CONFIDENCE) / 2
    low, high = np.percentile(values, (margin, 100 - margin))
    return [float(low), float(high)]


def compare_day_groups(
    weekdays: np.ndarray, weekends: np.ndarray, resamples: int = RESAMPLES
) -> dict[str, Any]:
    """Compare the averages of whole days, given one value per day.

    The interval comes from drawing whole days with replacement within each group.
    Readings of one day depend on each other and would make it far too narrow.
    """
    rng = np.random.default_rng(0)

    def draw(values: np.ndarray) -> np.ndarray:
        return rng.choice(values, (resamples, len(values))).mean(axis=1)

    return {
        "weekday": float(weekdays.mean()),
        "weekend": float(weekends.mean()),
        "difference": float(weekdays.mean() - weekends.mean()),
        "interval": get_interval(draw(weekdays) - draw(weekends)),
    }


def calculate_trend(daily: np.ndarray, weekdays: np.ndarray) -> dict[str, Any]:
    """Fit a line through daily averages, allowing each weekday its own level.

    The interval comes from drawing whole weeks, as neighbouring days are related.
    """
    rows = np.arange(len(daily))
    design = np.column_stack(
        [rows / TREND_DAYS, *((weekdays == day).astype(float) for day in range(1, 8))]
    )

    def fit(chosen: np.ndarray) -> float:
        return float(np.linalg.lstsq(design[chosen], daily[chosen], rcond=None)[0][0])

    weeks = np.array_split(rows, max(len(rows) // 7, 1))
    rng = np.random.default_rng(0)
    slopes = [
        fit(np.concatenate([weeks[week] for week in rng.integers(0, len(weeks), len(weeks))]))
        for _ in range(TREND_RESAMPLES)
    ]
    return {"change_per_30_days": fit(rows), "interval": get_interval(np.array(slopes))}


def calculate_seasonality(
    series: np.ndarray, hours: np.ndarray, weekdays: np.ndarray
) -> dict[str, float]:
    """Split an hourly series into trend, daily pattern, weekly pattern and remainder.

    The trend is a centred average over one week. The strength of a pattern is
    1 - var(remainder) / var(pattern + remainder), from 0 for none to 1 for perfect.
    """
    values = pd.Series(series)
    week = values.rolling(HOURS_PER_WEEK).mean()
    # Averaging two neighbouring weeks centres the result on a whole hour.
    trend = ((week + week.shift(-1)) / 2).shift(-HOURS_PER_WEEK // 2 + 1)
    detrended = values - trend
    daily = detrended.groupby(hours).transform("mean")
    weekly = detrended.groupby([weekdays, hours]).transform("mean") - daily
    remainder = detrended - daily - weekly

    def get_strength(pattern: pd.Series) -> float:
        total = (pattern + remainder).var()
        return float(max(0.0, 1 - remainder.var() / total)) if total > 0 else 0.0

    by_hour = detrended.groupby(hours).mean()
    return {
        "daily_strength": get_strength(daily),
        "weekly_strength": get_strength(weekly),
        "daily_range": float(by_hour.max() - by_hour.min()),
    }


def calculate_autocorrelation(series: np.ndarray, lag: int) -> float | None:
    """Correlate a series with itself `lag` rows later, leaving out missing pairs."""
    before, after = series[:-lag], series[lag:]
    known = np.isfinite(before) & np.isfinite(after)
    if known.sum() < 2 or before[known].std() == 0 or after[known].std() == 0:
        return None
    return float(np.corrcoef(before[known], after[known])[0, 1])


def compare_ratios(
    speeds: np.ndarray, free_flow: np.ndarray, hours: np.ndarray, weekdays: np.ndarray
) -> dict[str, Any]:
    """Describe the speed ratios, as evidence for the congestion threshold."""
    ratios = speeds / free_flow
    quiet = (hours >= LOW_TRAFFIC_START_HOUR) | (hours < LOW_TRAFFIC_END_HOUR)
    peak = (weekdays <= 5) & (
        ((hours >= 7) & (hours < 10)) | ((hours >= 15) & (hours < 19))
    )

    def known(rows: np.ndarray) -> np.ndarray:
        values = ratios[rows]
        return values[np.isfinite(values)]

    everything = ratios[np.isfinite(ratios)]
    at_night, at_peak = known(quiet), known(peak)
    edges = np.arange(0, 1.0 + RATIO_BIN / 2, RATIO_BIN)
    counts = np.histogram(at_peak, edges)[0]

    def share(values: np.ndarray, limit: float) -> float | None:
        return float((values < limit).mean()) if len(values) else None

    return {
        "thresholds": [
            {
                "ratio": limit,
                "all": share(everything, limit),
                "low_traffic_hours": share(at_night, limit),
                "weekday_peaks": share(at_peak, limit),
            }
            for limit in COMPARED_RATIOS
        ],
        "weekday_peak_distribution": [
            {"from_ratio": round(float(edge), 2), "share": float(count / len(at_peak))}
            for edge, count in zip(edges[:-1], counts, strict=True)
        ]
        if len(at_peak)
        else [],
    }


def find_patterns(
    network: pd.DataFrame, hourly_speeds: np.ndarray, daily: pd.DataFrame
) -> dict[str, Any]:
    columns = ["speed_sum_kmh", "analysed_readings", "congested_readings"]
    days = daily.groupby("local_date")[columns].sum()
    days = days[days["analysed_readings"] > 0]
    speed = (days["speed_sum_kmh"] / days["analysed_readings"]).to_numpy()
    rate = (days["congested_readings"] / days["analysed_readings"]).to_numpy()
    weekdays = pd.DatetimeIndex(days.index).day_of_week.to_numpy() + 1
    weekend = weekdays > 5
    series = (network["speed_sum_kmh"] / network["analysed_readings"]).to_numpy()

    patterns: dict[str, Any] = {
        "seasonality": calculate_seasonality(
            series, network["local_hour"].to_numpy(), network["iso_weekday"].to_numpy()
        )
        if np.isfinite(series).sum() >= MIN_SEASONALITY_WEEKS * HOURS_PER_WEEK
        else None,
        "trend": calculate_trend(speed, weekdays) if len(speed) >= 14 else None,
        "weekday_weekend": None,
        "autocorrelation": [],
    }
    if weekend.any() and not weekend.all():
        patterns["weekday_weekend"] = {
            "weekdays": int((~weekend).sum()),
            "weekend_days": int(weekend.sum()),
            "speed_kmh": compare_day_groups(speed[~weekend], speed[weekend]),
            "congestion_rate": compare_day_groups(rate[~weekend], rate[weekend]),
        }
    for lag in LAGS_HOURS:
        if len(series) <= lag:
            continue
        sensors = [
            value
            for column in hourly_speeds.T
            if (value := calculate_autocorrelation(column, lag)) is not None
        ]
        patterns["autocorrelation"].append(
            {
                "lag_hours": lag,
                "network": calculate_autocorrelation(series, lag),
                "median_sensor": float(np.median(sensors)) if sensors else None,
            }
        )
    return patterns


def analyse(readings: Readings, rules: Rules) -> Analysis:
    local = readings.index.tz_convert(TIMEZONE).tz_localize(None)
    hours = local.hour.to_numpy()
    speeds = np.where(readings.usable_target, readings.speed, np.nan)
    free_flow = calculate_free_flow(speeds, hours, rules)
    # Without a free-flow speed a reading can be neither congested nor uncongested.
    speeds[:, np.isnan(free_flow)] = np.nan
    congested = speeds < rules.congestion_ratio * free_flow

    # Local time differs from UTC by whole hours, so both share their hour boundaries.
    starts = find_starts(readings.index.floor("h"))
    hourly = build_hourly(readings, speeds, congested, starts)
    daily = build_daily(readings, speeds, congested, local)
    network = build_network_hours(readings, speeds, congested, starts, local)
    hourly_speeds = hourly["mean_speed_kmh"].to_numpy().reshape(speeds.shape[1], -1).T
    weekdays = local.day_of_week.to_numpy() + 1
    return Analysis(
        sensors=pd.DataFrame(
            {
                "sensor_id": readings.sensor_ids,
                "free_flow_kmh": np.round(free_flow * KMH_PER_MPH, 2),
            }
        ),
        hourly=hourly,
        daily=daily,
        network_hours=network,
        speed_bins=build_speed_bins(speeds, local),
        results={
            "method": {
                "congestion_ratio": rules.congestion_ratio,
                "free_flow_percentile": rules.free_flow_percentile,
                "free_flow_min_nights": rules.free_flow_min_nights,
                "low_traffic_hours": [LOW_TRAFFIC_START_HOUR, LOW_TRAFFIC_END_HOUR],
                "confidence": CONFIDENCE,
                "resamples": RESAMPLES,
            },
            "readings": {
                "total": int(speeds.size),
                "analysed": int(np.isfinite(speeds).sum()),
                "sensors_without_free_flow": int(np.isnan(free_flow).sum()),
            },
            "ratios": compare_ratios(speeds, free_flow, hours, weekdays),
            **find_patterns(network, hourly_speeds, daily),
        },
    )
