import numpy as np
import pytest
import torch

from deep_learning.config import KINDS
from deep_learning.networks import calculate_loss, create_network
from deep_learning.sequences import CHANNELS, STEPS, TARGET_STEPS


@pytest.fixture
def inputs():
    return torch.randn(7, len(STEPS), len(CHANNELS), generator=torch.manual_seed(0))


@pytest.mark.parametrize("kind", KINDS)
def test_networks_answer_all_horizons_with_ordered_quantiles(kind, inputs):
    forecast = create_network(kind, 8)(50 * inputs)

    assert forecast.shape == (7, 4, 3)
    assert (forecast[:, :, 0] <= forecast[:, :, 1]).all()
    assert (forecast[:, :, 1] <= forecast[:, :, 2]).all()


@pytest.mark.parametrize("kind", ["gru", "tcn"])
def test_early_horizons_do_not_depend_on_later_steps(kind, inputs):
    network = create_network(kind, 8).eval()
    changed = inputs.clone()
    changed[:, TARGET_STEPS[0] + 1 :] += 5
    before, after = network(inputs), network(changed)

    torch.testing.assert_close(before[:, 0], after[:, 0])
    assert not torch.allclose(before[:, 3], after[:, 3])


def test_convolutions_reach_the_whole_sequence(inputs):
    network = create_network("tcn", 8).eval()
    inputs.requires_grad_(True)
    network(inputs)[:, -1].sum().backward()
    assert (inputs.grad.abs().sum(dim=(0, 2)) > 0).all()


def test_loss_matches_a_worked_example():
    # The target is 2 above the forecast at all three quantiles of 0.1, 0.5 and 0.9.
    forecast = torch.zeros(1, 1, 3)
    assert calculate_loss(forecast, torch.tensor([[2.0]])).item() == pytest.approx(
        2 * (0.1 + 0.5 + 0.9) / 3
    )
    forecast = torch.tensor([[[-1.0, 1.0, 3.0]]])
    assert calculate_loss(forecast, torch.tensor([[0.0]])).item() == pytest.approx(
        (0.1 * 1 + 0.5 * 1 + 0.1 * 3) / 3
    )


def test_missing_targets_do_not_count():
    forecast = torch.randn(5, 4, 3, requires_grad=True)
    target = torch.randn(5, 4)
    target[1, 2] = target[4, 0] = float("nan")
    loss = calculate_loss(forecast, target)
    loss.backward()

    assert torch.isfinite(forecast.grad).all()
    assert (forecast.grad[1, 2] == 0).all() and (forecast.grad[4, 0] == 0).all()
    known = np.isfinite(target.numpy())
    alone = calculate_loss(
        forecast[torch.from_numpy(known)][:, None], target[torch.from_numpy(known)][:, None]
    )
    assert loss.item() == pytest.approx(alone.item())


def test_loss_without_any_target_is_zero():
    target = torch.full((2, 4), float("nan"))
    assert calculate_loss(torch.randn(2, 4, 3), target).item() == 0
