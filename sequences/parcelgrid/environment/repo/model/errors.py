"""Errors raised by the data model."""


class TransientStoreError(Exception):
    """The store could not take the write right now (throttling, a failed call, a fault drill).

    Nothing was written. The same call may succeed if it is made again.
    """


class ConditionFailed(Exception):
    """A conditional write found the item in a state its condition does not allow. Nothing was written."""
