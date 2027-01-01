"""Three small networks that read the same sequences and answer all horizons at once."""

import torch
from torch import nn

from deep_learning.config import QUANTILES
from deep_learning.sequences import CHANNELS, STEPS, TARGET_STEPS


class Network(nn.Module):
    """An encoder followed by one output layer per horizon.

    The outputs are the middle forecast and the distances to the limits. Distances are
    positive, so the lower limit, the forecast and the upper limit can never cross.
    """

    def __init__(self, width: int) -> None:
        super().__init__()
        self.outputs = nn.ModuleList(
            nn.Linear(width, len(QUANTILES)) for _ in TARGET_STEPS
        )

    def encode(self, inputs: torch.Tensor) -> torch.Tensor:
        raise NotImplementedError

    def forward(self, inputs: torch.Tensor) -> torch.Tensor:
        """Return window, horizon and quantile, in units of the usual change."""
        encoded = self.encode(inputs)
        result = torch.stack(
            [
                output(encoded[:, step])
                for output, step in zip(self.outputs, TARGET_STEPS, strict=True)
            ],
            dim=1,
        )
        middle = result[:, :, 1]
        below, above = (nn.functional.softplus(result[:, :, side]) for side in (0, 2))
        return torch.stack([middle - below, middle, middle + above], dim=2)


class RecurrentNetwork(Network):
    """A gated recurrent unit that reads the sequence in order of time."""

    def __init__(self, width: int) -> None:
        super().__init__(width)
        self.recurrent = nn.GRU(len(CHANNELS), width, batch_first=True)

    def encode(self, inputs: torch.Tensor) -> torch.Tensor:
        return self.recurrent(inputs)[0]


class CausalBlock(nn.Module):
    """Two convolutions that only look back, with a shortcut around them."""

    def __init__(self, width: int, dilation: int) -> None:
        super().__init__()
        self.padding = 2 * dilation
        self.first, self.second = (
            nn.Conv1d(width, width, kernel_size=3, dilation=dilation) for _ in range(2)
        )

    def forward(self, values: torch.Tensor) -> torch.Tensor:
        result = values
        for convolution in (self.first, self.second):
            padded = nn.functional.pad(result, (self.padding, 0))
            result = nn.functional.relu(convolution(padded))
        return values + result


class ConvolutionalNetwork(Network):
    """A temporal convolutional network. Its last block sees 61 steps, more than it needs."""

    def __init__(self, width: int) -> None:
        super().__init__(width)
        self.enter = nn.Conv1d(len(CHANNELS), width, kernel_size=1)
        self.blocks = nn.Sequential(
            *(CausalBlock(width, dilation) for dilation in (1, 2, 4, 8))
        )

    def encode(self, inputs: torch.Tensor) -> torch.Tensor:
        return self.blocks(self.enter(inputs.transpose(1, 2))).transpose(1, 2)


class AttentionNetwork(Network):
    """A small Transformer. Steps after the forecast time hold no readings of that time."""

    def __init__(self, width: int) -> None:
        super().__init__(width)
        self.enter = nn.Linear(len(CHANNELS), width)
        self.position = nn.Parameter(torch.randn(len(STEPS), width) * 0.02)
        layer = nn.TransformerEncoderLayer(
            width,
            nhead=4,
            dim_feedforward=2 * width,
            dropout=0,
            batch_first=True,
            norm_first=True,
        )
        self.layers = nn.TransformerEncoder(layer, num_layers=2, enable_nested_tensor=False)
        self.leave = nn.LayerNorm(width)

    def encode(self, inputs: torch.Tensor) -> torch.Tensor:
        return self.leave(self.layers(self.enter(inputs) + self.position))


NETWORKS = {
    "gru": RecurrentNetwork,
    "tcn": ConvolutionalNetwork,
    "transformer": AttentionNetwork,
}


def create_network(kind: str, width: int) -> Network:
    return NETWORKS[kind](width)


def count_parameters(network: nn.Module) -> int:
    return sum(parameter.numel() for parameter in network.parameters())


def calculate_loss(forecast: torch.Tensor, target: torch.Tensor) -> torch.Tensor:
    """Return the average quantile loss of the known targets. Missing ones are empty."""
    known = torch.isfinite(target)
    error = torch.where(known, target, 0.0)[:, :, None] - forecast
    levels = torch.tensor(QUANTILES, dtype=forecast.dtype)
    loss = torch.maximum(levels * error, (levels - 1) * error) * known[:, :, None]
    return loss.sum() / (known.sum().clamp(min=1) * len(QUANTILES))
