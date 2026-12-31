class SimulationError(Exception):
    """A stage cannot continue. The message is shown on the command line."""


class RunCancelledError(SimulationError):
    """The run was stopped on request."""
