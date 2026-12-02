"""Errors the transaction handlers of ll-poster raise."""


class Rejected(Exception):
    """A request that is well formed but must not be posted (a business rule says no).
    It is recorded as rejected and not retried."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason
