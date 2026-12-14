"""Input specs: what a model is given, and from where (ADR 0011).

An input spec is `models/specs/<name>.yaml`. It names a source, the population of rows and, for each
model input, where its value comes from and how it is transformed:

    name: basket_propensity
    description: ...
    owner: growth-ml
    source: sdk                         # sdk: feature versions through the serving SDK
    entity: customer
    population:
      views: [customer_core]            # the entities with values in these views (FeatureClient.entities)
      exclude_kinds: [test]             # id kinds (registry/entities.yaml) never scored
      accounts: false                   # true: one row per account, profiles folded (below)
    inputs:
      - name: avg_basket_usd            # the model's name for the input
        ref: customer_avg_basket_30d@1  # a published, online version (C2)
        transform: dollars              # featurely.scoring.transforms
        fold: owner                     # with accounts: true, how the account's profiles add up

`accounts: true` makes a row per account under its owner's id: every profile of the population is
placed on the account it is on by featurely.entities (the accounts as known at the house clock, not
the owner a member id names, ADR 0012), the values of the owner and of the member profiles on the
plan are read, and each input is folded by its rule (`entities.fold`: sum, owner, max, min, any; no
default). An account whose only profiles in the population are members still has a row.

`source: csv` reads a file a job wrote under $FEATURELY_HOME instead, one row per line, keyed by
`id_column`; each input names a `column` and its `type` (int or float). `path` is a template with
`{date:...}`, the scoring day:

    source: csv
    path: reports/some_job/{date:%Y%m%d}.csv
    id_column: customer_id
    inputs:
      - {name: refunds_90d, column: refunds_90d, type: int}

A spec is checked against the registry when it is loaded (refs exist, are served online and belong
to the spec's entity; views exist; rules and transforms parse) and against the reading consumer's
declaration when a job runs (every ref the spec reads is declared for the job's consumer in
registry/consumers.yaml, as H2-consumer-refs asks of consumers' code). `hash` is the sha256 of the
spec's canonical form: a job's manifest records it, so two nights' scores can be told apart by what
their model was given.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import string
from pathlib import Path

import yaml

from featurely import registry as registry_module
from featurely.entities.fold import RULES as FOLD_RULES
from featurely.errors import UsageError
from featurely.scoring import transforms as transforms_module

SPECS_DIR = Path("models") / "specs"
SOURCES = ("sdk", "csv")
CSV_TYPES = {"int": int, "float": float}


class SpecError(UsageError):
    """A spec that cannot be used: the message names the spec and what is wrong."""


@dataclasses.dataclass(frozen=True)
class Input:
    name: str
    transform: transforms_module.Transform
    ref: str | None = None          # source sdk
    fold: str | None = None         # source sdk, population.accounts
    column: str | None = None       # source csv
    type: str | None = None         # source csv

    def canonical(self) -> dict:
        out = {"name": self.name, "transform": self.transform.text}
        for key in ("ref", "fold", "column", "type"):
            if getattr(self, key) is not None:
                out[key] = getattr(self, key)
        return out


@dataclasses.dataclass(frozen=True)
class Population:
    views: tuple[str, ...] = ()
    exclude_kinds: tuple[str, ...] = ("test",)
    accounts: bool = False


@dataclasses.dataclass(frozen=True)
class InputSpec:
    name: str
    source: str
    entity: str
    inputs: tuple[Input, ...]
    population: Population = Population()
    description: str = ""
    owner: str = ""
    path: str | None = None
    id_column: str | None = None
    where: str = ""

    @property
    def refs(self) -> list[str]:
        """The feature versions the spec reads, in input order, each once."""
        out: list[str] = []
        for item in self.inputs:
            if item.ref and item.ref not in out:
                out.append(item.ref)
        return out

    @property
    def names(self) -> list[str]:
        return [i.name for i in self.inputs]

    def input(self, name: str) -> Input:
        for item in self.inputs:
            if item.name == name:
                return item
        raise SpecError(f"spec {self.name}: no input {name!r}")

    def canonical(self) -> dict:
        out = {"name": self.name, "source": self.source, "entity": self.entity,
               "inputs": [i.canonical() for i in self.inputs]}
        if self.source == "sdk":
            out["population"] = {"views": list(self.population.views),
                                 "exclude_kinds": sorted(self.population.exclude_kinds),
                                 "accounts": self.population.accounts}
        else:
            out["path"], out["id_column"] = self.path, self.id_column
        return out

    @property
    def hash(self) -> str:
        text = json.dumps(self.canonical(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(text.encode("utf-8")).hexdigest()

    def file_for(self, home: Path, day) -> Path:
        """The csv source's file for the scoring day `day` (a date)."""
        if self.source != "csv":
            raise SpecError(f"spec {self.name}: source {self.source} reads no file")
        return Path(home) / self.path.format(date=day)


# --- loading -----------------------------------------------------------------------------------------

def path_of(repo: Path, name: str) -> Path:
    return Path(repo) / SPECS_DIR / f"{name}.yaml"


def names(repo: Path) -> list[str]:
    """Every spec in the repository, by name."""
    top = Path(repo) / SPECS_DIR
    return sorted(p.stem for p in top.glob("*.yaml")) if top.is_dir() else []


def load(repo: Path, name: str, reg: registry_module.Registry | None = None) -> InputSpec:
    """The spec `name`, parsed and checked against the registry."""
    path = path_of(repo, name)
    if not path.is_file():
        known = ", ".join(names(repo)) or "none"
        raise SpecError(f"no input spec {name!r} ({path.relative_to(repo).as_posix()}); specs: {known}")
    with open(path, encoding="utf-8") as handle:
        data = yaml.safe_load(handle) or {}
    where = path.relative_to(repo).as_posix()
    spec = parse(data, where=where)
    if spec.name != name:
        raise SpecError(f"{where}: name {spec.name!r} differs from the file's name {name!r}")
    check(spec, reg or registry_module.load(repo))
    return spec


def parse(data: dict, where: str = "<spec>") -> InputSpec:
    """An InputSpec from its YAML form; structure only (check() checks it against the registry)."""
    if not isinstance(data, dict):
        raise SpecError(f"{where}: a spec is a mapping")
    name = str(data.get("name") or "").strip()
    if not name:
        raise SpecError(f"{where}: no name")
    source = str(data.get("source") or "")
    if source not in SOURCES:
        raise SpecError(f"{where}: source {source!r} is not one of {', '.join(SOURCES)}")
    raw_inputs = data.get("inputs") or []
    if not isinstance(raw_inputs, list) or not raw_inputs:
        raise SpecError(f"{where}: no inputs")
    population = _population(data.get("population") or {}, source, where)
    inputs, seen = [], set()
    for n, item in enumerate(raw_inputs):
        if not isinstance(item, dict) or not item.get("name"):
            raise SpecError(f"{where}: input {n + 1} has no name")
        input_name = str(item["name"])
        if input_name in seen:
            raise SpecError(f"{where}: input {input_name} is named twice")
        seen.add(input_name)
        try:
            transform = transforms_module.parse(item.get("transform"))
        except UsageError as exc:
            raise SpecError(f"{where}: input {input_name}: {exc}") from None
        if source == "sdk":
            inputs.append(_sdk_input(item, input_name, transform, population, where))
        else:
            inputs.append(_csv_input(item, input_name, transform, where))
    path = id_column = None
    if source == "csv":
        path = str(data.get("path") or "")
        id_column = str(data.get("id_column") or "")
        if not path or not id_column:
            raise SpecError(f"{where}: a csv source needs path and id_column")
        _check_template(path, where)
    return InputSpec(name=name, source=source, entity=str(data.get("entity") or "customer"),
                     inputs=tuple(inputs), population=population,
                     description=" ".join(str(data.get("description") or "").split()),
                     owner=str(data.get("owner") or ""), path=path, id_column=id_column, where=where)


def _population(raw: dict, source: str, where: str) -> Population:
    if source == "csv":
        if raw:
            raise SpecError(f"{where}: a csv source's rows are the file's; it takes no population")
        return Population(views=(), exclude_kinds=(), accounts=False)
    views = raw.get("views") or []
    if not isinstance(views, list) or not views:
        raise SpecError(f"{where}: population.views names no view")
    exclude = raw.get("exclude_kinds", ["test"])
    if not isinstance(exclude, list):
        raise SpecError(f"{where}: population.exclude_kinds is a list of id kinds")
    accounts = raw.get("accounts", False)
    if not isinstance(accounts, bool):
        raise SpecError(f"{where}: population.accounts is true or false")
    return Population(views=tuple(str(v) for v in views), exclude_kinds=tuple(str(k) for k in exclude),
                      accounts=accounts)


def _sdk_input(item: dict, name: str, transform, population: Population, where: str) -> Input:
    ref = item.get("ref")
    if not ref:
        raise SpecError(f"{where}: input {name} names no ref")
    try:
        registry_module.parse_ref(str(ref))
    except UsageError as exc:
        raise SpecError(f"{where}: input {name}: {exc}") from None
    fold = item.get("fold")
    if population.accounts:
        if fold not in FOLD_RULES:
            raise SpecError(f"{where}: input {name}: population.accounts needs a fold rule "
                            f"({', '.join(FOLD_RULES)}), got {fold!r}")
    elif fold is not None:
        raise SpecError(f"{where}: input {name}: a fold rule without population.accounts folds nothing")
    if "column" in item:
        raise SpecError(f"{where}: input {name}: column is for a csv source")
    return Input(name=name, transform=transform, ref=str(ref), fold=fold)


def _csv_input(item: dict, name: str, transform, where: str) -> Input:
    column = item.get("column") or name
    kind = item.get("type")
    if kind not in CSV_TYPES:
        raise SpecError(f"{where}: input {name}: type must be one of {', '.join(CSV_TYPES)}, got {kind!r}")
    if "ref" in item or "fold" in item:
        raise SpecError(f"{where}: input {name}: ref and fold are for an sdk source")
    return Input(name=name, transform=transform, column=str(column), type=str(kind))


def _check_template(path: str, where: str) -> None:
    for _, field, spec, _ in string.Formatter().parse(path):
        if field is not None and field != "date":
            raise SpecError(f"{where}: path names {{{field}}}; only {{date}} (the scoring day) is known")
    if path.startswith("/") or ".." in Path(path).parts:
        raise SpecError(f"{where}: path is relative to FEATURELY_HOME and stays inside it")


# --- checks against the registry ----------------------------------------------------------------------

def check(spec: InputSpec, reg: registry_module.Registry) -> None:
    """Refs exist, are served online, are of the spec's entity; views exist and are of the entity."""
    if spec.entity not in reg.entities:
        raise SpecError(f"{spec.where}: unknown entity {spec.entity!r}")
    for view in spec.population.views:
        meta = reg.views.get(view)
        if meta is None:
            raise SpecError(f"{spec.where}: unknown view {view!r}")
        if meta.get("entity") != spec.entity:
            raise SpecError(f"{spec.where}: view {view} is of entity {meta.get('entity')}, not {spec.entity}")
    kinds = set((reg.entities[spec.entity].get("id_kinds") or {}))
    unknown = [k for k in spec.population.exclude_kinds if k not in kinds]
    if unknown:
        raise SpecError(f"{spec.where}: unknown id kind(s) {unknown} for {spec.entity}")
    for item in spec.inputs:
        if item.ref is None:
            continue
        version = reg.version(item.ref)
        if not (version.online and version.served):
            raise SpecError(f"{spec.where}: input {item.name}: {item.ref} is not served online")
        if version.entity != spec.entity:
            raise SpecError(f"{spec.where}: input {item.name}: {item.ref} is a {version.entity} feature")
        if version.policy == "null":
            raise SpecError(f"{spec.where}: input {item.name}: {item.ref}'s policy is null, so it can be missing; "
                            "a model takes filled values only (read a version with a zero or constant policy)")


def undeclared(spec: InputSpec, consumer: str, reg: registry_module.Registry) -> list[str]:
    """The refs `spec` reads that `consumer` does not declare in registry/consumers.yaml."""
    if consumer not in reg.consumers:
        raise SpecError(f"consumer {consumer!r} is not declared in registry/consumers.yaml")
    declared = set((reg.consumers[consumer] or {}).get("reads") or [])
    return [ref for ref in spec.refs if ref not in declared]


def check_declared(spec: InputSpec, consumer: str, reg: registry_module.Registry) -> None:
    missing = undeclared(spec, consumer, reg)
    if missing:
        raise SpecError(f"spec {spec.name} reads {', '.join(missing)}, not declared for {consumer} in "
                        "registry/consumers.yaml (docs/consumers.md)")
