"""Transforms: how a feature value becomes a model input (ADR 0011).

A transform is named in an input spec as `name` or `name:arg[,arg...]`:

    none            the value as it is
    dollars         minor units to dollars, rounded to cents (a float: 4150 -> 41.5)
    cap:N           at most N (an int; `cap_180` is the older spelling of `cap:180`)
    floor:N         at least N
    clip:LO,HI      at least LO and at most HI (floats)
    flag            1 when the value is above 0, else 0
    log1p           log(1 + value), for counts and money with long tails (value >= 0)
    bucket:E1,E2..  the index of the first edge the value is below (0..len(edges)): 3 with edges
                    1,5,20 is bucket 1; 20 is bucket 3
    zscore:MU,SD    (value - MU) / SD, with the mean and standard deviation the model was fitted with
    per_day:N       the value divided by N days (a 30-day count to a daily rate)

Transforms are pure, take a filled value (a model takes no missing inputs: the SDK fills them by each
version's policy, ADR 0004) and refuse what they cannot take, with the input's name in the error. A
transform the model was trained with is part of the model's contract: changing an argument changes
every score, so specs name transforms explicitly and the parsed form is part of a spec's hash.
"""

from __future__ import annotations

import bisect
import dataclasses
import math
from typing import Callable

from featurely.errors import UsageError


class TransformError(UsageError):
    """A value a transform cannot take (a missing value, a negative count for log1p, ...)."""


@dataclasses.dataclass(frozen=True)
class Transform:
    """A parsed transform: its name, its arguments and the function they make."""

    name: str
    args: tuple
    apply: Callable[[object], object] = dataclasses.field(compare=False, repr=False)

    @property
    def text(self) -> str:
        """The canonical spelling (`cap:180`, `bucket:1,5,20`), as a spec's hash records it."""
        if not self.args:
            return self.name
        return f"{self.name}:" + ",".join(_number_text(a) for a in self.args)

    def __call__(self, value, *, input_name: str = "?"):
        if value is None:
            raise TransformError(f"input {input_name}: missing value for transform {self.text} "
                                 "(the model takes filled values only; read them through the SDK)")
        if isinstance(value, bool):
            value = int(value)
        if not isinstance(value, (int, float)):
            raise TransformError(f"input {input_name}: {value!r} is not a number (transform {self.text})")
        try:
            return self.apply(value)
        except (ValueError, ZeroDivisionError, OverflowError) as exc:
            raise TransformError(f"input {input_name}: transform {self.text} of {value!r}: {exc}") from None


def _number_text(value) -> str:
    if isinstance(value, float) and value.is_integer():
        return str(int(value)) if abs(value) < 1e15 else repr(value)
    return str(value)


def _number(text: str, what: str) -> float:
    try:
        value = float(text)
    except ValueError:
        raise UsageError(f"transform {what}: {text!r} is not a number") from None
    if math.isnan(value) or math.isinf(value):
        raise UsageError(f"transform {what}: {text!r} is not a finite number")
    return value


def _integer(text: str, what: str) -> int:
    value = _number(text, what)
    if not value.is_integer():
        raise UsageError(f"transform {what}: {text!r} is not a whole number")
    return int(value)


# --- the transforms --------------------------------------------------------------------------------

def _none(args):
    return lambda v: v


def _dollars(args):
    # Two decimals as the nightly export printed them, then back to a float: 1234 -> 12.34.
    return lambda v: float(f"{v / 100:.2f}")


def _cap(args):
    (limit,) = args
    return lambda v: min(int(v), limit)


def _floor(args):
    (limit,) = args
    return lambda v: max(int(v), limit)


def _clip(args):
    low, high = args
    return lambda v: min(max(float(v), low), high)


def _flag(args):
    return lambda v: 1 if v > 0 else 0


def _log1p(args):
    def apply(v):
        if v < 0:
            raise ValueError("log1p takes values >= 0")
        return math.log1p(v)
    return apply


def _bucket(args):
    edges = list(args)
    return lambda v: bisect.bisect_right(edges, v)


def _zscore(args):
    mean, sd = args
    return lambda v: (float(v) - mean) / sd


def _per_day(args):
    (days,) = args
    return lambda v: float(v) / days


@dataclasses.dataclass(frozen=True)
class _Kind:
    make: Callable
    arity: tuple[int, int | None]          # (least, most) arguments; most None: any number
    parse: Callable[[list[str], str], tuple]
    doc: str


def _parse_none(args, what):
    return ()


def _parse_ints(args, what):
    return tuple(_integer(a, what) for a in args)


def _parse_floats(args, what):
    return tuple(_number(a, what) for a in args)


def _parse_clip(args, what):
    low, high = _parse_floats(args, what)
    if low > high:
        raise UsageError(f"transform {what}: low {low} is above high {high}")
    return (low, high)


def _parse_bucket(args, what):
    edges = _parse_floats(args, what)
    if list(edges) != sorted(set(edges)):
        raise UsageError(f"transform {what}: edges must be strictly increasing")
    return edges


def _parse_zscore(args, what):
    mean, sd = _parse_floats(args, what)
    if sd <= 0:
        raise UsageError(f"transform {what}: the standard deviation must be above 0")
    return (mean, sd)


def _parse_per_day(args, what):
    (days,) = _parse_ints(args, what)
    if days <= 0:
        raise UsageError(f"transform {what}: days must be above 0")
    return (days,)


KINDS: dict[str, _Kind] = {
    "none": _Kind(_none, (0, 0), _parse_none, "the value as it is"),
    "dollars": _Kind(_dollars, (0, 0), _parse_none, "minor units to dollars, rounded to cents"),
    "cap": _Kind(_cap, (1, 1), _parse_ints, "at most N"),
    "floor": _Kind(_floor, (1, 1), _parse_ints, "at least N"),
    "clip": _Kind(_clip, (2, 2), _parse_clip, "between LO and HI"),
    "flag": _Kind(_flag, (0, 0), _parse_none, "1 when above 0, else 0"),
    "log1p": _Kind(_log1p, (0, 0), _parse_none, "log(1 + value)"),
    "bucket": _Kind(_bucket, (1, None), _parse_bucket, "index of the first edge the value is below"),
    "zscore": _Kind(_zscore, (2, 2), _parse_zscore, "(value - MU) / SD"),
    "per_day": _Kind(_per_day, (1, 1), _parse_per_day, "divided by N days"),
}

# Spellings older specs and the nightly export's columns.yaml used.
ALIASES = {"cap_180": "cap:180"}


def parse(text: str | None) -> Transform:
    """The Transform a spec names (`None` or empty: `none`)."""
    raw = (text or "none").strip()
    raw = ALIASES.get(raw, raw)
    name, _, rest = raw.partition(":")
    name = name.strip()
    kind = KINDS.get(name)
    if kind is None:
        raise UsageError(f"unknown transform {raw!r}; transforms: {', '.join(sorted(KINDS))}")
    args = [a.strip() for a in rest.split(",")] if rest.strip() else []
    least, most = kind.arity
    if len(args) < least or (most is not None and len(args) > most):
        want = str(least) if least == most else f"{least}.." + ("" if most is None else str(most))
        raise UsageError(f"transform {raw!r} takes {want} argument(s), got {len(args)}")
    parsed = kind.parse(args, raw)
    return Transform(name, tuple(parsed), kind.make(parsed))


def describe() -> list[tuple[str, str]]:
    """(name, what it does) for every transform, for `featctl score transforms`."""
    return [(name, KINDS[name].doc) for name in sorted(KINDS)]
