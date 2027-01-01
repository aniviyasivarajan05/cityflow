"""Trains one network at a time and keeps a checkpoint after every epoch."""

import hashlib
import json
import logging
import math
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import torch

from deep_learning.config import DEEP_VERSION, QUANTILES, Choice, DeepSettings
from deep_learning.networks import Network, calculate_loss, count_parameters, create_network
from deep_learning.sequences import CHANNELS, Scaling, SequenceBuilder
from forecasting.config import HIGHEST_SPEED_KMH, HORIZONS
from forecasting.datasets import Windows
from forecasting.errors import ForecastingError
from forecasting.state import read_json, write_json

logger = logging.getLogger(__name__)

CHECKPOINT = "checkpoint.pt"
WEIGHTS = "model.pt"
DESCRIPTION = "model.json"
WARM_UP_STEPS = 100
# Small parts fit into the processor cache, which is faster.
FORECAST_BATCH = 1_024
LOWEST_RATE_SHARE = 0.01


@dataclass
class TrainedNetwork:
    """A network with everything it needs to turn sequences into speeds."""

    kind: str
    width: int
    network: Network
    scaling: Scaling

    def forecast(
        self, sequences: SequenceBuilder, windows: Windows, chunk: int
    ) -> np.ndarray:
        """Return km/h by window, horizon and quantile, before any calibration."""
        result = np.empty((len(windows), len(HORIZONS), len(QUANTILES)), dtype=np.float32)
        for start in range(0, len(windows), chunk):
            part = slice(start, start + chunk)
            result[part] = self.apply(*sequences.build(windows[part], self.scaling))
        return result

    def apply(self, inputs: np.ndarray, latest: np.ndarray) -> np.ndarray:
        self.network.eval()
        with torch.inference_mode():
            parts = torch.from_numpy(inputs).split(FORECAST_BATCH)
            change = torch.cat([self.network(part) for part in parts]).numpy()
        speed = latest[:, None, None] + change * self.scaling.change[:, None]
        return np.clip(speed, 0, HIGHEST_SPEED_KMH).astype(np.float32)

    def save(self, folder: Path, details: dict[str, Any]) -> None:
        """Write the weights and then their description, which completes the folder."""
        folder.mkdir(parents=True, exist_ok=True)
        (folder / DESCRIPTION).unlink(missing_ok=True)
        save_file(self.network.state_dict(), folder / WEIGHTS)
        write_json(
            folder / DESCRIPTION,
            {
                "version": DEEP_VERSION,
                "kind": self.kind,
                "width": self.width,
                "channels": list(CHANNELS),
                "scaling": self.scaling.to_dict(),
                "parameters": count_parameters(self.network),
                "bytes": (folder / WEIGHTS).stat().st_size,
                "checksum": get_checksum(folder / WEIGHTS),
                **details,
            },
        )

    @classmethod
    def load(cls, folder: Path) -> "TrainedNetwork":
        if not (folder / DESCRIPTION).exists():
            raise ForecastingError(f"There is no saved network in {folder}")
        details = read_json(folder / DESCRIPTION)
        if details["channels"] != list(CHANNELS):
            raise ForecastingError("The saved network was trained with other inputs")
        if get_checksum(folder / WEIGHTS) != details["checksum"]:
            raise ForecastingError(f"{WEIGHTS} does not match its checksum")
        network = create_network(details["kind"], details["width"])
        network.load_state_dict(torch.load(folder / WEIGHTS, weights_only=True))
        scaling = Scaling.from_dict(details["scaling"])
        return cls(details["kind"], details["width"], network, scaling)


def get_checksum(path: Path) -> str:
    with path.open("rb") as content:
        return hashlib.file_digest(content, "sha256").hexdigest()


def save_file(content: Any, path: Path) -> None:
    """Write through a temporary file, so an interruption never damages a checkpoint."""
    temporary = path.with_name("partial-" + path.name)
    torch.save(content, temporary)
    temporary.replace(path)


def build_batches(
    sequences: SequenceBuilder, windows: Windows, scaling: Scaling, size: int, order: np.ndarray
) -> Iterator[tuple[torch.Tensor, torch.Tensor]]:
    """Yield shuffled batches. One thread prepares the next one, so few are in memory."""

    def build(start: int) -> tuple[torch.Tensor, torch.Tensor]:
        part = windows[order[start : start + size]]
        inputs, _ = sequences.build(part, scaling)
        target = sequences.get_changes(part) / scaling.change
        return torch.from_numpy(inputs), torch.from_numpy(target)

    with ThreadPoolExecutor(1) as executor:
        upcoming = None
        for start in range(0, len(windows), size):
            batch = upcoming.result() if upcoming else build(start)
            following = start + size
            upcoming = executor.submit(build, following) if following < len(windows) else None
            yield batch


def get_rate_share(step: int, steps: int) -> float:
    """Raise the learning rate briefly, then lower it along a cosine curve."""
    warm_up = min(1, (step + 1) / WARM_UP_STEPS)
    curve = (1 + math.cos(math.pi * step / steps)) / 2
    return warm_up * max(curve, LOWEST_RATE_SHARE)


def measure_error(
    model: TrainedNetwork, sequences: SequenceBuilder, windows: Windows, chunk: int
) -> float:
    """Return the mean absolute error, averaged over the horizons, in km/h."""
    rows = windows.rows[:, None] + np.array(HORIZONS)
    actual = sequences.builder.panel.speed[rows, windows.columns[:, None]]
    forecast = model.forecast(sequences, windows, chunk)[:, :, 1]
    return float(np.nanmean(np.abs(forecast - actual), axis=0, dtype=np.float64).mean())


def train(
    kind: str,
    choice: Choice,
    seed: int,
    epochs: int,
    sequences: SequenceBuilder,
    training: Windows,
    check: Windows,
    scaling: Scaling,
    settings: DeepSettings,
    folder: Path,
) -> dict[str, Any]:
    """Train until the validation error stops falling, and save the best epoch.

    The order of the windows depends only on the seed and the epoch. A run
    that continues from a checkpoint therefore ends with the same weights as one without
    an interruption.
    """
    if (folder / DESCRIPTION).exists():
        return read_json(folder / DESCRIPTION)
    folder.mkdir(parents=True, exist_ok=True)
    torch.set_num_threads(settings.threads)
    torch.manual_seed(seed)
    network = create_network(kind, choice.width)
    optimizer = torch.optim.AdamW(
        network.parameters(), lr=choice.learning_rate, weight_decay=settings.weight_decay
    )
    batches = math.ceil(len(training) / settings.batch)
    model = TrainedNetwork(kind, choice.width, network, scaling)
    history: list[dict[str, float]] = []
    best: dict[str, torch.Tensor] = {}
    lowest, best_epoch = float("inf"), 0

    if (folder / CHECKPOINT).exists():
        stored = torch.load(folder / CHECKPOINT, weights_only=True)
        network.load_state_dict(stored["network"])
        optimizer.load_state_dict(stored["optimizer"])
        history, best = json.loads(stored["history"]), stored["best"]
        lowest, best_epoch = stored["lowest"], stored["best_epoch"]
        logger.info("%s continues after epoch %d", folder.name, len(history))

    while len(history) < epochs and len(history) - best_epoch < settings.patience:
        epoch = len(history) + 1
        start = time.perf_counter()
        order = np.random.default_rng([seed, epoch]).permutation(len(training))
        network.train()
        total = 0.0
        steps = build_batches(sequences, training, scaling, settings.batch, order)
        for step, (inputs, target) in enumerate(steps, start=len(history) * batches):
            rate = choice.learning_rate * get_rate_share(step, epochs * batches)
            optimizer.param_groups[0]["lr"] = rate
            optimizer.zero_grad(set_to_none=True)
            loss = calculate_loss(network(inputs), target)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(
                network.parameters(), settings.longest_gradient, error_if_nonfinite=True
            )
            optimizer.step()
            total += loss.item() * len(inputs)
        error = measure_error(model, sequences, check, settings.chunk)
        if error < lowest:
            lowest, best_epoch = error, epoch
            best = {name: value.clone() for name, value in network.state_dict().items()}
        history.append(
            {
                "epoch": epoch,
                "loss": total / len(training),
                "validation_mae": error,
                "last_learning_rate": rate,
                "seconds": round(time.perf_counter() - start, 1),
            }
        )
        save_file(
            {
                "network": network.state_dict(),
                "optimizer": optimizer.state_dict(),
                "history": json.dumps(history),
                "best": best,
                "lowest": lowest,
                "best_epoch": best_epoch,
            },
            folder / CHECKPOINT,
        )
        logger.info(
            "%s epoch %d: loss %.4f, validation MAE %.4f km/h, %.0f s",
            folder.name,
            epoch,
            history[-1]["loss"],
            error,
            history[-1]["seconds"],
        )

    network.load_state_dict(best)
    model.save(
        folder,
        {
            "seed": seed,
            "learning_rate": choice.learning_rate,
            "training_windows": len(training),
            "validation_mae": lowest,
            "best_epoch": best_epoch,
            "epochs": history,
            "seconds": round(sum(row["seconds"] for row in history), 1),
        },
    )
    return read_json(folder / DESCRIPTION)
