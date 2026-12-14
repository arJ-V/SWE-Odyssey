"""Check `drift`: the values the store serves against what a model was trained on (ADR 0009, 0010).

The reference of a version is its column (`<name>__v<k>`) in the latest saved dataset that holds it
(`featurely.datasets.store`, by `saved_at`): the training set the newest model reading it was built
from, as saved. `featctl monitor drift REF --dataset NAME` picks another. A dataset whose file is no
longer in `$FEATURELY_HOME/train/` cannot be a reference; the check says so and measures nothing.

The served values are read through the SDK at the moment measured (`FeatureClient(cfg, now=t)`),
as consumers get them, for a sample of the entities the store serves anything for: every view of
the version's entity, not only the version's own (a sparse version's view holds only the entities
with a value, and a training set's labels are not chosen by what the store holds).
`settings.drift.sample` entities are drawn with a seed from the date and the ref, as parity draws
its sample; their values are read unfilled and then filled by the version's policy
(`featurely.policy`), as a training set fills its cells (ADR 0004).

PSI (population stability index) compares the two distributions over bins made from the reference:
equal-frequency bins (`settings.drift.bins`) for a numeric column with more distinct values than
bins, one bin per value otherwise, plus a bin for values the policy left missing. Each share is
floored at `EPSILON` so that an empty bin counts without dividing by zero:

    PSI = sum over bins of (served - reference) * ln(served / reference)

Under 0.1 is usually noise, 0.1-0.25 a shift worth a look, over 0.25 a different population. A
training set's rows are the customers Growth labelled, the view is every customer the store serves:
the two are not the same population, which is why the rule over PSI asks for several nights in a row.
`served_missing_rate` is the share of the sample served no value before the policy filled it.
"""

from __future__ import annotations

import bisect
import dataclasses
import math
import random

from featurely import policy
from featurely.datasets import store as datasets
from featurely.monitor import metrics
from featurely.monitor.context import Context
from featurely.offline import db

CHECK = "drift"
EPSILON = 1e-4
MISSING = "(missing)"
OTHER = "(other)"


# --- bins and the index ------------------------------------------------------------------------------

@dataclasses.dataclass(frozen=True)
class Binning:
    """Numeric edges (a value v goes to the first bin whose edge is >= v, the last bin past them), or
    categories (a value not among them goes to OTHER). Missing values have a bin of their own."""

    edges: tuple[float, ...] = ()
    categories: tuple = ()

    @property
    def numeric(self) -> bool:
        return not self.categories

    def labels(self) -> list[str]:
        if self.numeric:
            out = [f"<= {e:g}" for e in self.edges] + [f"> {self.edges[-1]:g}" if self.edges else "all"]
        else:
            out = [repr(c) for c in self.categories] + [OTHER]
        return out + [MISSING]

    def index(self, value) -> int:
        size = len(self.labels())
        if value is None:
            return size - 1
        if self.numeric:
            return bisect.bisect_left(self.edges, float(value))
        try:
            return self.categories.index(value)
        except ValueError:
            return size - 2


def _scalar(value):
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, float) and math.isnan(value):
        return None
    return value


def binning(reference: list, bins: int) -> Binning | None:
    """Bins made from the reference's values; None when it has no value at all."""
    present = [v for v in (_scalar(x) for x in reference) if v is not None]
    if not present:
        return None
    distinct = set(present)
    if any(isinstance(v, str) for v in present) or len(distinct) <= bins:
        return Binning(categories=tuple(sorted(distinct, key=lambda v: (isinstance(v, str), v))))
    ordered = sorted(float(v) for v in present)
    edges: list[float] = []
    for k in range(1, bins):
        edge = ordered[min(len(ordered) - 1, (k * len(ordered)) // bins)]
        if not edges or edge > edges[-1]:
            edges.append(edge)
    if edges and edges[-1] >= ordered[-1]:
        edges.pop()
    return Binning(edges=tuple(edges))


def shares(values: list, bins: Binning) -> list[float]:
    counts = [0] * len(bins.labels())
    for value in values:
        counts[bins.index(_scalar(value))] += 1
    total = sum(counts)
    return [c / total for c in counts] if total else [0.0] * len(counts)


def psi(reference: list[float], served: list[float]) -> float:
    total = 0.0
    for r, s in zip(reference, served):
        r, s = max(r, EPSILON), max(s, EPSILON)
        total += (s - r) * math.log(s / r)
    return total


@dataclasses.dataclass
class Comparison:
    ref: str
    dataset: str | None
    reference_rows: int
    served_rows: int
    bins: Binning | None
    reference_shares: list[float]
    served_shares: list[float]
    served_missing: int
    note: str = ""

    @property
    def value(self) -> float | None:
        if self.bins is None or self.note:
            return None
        return round(psi(self.reference_shares, self.served_shares), 6)

    def table(self) -> list[str]:
        if self.bins is None or not self.reference_shares:
            return []
        out = [f"  {'bin':24} {'reference':>10} {'served':>10}"]
        for label, r, s in zip(self.bins.labels(), self.reference_shares, self.served_shares):
            if r or s:
                out.append(f"  {label:24} {r:10.4f} {s:10.4f}")
        return out


# --- the reference -----------------------------------------------------------------------------------

def reference_dataset(cfg, ref: str, name: str | None = None):
    """(the saved dataset to compare `ref` with, why there is none): `name`, or the latest saved
    dataset that holds `ref`."""
    specs = datasets.all_specs(cfg)
    if name:
        chosen = [s for s in specs if s.name == name]
        if not chosen:
            return None, f"no saved dataset {name!r}"
        if ref not in chosen[0].refs:
            return None, f"dataset {name} does not hold {ref}"
        return chosen[0], ""
    holding = [s for s in specs if ref in s.refs]
    if not holding:
        return None, "no saved dataset holds it"
    return max(holding, key=lambda s: (s.saved_at, s.name)), ""


def _quoted(path) -> str:
    return "'" + str(path).replace("'", "''") + "'"


def read_column(cfg, dataset, column: str) -> list:
    """The column's cells in the dataset's file, in row order (FileNotFoundError when it is gone)."""
    path = cfg.train_dir / f"{dataset.name}.{dataset.format}"
    if not path.is_file():
        raise FileNotFoundError(path)
    reader = "read_parquet" if dataset.format == "parquet" else "read_csv_auto"
    quoted = '"' + column.replace('"', '""') + '"'
    con = db.connect(cfg, database=":memory:")
    try:
        return [row[0] for row in con.execute(f"SELECT {quoted} FROM {reader}({_quoted(path)})").fetchall()]
    finally:
        con.close()


# --- served values -----------------------------------------------------------------------------------

def sample(population: list[str], size: int, at, ref: str) -> list[str]:
    if size >= len(population):
        return list(population)
    return sorted(random.Random(f"{at.date().isoformat()}:{ref}:drift").sample(population, size))


def population(ctx: Context, version) -> list[str]:
    """Every entity of the version's entity kind with keys in any of its views."""
    found: set[str] = set()
    for view, item in sorted(ctx.registry.views.items()):
        if (item or {}).get("entity") == version.entity:
            found.update(ctx.sdk().entities(view))
    return sorted(found)


def served(ctx: Context, version, chosen: list[str]) -> tuple[list, int]:
    """(filled values, how many were missing before the policy filled them) for `chosen`."""
    raw = ctx.sdk().get(chosen, [version.ref], fill=False) if chosen else {}
    values, missing = [], 0
    for entity in chosen:
        value = raw[entity][version.ref]
        if value is None:
            missing += 1
        values.append(policy.fill(version, value))
    return values, missing


def compare(ctx: Context, version, dataset_name: str | None = None) -> Comparison:
    ref = version.ref
    dataset, why = reference_dataset(ctx.cfg, ref, dataset_name)
    out = Comparison(ref, None, 0, 0, None, [], [], 0)
    if dataset is None:
        out.note = why
        return out
    out.dataset = dataset.name
    try:
        reference = read_column(ctx.cfg, dataset, version.column)
    except FileNotFoundError:
        out.note = f"dataset {dataset.name}: its file is not in {ctx.cfg.train_dir}"
        return out
    out.reference_rows = len(reference)
    out.bins = binning(reference, ctx.spec.drift("bins"))
    chosen = sample(population(ctx, version), ctx.spec.drift("sample"), ctx.at, ref)
    values, out.served_missing = served(ctx, version, chosen)
    out.served_rows = len(values)
    minimum = ctx.spec.drift("min_rows")
    if out.bins is None:
        out.note = f"dataset {dataset.name} has no value of {version.column}"
        return out
    if len(reference) < minimum or len(values) < minimum:
        out.note = (f"too few rows to compare ({len(reference)} in {dataset.name}, {len(values)} served; "
                    f"settings.drift.min_rows {minimum})")
    out.reference_shares = shares(reference, out.bins)
    out.served_shares = shares(values, out.bins)
    return out


def measure(ctx: Context) -> list[metrics.Measurement]:
    out: list[metrics.Measurement] = []
    for version in ctx.versions():
        comparison = compare(ctx, version, ctx.options.get("dataset"))
        note = comparison.note or f"against {comparison.dataset}"
        out.append(metrics.Measurement(CHECK, "psi", version.ref, comparison.value, note))
        if comparison.served_rows:
            out.append(metrics.Measurement(CHECK, "served_missing_rate", version.ref,
                                           round(comparison.served_missing / comparison.served_rows, 6)))
        else:
            out.append(metrics.missing(CHECK, "served_missing_rate", version.ref,
                                       comparison.note or "no entity in the view"))
    return out
