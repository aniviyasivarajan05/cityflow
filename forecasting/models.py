"""Trains, tunes, stores and applies the models. There is one model per horizon.

Models learn the change from the latest speed, which every window has.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import joblib
import lightgbm as lgb
import numpy as np
import optuna
import xgboost as xgb
from sklearn.ensemble import RandomForestRegressor
from sklearn.impute import SimpleImputer
from sklearn.linear_model import Ridge
from sklearn.pipeline import Pipeline, make_pipeline
from sklearn.preprocessing import StandardScaler

from forecasting.config import HIGHEST_SPEED_KMH, HORIZONS, HORIZONS_MINUTES, Settings
from forecasting.datasets import Windows, sample
from forecasting.features import FEATURE_NAMES, FeatureBuilder, FeatureMatrix

logger = logging.getLogger(__name__)

MODELS = ("ridge", "random_forest", "lightgbm", "xgboost")
BOOSTED = ("lightgbm", "xgboost")
SUFFIXES = {"ridge": ".joblib", "random_forest": ".joblib", "lightgbm": ".txt", "xgboost": ".ubj"}
RIDGE_ALPHAS = (1.0, 100.0, 1_000.0, 10_000.0)
FOREST = {"n_estimators": 100, "min_samples_leaf": 20, "max_features": 0.33}


@dataclass
class Model:
    """A trained estimator of any library that forecasts the change in speed."""

    kind: str
    estimator: Any

    def predict(self, features: np.ndarray) -> np.ndarray:
        if self.kind == "xgboost":
            return self.estimator.inplace_predict(features)
        return self.estimator.predict(features).astype(np.float32)

    def explain(self, features: np.ndarray) -> np.ndarray:
        """Return exact SHAP values, with the expected change in the last column."""
        if self.kind == "lightgbm":
            return self.estimator.predict(features, pred_contrib=True)
        if self.kind == "xgboost":
            return self.estimator.predict(xgb.DMatrix(features), pred_contribs=True)
        raise ValueError(f"SHAP values are not available for {self.kind}")

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name("partial-" + path.name)
        if self.kind == "lightgbm":
            text = self.estimator.model_to_string()
            temporary.write_text(text, encoding="utf-8", newline="\n")
        elif self.kind == "xgboost":
            self.estimator.save_model(temporary)
        else:
            joblib.dump(self.estimator, temporary, compress=3)
        temporary.replace(path)

    @classmethod
    def load(cls, kind: str, path: Path) -> "Model":
        if kind == "lightgbm":
            return cls(kind, lgb.Booster(model_str=path.read_text(encoding="utf-8")))
        if kind == "xgboost":
            return cls(kind, xgb.Booster(model_file=path))
        return cls(kind, joblib.load(path))


def to_speed(latest: np.ndarray, change: np.ndarray) -> np.ndarray:
    return np.clip(latest + change, 0, HIGHEST_SPEED_KMH).astype(np.float32)


def build_ridge(alpha: float) -> Pipeline:
    return make_pipeline(
        SimpleImputer(keep_empty_features=True), StandardScaler(copy=False), Ridge(alpha=alpha)
    )


def fit_ridge(features: np.ndarray, change: np.ndarray, alpha: float) -> Model:
    return Model("ridge", build_ridge(alpha).fit(features, change))


def fit_forest(features: np.ndarray, change: np.ndarray, settings: Settings) -> Model:
    forest = RandomForestRegressor(**FOREST, n_jobs=settings.threads, random_state=settings.seed)
    return Model("random_forest", forest.fit(features, change))


Validation = tuple[np.ndarray, np.ndarray]


def fit_lightgbm(
    features: np.ndarray,
    change: np.ndarray,
    parameters: dict[str, Any],
    trees: int,
    settings: Settings,
    validation: Validation | None = None,
) -> Model:
    """Train a fixed number of trees, or stop early if validation data is given."""
    options = {
        **parameters,
        "num_threads": settings.threads,
        "seed": settings.seed,
        "deterministic": True,
        "force_row_wise": True,
        "bagging_freq": 1,
        "verbosity": -1,
    }
    if options["objective"] != "quantile":
        options["metric"] = "l1"
    data = lgb.Dataset(features, change, feature_name=list(FEATURE_NAMES), params=options)
    if validation is None:
        return Model("lightgbm", lgb.train(options, data, trees))
    held_out = lgb.Dataset(*validation, reference=data)
    stop = lgb.early_stopping(settings.patience, verbose=False)
    return Model("lightgbm", lgb.train(options, data, trees, [held_out], callbacks=[stop]))


def fit_xgboost(
    features: np.ndarray,
    change: np.ndarray,
    parameters: dict[str, Any],
    trees: int,
    settings: Settings,
    validation: Validation | None = None,
) -> Model:
    options = {
        **parameters,
        "nthread": settings.threads,
        "seed": settings.seed,
        "tree_method": "hist",
        "eval_metric": "mae",
    }
    data = xgb.QuantileDMatrix(features, change)
    if validation is None:
        return Model("xgboost", xgb.train(options, data, trees))
    held_out = xgb.QuantileDMatrix(*validation, ref=data)
    booster = xgb.train(
        options,
        data,
        trees,
        evals=[(held_out, "validation")],
        early_stopping_rounds=settings.patience,
        verbose_eval=False,
    )
    return Model("xgboost", booster[: booster.best_iteration + 1])


FIT = {"lightgbm": fit_lightgbm, "xgboost": fit_xgboost}


def count_trees(model: Model) -> int:
    if model.kind == "lightgbm":
        return model.estimator.best_iteration
    return model.estimator.num_boosted_rounds()


def suggest_parameters(kind: str, trial: optuna.Trial) -> dict[str, Any]:
    if kind == "lightgbm":
        return {
            "objective": trial.suggest_categorical("objective", ["regression", "regression_l1"]),
            "learning_rate": trial.suggest_float("learning_rate", 0.03, 0.2, log=True),
            "num_leaves": trial.suggest_int("num_leaves", 15, 255, log=True),
            "min_data_in_leaf": trial.suggest_int("min_data_in_leaf", 20, 500, log=True),
            "feature_fraction": trial.suggest_float("feature_fraction", 0.4, 1),
            "bagging_fraction": trial.suggest_float("bagging_fraction", 0.5, 1),
            "lambda_l2": trial.suggest_float("lambda_l2", 1e-3, 30, log=True),
        }
    return {
        "objective": trial.suggest_categorical(
            "objective", ["reg:squarederror", "reg:absoluteerror"]
        ),
        "learning_rate": trial.suggest_float("learning_rate", 0.03, 0.2, log=True),
        "max_depth": trial.suggest_int("max_depth", 4, 10),
        "min_child_weight": trial.suggest_float("min_child_weight", 5, 300, log=True),
        "colsample_bytree": trial.suggest_float("colsample_bytree", 0.4, 1),
        "subsample": trial.suggest_float("subsample", 0.5, 1),
        "reg_lambda": trial.suggest_float("reg_lambda", 1e-3, 30, log=True),
    }


class Tuner:
    """Compares parameters on blocks of the training period that follow their training data.

    The score is the mean absolute error divided by that of the latest speed, averaged over
    horizons, so that long horizons do not dominate.
    """

    def __init__(
        self,
        builder: FeatureBuilder,
        folds: list[tuple[Windows, Windows]],
        settings: Settings,
    ) -> None:
        self.settings = settings
        self.folds = []
        for number, (before, after) in enumerate(folds):
            seed = settings.seed + number
            self.folds.append(
                tuple(
                    FeatureMatrix(builder, sample(windows, count, seed), settings.chunk_windows)
                    for windows, count in (
                        (before, settings.tuning_windows),
                        (after, settings.tuning_validation_windows),
                    )
                )
            )

    def score(
        self,
        fold: int,
        fit: Callable[[np.ndarray, np.ndarray, Validation, int], Model],
    ) -> tuple[float, list[Model]]:
        before, after = self.folds[fold]
        ratios, models = [], []
        for horizon in HORIZONS:
            change = after.get_change(horizon)
            validation = (after.set_horizon(horizon), change)
            model = fit(
                before.set_horizon(horizon), before.get_change(horizon), validation, horizon
            )
            error = np.abs(model.predict(validation[0]) - change).mean()
            ratios.append(error / np.abs(change).mean())
            models.append(model)
        return float(np.mean(ratios)), models

    def tune_ridge(self) -> dict[str, Any]:
        scores = {
            alpha: float(
                np.mean(
                    [
                        self.score(fold, lambda x, y, *_: fit_ridge(x, y, alpha))[0]
                        for fold in range(len(self.folds))
                    ]
                )
            )
            for alpha in RIDGE_ALPHAS
        }
        best = min(scores, key=scores.__getitem__)
        return {"parameters": {"alpha": best}, "score": scores[best]}

    def tune_boosting(self, kind: str, storage: str, study_name: str) -> dict[str, Any]:
        """Continue the stored study until it has the planned number of trials."""
        settings = self.settings

        def evaluate(trial: optuna.Trial) -> float:
            parameters = suggest_parameters(kind, trial)
            scores, trees = [], []
            for fold in range(len(self.folds)):
                score, models = self.score(
                    fold,
                    lambda x, y, validation, _: FIT[kind](
                        x, y, parameters, settings.longest_boosting, settings, validation
                    ),
                )
                scores.append(score)
                trees.append([count_trees(model) for model in models])
                trial.report(float(np.mean(scores)), fold)
                if trial.should_prune():
                    raise optuna.TrialPruned
            trial.set_user_attr("trees", np.median(trees, axis=0).astype(int).tolist())
            return float(np.mean(scores))

        def log_trial(study: optuna.Study, trial: optuna.trial.FrozenTrial) -> None:
            logger.info(
                "%s trial %d %s, score %s, best %s",
                kind,
                trial.number + 1,
                trial.state.name.lower(),
                f"{trial.value:.4f}" if trial.value is not None else "none",
                f"{study.best_value:.4f}" if study.best_trials else "none",
            )

        optuna.logging.set_verbosity(optuna.logging.WARNING)
        study = optuna.create_study(
            study_name=study_name,
            storage=storage,
            load_if_exists=True,
            sampler=optuna.samplers.TPESampler(seed=settings.seed, n_startup_trials=6),
            pruner=optuna.pruners.MedianPruner(n_startup_trials=4),
        )
        finished = (optuna.trial.TrialState.COMPLETE, optuna.trial.TrialState.PRUNED)
        remaining = settings.trials - len(study.get_trials(states=finished))
        if remaining > 0:
            study.optimize(evaluate, n_trials=remaining, callbacks=[log_trial])
        return {
            "parameters": study.best_params,
            "trees": dict(
                zip(map(str, HORIZONS_MINUTES), study.best_trial.user_attrs["trees"], strict=True)
            ),
            "score": study.best_value,
            "trials": len(study.get_trials(states=finished)),
            "pruned": len(study.get_trials(states=(optuna.trial.TrialState.PRUNED,))),
        }

    def count_quantile_trees(
        self, horizon: int, quantile: float, parameters: dict[str, Any]
    ) -> int:
        """Find the number of trees for one quantile on the last fold."""
        before, after = self.folds[-1]
        model = fit_lightgbm(
            before.set_horizon(horizon),
            before.get_change(horizon),
            {**parameters, "objective": "quantile", "alpha": quantile},
            self.settings.longest_boosting,
            self.settings,
            (after.set_horizon(horizon), after.get_change(horizon)),
        )
        return count_trees(model)
