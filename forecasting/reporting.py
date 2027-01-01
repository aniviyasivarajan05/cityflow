"""Writes the evaluation report with its charts."""

from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.axes import Axes  # noqa: E402

from forecasting.config import HORIZONS_MINUTES  # noqa: E402
from forecasting.evaluation import SPEED_LIMITS  # noqa: E402
from forecasting.features import FEATURE_NAMES  # noqa: E402
from forecasting.state import write_json  # noqa: E402

LABELS = {
    "last_value": "Last value",
    "last_week": "Same time last week",
    "weekday_average": "Weekday-time average",
    "ridge": "Ridge regression",
    "random_forest": "Random Forest",
    "lightgbm": "LightGBM",
    "xgboost": "XGBoost",
    "gru": "GRU",
    "tcn": "Temporal convolution",
    "transformer": "Transformer",
}
SEGMENTS = {
    "all": "All",
    "congested": "Congested",
    "not_congested": "Not congested",
    "weekday_peak": "Weekday peak hours",
    "now_congested": "Congested at forecast time",
    "now_slowed": "Slowed at forecast time",
    "now_free": "Free flow at forecast time",
}
INK, MUTED, LINE = "#1f2a3d", "#5b677a", "#e3e7ed"
# One colour per horizon, from light to dark
HORIZON_COLORS = dict(
    zip(HORIZONS_MINUTES, ("#84b9f3", "#519ced", "#2370cd", "#0f4a96"), strict=True)
)
SELECTED, OTHER, BASELINE = "#2370cd", "#84b9f3", "#c3cad4"
MINUTES = tuple(map(str, HORIZONS_MINUTES))


def build_table(header: list[str], rows: list[list[Any]]) -> str:
    lines = [header, ["---"] * len(header), *rows]
    return "\n".join("| " + " | ".join(map(str, line)) + " |" for line in lines)


def start_chart(title: str, y_label: str, width: float = 8) -> tuple[Any, Axes]:
    figure, axes = plt.subplots(figsize=(width, 4.2), layout="constrained")
    axes.set_title(title, loc="left", color=INK, fontsize=12, fontweight="bold")
    axes.set_ylabel(y_label, color=MUTED)
    axes.grid(axis="y", color=LINE)
    axes.set_axisbelow(True)
    axes.tick_params(colors=MUTED, length=0)
    axes.spines[:].set_visible(False)
    return figure, axes


def save(figure: Any, path: Path) -> None:
    figure.savefig(path, dpi=130, facecolor="white", metadata={"Software": None})
    plt.close(figure)


def draw_models(test: dict[str, Any], selected: str, segment: str, title: str, path: Path) -> None:
    figure, axes = start_chart(title, "MAE (km/h)", 10)
    metrics = test["metrics"]
    width = 0.8 / len(metrics)
    shades = {"last_value": "#e1e5ea", "last_week": "#c3cad4", "weekday_average": "#98a2b0"}
    others = iter(("#c9b8f0", "#9d83e3", "#6f4fc7"))
    for number, (name, rows) in enumerate(metrics.items()):
        color = shades.get(name) or (SELECTED if name == selected else next(others))
        positions = [group + (number - 3) * width for group in range(len(MINUTES))]
        values = [rows[minutes][segment]["mae"] for minutes in MINUTES]
        bars = axes.bar(positions, values, width * 0.92, color=color, label=LABELS[name])
        axes.bar_label(bars, fmt="%.1f", fontsize=7, color=MUTED, padding=2)
    axes.set_xticks(range(len(MINUTES)), [f"{minutes} min" for minutes in MINUTES])
    axes.legend(ncols=4, frameon=False, fontsize=8, loc="upper left", bbox_to_anchor=(0, -0.08))
    save(figure, path)


def draw_hours(test: dict[str, Any], path: Path) -> None:
    figure, axes = start_chart("Error by hour of the day", "MAE (km/h)")
    for minutes in HORIZONS_MINUTES:
        rows = test["residuals"][str(minutes)]["hour"]
        values = [row["mae"] if row else float("nan") for row in rows]
        axes.plot(range(24), values, color=HORIZON_COLORS[minutes], lw=2, label=f"{minutes} min")
    axes.set_xlabel("Local hour of the target time", color=MUTED)
    axes.set_xticks(range(0, 24, 3), [f"{hour:02}:00" for hour in range(0, 24, 3)])
    axes.set_ylim(bottom=0)
    axes.legend(frameon=False)
    save(figure, path)


def name_ranges() -> list[str]:
    pairs = zip(SPEED_LIMITS, SPEED_LIMITS[1:], strict=False)
    names = [f"{low} to {high}" for low, high in pairs]
    names[-1] = f"Above {SPEED_LIMITS[-2]}"
    return names


def draw_bias(test: dict[str, Any], path: Path) -> None:
    figure, axes = start_chart(
        "Average error by forecast speed (forecast minus actual)", "Average error (km/h)"
    )
    names = name_ranges()
    for number, minutes in enumerate(HORIZONS_MINUTES):
        rows = test["residuals"][str(minutes)]["forecast_speed"]
        positions = [group + (number - 1.5) * 0.2 for group in range(len(names))]
        values = [row["bias"] if row else 0 for row in rows]
        axes.bar(positions, values, 0.18, color=HORIZON_COLORS[minutes], label=f"{minutes} min")
    axes.axhline(0, color=MUTED, lw=1)
    axes.set_xlabel("Forecast speed (km/h)", color=MUTED)
    axes.set_xticks(range(len(names)), names)
    axes.legend(frameon=False, ncols=4)
    save(figure, path)


def draw_coverage(test: dict[str, Any], path: Path) -> None:
    figure, axes = start_chart(
        "Share of actual speeds inside the 80% interval", "Coverage (%)", 9
    )
    segments = ("all", "congested", "weekday_peak", "now_congested", "now_slowed", "now_free")
    for number, minutes in enumerate(HORIZONS_MINUTES):
        rows = test["intervals"][str(minutes)]
        positions = [group + (number - 1.5) * 0.2 for group in range(len(segments))]
        values = [100 * rows[segment].get("coverage", 0) for segment in segments]
        axes.bar(positions, values, 0.18, color=HORIZON_COLORS[minutes], label=f"{minutes} min")
    axes.axhline(80, color=INK, lw=1, ls="--", label="Target")
    axes.set_ylim(0, 100)
    names = [SEGMENTS[segment].replace(" at forecast", "\nat forecast") for segment in segments]
    axes.set_xticks(range(len(names)), names, fontsize=8)
    axes.legend(
        frameon=False, ncols=5, fontsize=8, loc="upper left", bbox_to_anchor=(0, -0.12)
    )
    save(figure, path)


def draw_shap(explained: dict[str, Any], path: Path) -> None:
    figure, panels = plt.subplots(1, 2, figsize=(11, 5), layout="constrained")
    titles = {"all": "All conditions", "congested": "Congested periods"}
    for axes, (name, title) in zip(panels, titles.items(), strict=True):
        rows = explained[name]["ranking"][:12][::-1]
        axes.barh(
            [row["feature"].replace("_", " ") for row in rows],
            [row["importance"] for row in rows],
            color=SELECTED,
        )
        axes.set_title(title, loc="left", color=INK, fontsize=12, fontweight="bold")
        axes.set_xlabel("Average effect on the forecast (km/h)", color=MUTED)
        axes.tick_params(colors=MUTED, length=0)
        axes.grid(axis="x", color=LINE)
        axes.set_axisbelow(True)
        axes.spines[:].set_visible(False)
    save(figure, path)


def tabulate_errors(test: dict[str, Any], segment: str, metric: str, digits: int = 2) -> str:
    rows = [
        [LABELS[name], *(f"{rows[minutes][segment][metric]:.{digits}f}" for minutes in MINUTES)]
        for name, rows in test["metrics"].items()
    ]
    return build_table(["Model", *(f"{minutes} min" for minutes in MINUTES)], rows)


def tabulate_comparison(test: dict[str, Any], segment: str) -> str:
    rows = []
    for minutes in MINUTES:
        comparison = test["comparison"][minutes]
        result = comparison[segment]
        low, high = result["interval"]
        rows.append(
            [
                f"{minutes} min",
                LABELS[comparison["baseline"]],
                f"{result['improvement']:.1f}%",
                f"{low:.1f}% to {high:.1f}%",
                f"{result['days_better']} of {result['days']}",
            ]
        )
    header = ["Horizon", "Best baseline", "Lower MAE", "95% interval", "Days better"]
    return build_table(header, rows)


def tabulate_intervals(test: dict[str, Any]) -> str:
    rows = []
    for minutes in MINUTES:
        intervals = test["intervals"][minutes]
        for name, label in {"before_calibration": "All, before calibration", **SEGMENTS}.items():
            row = intervals[name]
            if row["windows"]:
                rows.append(
                    [
                        f"{minutes} min",
                        label,
                        f"{row['coverage']:.1%}",
                        f"{row['below']:.1%}",
                        f"{row['above']:.1%}",
                        f"{row['mean_width']:.1f}",
                    ]
                )
    header = ["Horizon", "Conditions", "Coverage", "Below", "Above", "Mean width (km/h)"]
    return build_table(header, rows)


def tabulate_residuals(test: dict[str, Any], group: str, names: list[str], header: str) -> str:
    rows = []
    for number, name in enumerate(names):
        found = [test["residuals"][minutes][group][number] for minutes in MINUTES]
        rows.append(
            [name, *(f"{row['bias']:+.2f} / {row['mae']:.2f}" if row else "none" for row in found)]
        )
    return build_table([header, *(f"{minutes} min" for minutes in MINUTES)], rows)


def tabulate_sensors(test: dict[str, Any]) -> str:
    rows = []
    for minutes in MINUTES:
        sensors = test["sensors"][minutes]
        levels = sensors["mae_percentiles"]
        worst = sensors["worst"][0]
        rows.append(
            [
                f"{minutes} min",
                *(f"{levels[level]:.2f}" for level in ("10", "50", "90", "100")),
                worst["sensor_id"],
                f"{sensors['beating_baseline']} of {sensors['count']}",
            ]
        )
    header = ["Horizon", "10th percentile", "Median", "90th percentile", "Highest"]
    return build_table([*header, "Highest at sensor", "Better than baseline"], rows)


def tabulate_ranking(explained: dict[str, Any]) -> str:
    columns = [explained[name]["ranking"][:10] for name in ("all", "congested")]
    rows = [
        [
            number,
            *(f"`{row['feature']}` ({row['importance']:.2f})" for row in pair),
        ]
        for number, pair in enumerate(zip(*columns, strict=True), start=1)
    ]
    return build_table(["Rank", "All conditions", "Congested periods"], rows)


def describe_audit(audit: dict[str, Any]) -> str:
    future, statistics, shuffled = (
        audit[name] for name in ("future", "statistics", "shuffled_target")
    )
    skills = [
        f"{minutes} min: {row['skill']:.1%} with real and {row['skill_shuffled']:.1%} with "
        f"shuffled targets"
        for minutes, row in shuffled["horizons"].items()
    ]

    def show(result: dict[str, Any]) -> str:
        return "Passed" if result["passed"] else "Failed"

    return build_table(
        ["Check", "Result", "Finding"],
        [
            [
                "Readings after the forecast time replaced by random values",
                show(future),
                f"{future['values_changed']} of {future['values_compared']:,} feature values "
                f"changed, at {future['times']} forecast times",
            ],
            [
                "Validation and test data replaced by random values",
                show(statistics),
                f"{statistics['values_changed']} of {statistics['values_compared']:,} "
                "historical statistics changed",
            ],
            [
                "Training targets shuffled",
                show(shuffled),
                "Lower error than the last value: " + "; ".join(skills),
            ],
        ],
    )


def render(states: dict[str, Any]) -> str:
    prepare, choice, test = states["prepare"], states["validate"], states["test"]
    explained, package = states["explain"], states["package"]
    settings = prepare["settings"]
    selected = LABELS[choice["selected"]]
    ranked = sorted(choice["average_mae"].items(), key=lambda item: item[1])
    seconds = states["training_seconds"]
    return f"""# Speed forecast evaluation

Forecasts of the speed at each sensor 15, 30, 60 and 120 minutes ahead, from historical
PEMS-BAY data of San Francisco Bay Area freeways in 2017. The results say nothing about
Thrissur. Errors are in km/h unless stated otherwise.

Data version `{prepare["data_version"]}`. The test period was evaluated on
{test["evaluated_at"][:10]}, after model selection.

## Data

{build_table(
    ["Period", "First reading (UTC)", "Last reading (UTC)", "Windows", "Share of all"],
    [
        [
            name.capitalize(),
            *prepare["periods"][name],
            f"{count:,}",
            f"{count / prepare['possible_windows'][name]:.1%}",
        ]
        for name, count in prepare["windows"].items()
    ],
)}

{prepare["sensors_forecast"]} of {prepare["sensors"]} sensors are forecast. Models were trained
on {settings["training_windows"]:,} windows drawn at random from the
{prepare["training_candidates"]:,} after the first {settings["warm_up_days"]} days, and the Random
Forest on {settings["forest_windows"]:,}. All models are scored on every validation and test
window.

## Model selection

{selected} has the lowest mean absolute error on validation data, averaged over the horizons.

{build_table(
    ["Model", "Validation MAE", "Training time (s)"],
    [
        [LABELS[name], f"{value:.3f}", f"{seconds[name]:.0f}" if name in seconds else "none"]
        for name, value in ranked
    ],
)}

## Test results

### Mean absolute error

{tabulate_errors(test, "all", "mae")}

![Error by model](mae.png)

### Mean absolute error in mph

{tabulate_errors(test, "all", "mae_mph")}

### Root mean squared error

{tabulate_errors(test, "all", "rmse")}

### Mean absolute percentage error (%)

{tabulate_errors(test, "all", "mape")}

### Congested periods

Targets below 70% of the free-flow speed,
{test["metrics"]["last_value"]["15"]["congested"]["windows"] / test["metrics"]["last_value"]["15"]["all"]["windows"]:.1%}
of the windows. They are chosen by the actual speed, which no model knows in advance.

{tabulate_errors(test, "congested", "mae")}

![Error in congested periods](mae-congested.png)

RMSE:

{tabulate_errors(test, "congested", "rmse")}

MAPE (%):

{tabulate_errors(test, "congested", "mape")}

### Weekday peak hours

07:00 to 10:00 and 15:00 to 19:00, Monday to Friday.

{tabulate_errors(test, "weekday_peak", "mae")}

RMSE:

{tabulate_errors(test, "weekday_peak", "rmse")}

MAPE (%):

{tabulate_errors(test, "weekday_peak", "mape")}

### Improvement over the best baseline

{selected} against the baseline with the lowest validation error at each horizon. The
intervals resample whole days.

{tabulate_comparison(test, "all")}

Congested periods:

{tabulate_comparison(test, "congested")}

Weekday peak hours:

{tabulate_comparison(test, "weekday_peak")}

### Sensors

Mean absolute error of {selected} by sensor. `sensor-metrics.csv` lists all of them.

{tabulate_sensors(test)}

## Prediction intervals

The target is 80%. "Below" and "Above" are the shares of actual speeds outside the interval.

{tabulate_intervals(test)}

![Interval coverage](coverage.png)

## Residuals

Average error (forecast minus actual) and mean absolute error of {selected}.

{tabulate_residuals(test, "hour", [f"{hour:02}:00" for hour in range(24)], "Local hour")}

![Error by hour](hours.png)

By forecast speed. An average error close to 0 means that forecasts of this size are right on
average.

{tabulate_residuals(test, "forecast_speed", name_ranges(), "Forecast (km/h)")}

![Average error by forecast speed](bias.png)

By actual speed. Rare low speeds are overestimated by any forecast that is right on average.

{tabulate_residuals(test, "actual_speed", name_ranges(), "Actual (km/h)")}

## Leakage checks

{describe_audit(states["audit"])}

## Explanation

SHAP values of {selected} for {explained["all"]["windows"]:,} random validation windows and
{explained["congested"]["windows"]:,} that are congested at the forecast time or a target time.
Models forecast the change from the latest speed, so the values describe effects on that
change in km/h, averaged over the horizons.

{tabulate_ranking(explained)}

![Feature importance](shap.png)

## Saved model

{package["forecasts"]:,} forecasts and interval limits at {package["times"]} test times were
repeated with the saved and reloaded model. The largest difference is
{package["difference"]:g} km/h. The model uses {len(FEATURE_NAMES)} features.

## Attribution

PEMS-BAY traffic speeds: Semin Kwak, "PEMS-BAY and METR-LA in csv", Zenodo,
doi:10.5281/zenodo.5146275, CC BY 4.0. Cleaned and aggregated by CityFlow.
"""


def write_report(states: dict[str, Any], folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    test, selected = states["test"], states["validate"]["selected"]
    draw_models(test, selected, "all", "Mean absolute error on the test period", folder / "mae.png")
    draw_models(
        test,
        selected,
        "congested",
        "Mean absolute error in congested periods",
        folder / "mae-congested.png",
    )
    draw_hours(test, folder / "hours.png")
    draw_bias(test, folder / "bias.png")
    draw_coverage(test, folder / "coverage.png")
    draw_shap(states["explain"], folder / "shap.png")
    write_json(folder / "evaluation.json", states)
    (folder / "evaluation.md").write_text(render(states), encoding="utf-8", newline="\n")
