"""Errors the store raises on purpose. `featctl` turns them into exit codes: 1 for a failure, 2 for a
request it cannot serve (an unknown ref, a bad argument)."""


class FeaturelyError(Exception):
    exit_code = 1


class UsageError(FeaturelyError):
    exit_code = 2


class UnknownRef(UsageError):
    def __init__(self, ref: str) -> None:
        super().__init__(f"unknown feature version {ref!r} (refs are <name>@<version>; `featctl registry list`)")
        self.ref = ref


class LandingError(FeaturelyError):
    pass
