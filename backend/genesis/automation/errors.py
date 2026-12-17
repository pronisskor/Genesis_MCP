class OperationBusyError(ValueError):
    """A deterministic app operation currently owns the requested state."""
