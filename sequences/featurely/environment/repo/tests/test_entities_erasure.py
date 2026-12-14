"""Erasure (ADR 0012) on a fixture store: a landing area, an offline store with two runs, an online
store and the nightly files, for fixture customers d_NNNN, a member profile and ids holding glob
characters. The online store is an in-process double of the few Redis commands erasure uses, with
Redis' own glob rules for SCAN MATCH (backslash escapes, [classes], ?, *)."""

import datetime as dt
import importlib.util
import json
from pathlib import Path

import pytest

from featurely import clock, config, registry
from featurely.entities import erasure
from featurely.entities.erasure import landing as erase_landing, log, online
from featurely.offline import db, ingest, runs
from featurely.online import codec, keys

REPO = Path(__file__).resolve().parents[1]
DAY = 86_400_000
T0 = clock.to_ms(dt.datetime(2026, 2, 1, tzinfo=dt.timezone.utc))
OWNER, MEMBER, OTHER = "d_0001", "d_0001:2", "d_0002"
STAR, BRACKET, LOOKALIKE = "d_0003*", "d_0003[1]", "d_00031"
EVERYONE = (OWNER, MEMBER, OTHER, STAR, BRACKET, LOOKALIKE)


# --- an online store double -----------------------------------------------------------------------

def redis_glob(pattern: str, text: str) -> bool:
    """Redis' stringmatchlen: * ? [abc] [^abc] [a-z], and \\ escaping the next character."""
    def match(p: int, s: int) -> bool:
        while p < len(pattern):
            c = pattern[p]
            if c == "*":
                while p + 1 < len(pattern) and pattern[p + 1] == "*":
                    p += 1
                return p + 1 == len(pattern) or any(match(p + 1, k) for k in range(s, len(text) + 1))
            if s >= len(text):
                return False
            if c == "?":
                p, s = p + 1, s + 1
                continue
            if c == "[":
                p += 1
                negate = p < len(pattern) and pattern[p] == "^"
                p += negate
                hit = False
                while p < len(pattern) and pattern[p] != "]":
                    if pattern[p] == "\\" and p + 1 < len(pattern):
                        p += 1
                        hit |= pattern[p] == text[s]
                    elif p + 2 < len(pattern) and pattern[p + 1] == "-" and pattern[p + 2] != "]":
                        lo, hi = sorted((pattern[p], pattern[p + 2]))
                        hit |= lo <= text[s] <= hi
                        p += 2
                    else:
                        hit |= pattern[p] == text[s]
                    p += 1
                if hit == negate:
                    return False
                p, s = p + 1, s + 1
                continue
            if c == "\\" and p + 1 < len(pattern):
                p += 1
                c = pattern[p]
            if c != text[s]:
                return False
            p, s = p + 1, s + 1
        return s == len(text)
    return match(0, 0)


def _b(value) -> bytes:
    return value if isinstance(value, bytes) else str(value).encode()


class FakeRedis:
    def __init__(self) -> None:
        self.data: dict[bytes, object] = {}
        self.unlinked: list[bytes] = []

    def hset(self, key, field=None, value=None, mapping=None):
        target = self.data.setdefault(_b(key), {})
        for f, v in ({field: value} if mapping is None else mapping).items():
            target[_b(f)] = _b(v)

    def set(self, key, value):
        self.data[_b(key)] = _b(value)

    def get(self, key):
        value = self.data.get(_b(key))
        return value if isinstance(value, bytes) else None

    def exists(self, *names) -> int:
        return sum(_b(n) in self.data for n in names)

    def scan_iter(self, match=None, count=None):
        for key in sorted(self.data):
            if match is None or redis_glob(match, key.decode("utf-8", "surrogateescape")):
                yield key

    def unlink(self, *names) -> int:
        gone = [_b(n) for n in names if _b(n) in self.data]
        for name in gone:
            del self.data[name]
        self.unlinked += gone
        return len(gone)

    def text_keys(self) -> list[str]:
        return sorted(k.decode() for k in self.data)


def test_redis_glob_double():
    assert redis_glob("fl:*", "fl:x") and not redis_glob("fl:*", "fx:x")
    assert redis_glob("a[1]b", "a1b") and not redis_glob("a[1]b", "a[1]b")
    assert redis_glob("a\\[1\\]b", "a[1]b") and not redis_glob("a\\[1\\]b", "a1b")
    assert redis_glob("a\\*", "a*") and not redis_glob("a\\*", "ab")
    assert redis_glob("a[^x]c", "abc") and redis_glob("a[a-c]", "ab") and redis_glob("a?c", "abc")


def test_glob_escape_and_patterns():
    assert online.glob_escape("d_0003[1]") == "d_0003\\[1\\]"
    assert online.glob_escape("a*b?c\\") == "a\\*b\\?c\\\\"
    for view in ("customer_core", "customer_refunds"):
        for entity_id, other in ((BRACKET, LOOKALIKE), (STAR, "d_0003x")):
            found = [p for p in online.patterns(view, entity_id) if redis_glob(p, keys.online_key(view, entity_id))
                     or redis_glob(p, keys.bucket_key(view, entity_id))]
            assert found, (view, entity_id)
            assert not any(redis_glob(p, keys.online_key(view, other)) for p in online.patterns(view, entity_id))


# --- the fixture store --------------------------------------------------------------------------------

def _land(root, source, batch_id, seq, landed_ms, events):
    (root / source / "batches").mkdir(parents=True, exist_ok=True)
    (root / source / "batches" / f"{batch_id}.jsonl").write_text(
        "".join(json.dumps(e, sort_keys=True) + "\n" for e in events), encoding="utf-8")
    with open(root / source / "manifest.jsonl", "a", encoding="utf-8") as handle:
        line = {"seq": seq, "batch_id": batch_id, "landed_at": landed_ms, "events": len(events)}
        handle.write(json.dumps(line) + "\n")


def _events():
    orders, sessions, refunds = [], [], []
    for n, customer in enumerate(EVERYONE):
        for k in range(3):
            when = T0 + (2 + 3 * k) * DAY + n * 3_600_000
            orders.append({"event_id": f"e{100 + 10 * n + k:012x}", "type": "order_placed",
                           "order_id": f"o_{100 * n + k:07d}", "customer_id": customer, "zone_id": "z_mill_01",
                           "time_ms": when, "amount_minor": 1000 + n})
            sessions.append({"event_id": f"e{900 + 10 * n + k:012x}", "type": "session_started",
                             "customer_id": customer, "session_id": f"s_{100 * n + k:07d}", "platform": "web",
                             "time_ms": when - 600_000})
        refunds.append({"event_id": f"e{700 + n:012x}", "type": "refund_issued", "refund_id": f"r_{n:06d}",
                        "order_id": f"o_{100 * n:07d}", "customer_id": customer, "time_ms": T0 + 3 * DAY + n,
                        "amount_minor": 300, "reason": "quality"})
    accounts = [{"event_id": "e000000000a01", "type": "member_added", "customer_id": MEMBER, "owner_id": OWNER,
                 "time_ms": T0 + DAY}]
    return {"orders": orders, "sessions": sessions, "refunds": refunds, "accounts": accounts}


def _build(tmp_path, monkeypatch):
    """A fixture store in `tmp_path`, with its own online store double (cfg._redis); config.load()
    elsewhere in the test (the operator's script) gets the last one built."""
    monkeypatch.setenv("FEATURELY_HOME", str(tmp_path))
    monkeypatch.setenv("FEATURELY_NOW", "2026-02-20T06:00:00Z")
    fake = FakeRedis()
    LAST["fake"] = fake
    monkeypatch.setattr(config.Config, "redis", lambda self: self._redis if self._redis is not None else LAST["fake"])
    root = tmp_path / "landing"
    for seq, (source, events) in enumerate(sorted(_events().items()), start=1):
        early = [e for e in events if e["time_ms"] < T0 + 5 * DAY]
        late = [e for e in events if e["time_ms"] >= T0 + 5 * DAY]
        _land(root, source, f"{source}-a", 1, T0 + 5 * DAY + seq, early)
        _land(root, source, f"{source}-b", 2, T0 + 12 * DAY + seq, late)
    cfg = config.load()
    cfg._redis = fake
    reg = registry.load(cfg.repo)
    con = db.connect(cfg)
    db.ensure_schema(con)
    ingest.ingest(con, cfg)
    sessions = reg.version("customer_sessions_30d@1")
    for day in (15, 19):
        runs.compute(con, cfg, sessions, clock.from_ms(T0 + day * DAY))
    con.close()
    for customer in EVERYONE:
        fake.hset(keys.online_key("customer_core", customer), mapping={"customer_sessions_30d": codec.encode(3, "int")})
    for customer in (OWNER, OTHER, STAR, BRACKET, LOOKALIKE):          # counters of the owners and the odd ids
        fake.hset(keys.bucket_key("customer_refunds", customer), mapping={"anything": b"1"})
    fake.set(keys.state_key("key_format"), str(keys.KEY_FORMAT))
    fake.set(keys.state_key("cursor", "orders"), b"2")
    for name, text in {
        "exports/customer_features_20260219.csv": "customer_id,sessions_30d\n" + "".join(f"{c},3\n" for c in EVERYONE),
        "reports/plan_report/20260219.csv": f"customer_id,refunds_90d\n{OWNER},2\n{OTHER},2\n",
        "labels/churn_2026w07.csv": "customer_id,label_time,churned_30d\n" + "".join(
            f"{c},2026-02-16T10:00:00-06:00,0\n" for c in EVERYONE),
        "scores/churn/20260219.jsonl": "".join(json.dumps({"customer_id": c, "score": 0.5}) + "\n" for c in EVERYONE),
        "reports/notes/readme.csv": f"zone_id,notes\nz_mill_01,{OWNER} called\n",
    }.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text, encoding="utf-8")
    (tmp_path / "train").mkdir()
    con = db.connect(cfg, database=":memory:")
    con.execute(f"COPY (SELECT * FROM (VALUES (1, '{OWNER}'), (2, '{MEMBER}'), (3, '{OTHER}')) t(row_no, customer_id)) "
                f"TO '{tmp_path / 'train' / 'fixture.parquet'}' (FORMAT parquet)")
    con.close()
    return cfg, fake


LAST: dict = {}


@pytest.fixture()
def store(tmp_path, monkeypatch):
    return _build(tmp_path, monkeypatch)


def _offline(cfg, sql, params=()):
    con = db.connect(cfg, read_only=True)
    try:
        return con.execute(sql, list(params)).fetchall()
    finally:
        con.close()


def _batch_ids(cfg, entity_id):
    out = []
    for source, batch_id, path in erase_landing.batch_files(cfg.landing):
        for line in path.read_text().splitlines():
            if json.loads(line).get("customer_id") == entity_id:
                out.append(f"{source}/{batch_id}")
    return sorted(set(out))


# --- erasure -------------------------------------------------------------------------------------------

def test_survey_finds_every_store_and_changes_nothing(store):
    cfg, fake = store
    before = fake.text_keys()
    survey = erasure.survey(cfg, OWNER)
    totals = survey.totals()
    assert totals["landing"] == 7                 # 3 orders, 3 sessions, 1 refund
    assert totals["offline"] == 7 + 2             # raw.events, and its row in both runs
    assert totals["online"] == 2
    assert {f.where for f in survey.found if f.store == "artifacts"} == {
        "exports/customer_features_20260219.csv", "reports/plan_report/20260219.csv", "labels/churn_2026w07.csv",
        "scores/churn/20260219.jsonl", "train/fixture.parquet"}
    assert fake.text_keys() == before and _batch_ids(cfg, OWNER)


def test_erasing_an_owner_leaves_its_member_and_everyone_else(store):
    cfg, fake = store
    others = {c: _batch_ids(cfg, c) for c in EVERYONE if c != OWNER}
    manifests = {s: (cfg.landing / s / "manifest.jsonl").read_text() for s in ("orders", "accounts")}
    result = erasure.erase(cfg, OWNER, "PRIV-0001")
    assert result.remaining.empty(), result.lines()
    assert _batch_ids(cfg, OWNER) == []
    assert {c: _batch_ids(cfg, c) for c in others} == others
    assert {s: (cfg.landing / s / "manifest.jsonl").read_text() for s in manifests} == manifests
    # The member's own membership record names the owner and stays (it is the member's record).
    assert MEMBER in (cfg.landing / "accounts" / "batches" / "accounts-a.jsonl").read_text()
    left = fake.text_keys()
    assert keys.online_key("customer_core", OWNER) not in left
    assert keys.bucket_key("customer_refunds", OWNER) not in left
    for c in EVERYONE[1:]:
        assert keys.online_key("customer_core", c) in left
        assert c == MEMBER or keys.bucket_key("customer_refunds", c) in left
    assert keys.state_key("cursor", "orders") in left


def test_offline_rows_go_and_run_counts_follow(store):
    cfg, _ = store
    before = dict(_offline(cfg, "SELECT as_of, rows FROM meta.runs WHERE ref = 'customer_sessions_30d@1'"))
    assert _offline(cfg, "SELECT count(*) FROM stg.accounts WHERE customer_id = ?", [MEMBER]) == [(1,)]
    erasure.erase(cfg, MEMBER, "PRIV-0002")
    assert _offline(cfg, "SELECT count(*) FROM raw.events WHERE customer_id = ?", [MEMBER]) == [(0,)]
    assert _offline(cfg, "SELECT count(*) FROM raw.account_owners") == [(0,)]
    assert _offline(cfg, "SELECT count(*) FROM snap.customer_sessions_30d__v1 WHERE entity_id = ?", [MEMBER]) == [(0,)]
    assert _offline(cfg, "SELECT count(*) FROM snap.customer_sessions_30d__v1 WHERE entity_id = ?", [OWNER]) == [(2,)]
    after = dict(_offline(cfg, "SELECT as_of, rows FROM meta.runs WHERE ref = 'customer_sessions_30d@1'"))
    assert {k: before[k] - after[k] for k in before} == {k: 1 for k in before}
    counted = dict(_offline(cfg, "SELECT as_of, count(*) FROM snap.customer_sessions_30d__v1 GROUP BY as_of"))
    assert counted == after


def test_artifacts_lose_only_the_customers_lines(store):
    cfg, _ = store
    report = cfg.home / "reports" / "plan_report" / "20260219.csv"
    notes = (cfg.home / "reports" / "notes" / "readme.csv").read_text()
    erasure.erase(cfg, OWNER, "PRIV-0003")
    assert report.read_text() == f"customer_id,refunds_90d\n{OTHER},2\n"
    assert (cfg.home / "reports" / "notes" / "readme.csv").read_text() == notes     # no customer_id column
    lines = (cfg.home / "scores/churn/20260219.jsonl").read_text().splitlines()
    scores = [json.loads(line)["customer_id"] for line in lines]
    assert scores == [c for c in EVERYONE if c != OWNER]
    con = db.connect(cfg, database=":memory:")
    kept = con.execute(f"SELECT customer_id FROM read_parquet('{cfg.home / 'train' / 'fixture.parquet'}') "
                       "ORDER BY row_no").fetchall()
    con.close()
    assert kept == [(MEMBER,), (OTHER,)]


def test_ids_with_glob_characters_are_erased_exactly(store, monkeypatch):
    cfg, fake = store
    # Keys the registry no longer builds (a retired version, say) are found by the escaped SCAN alone.
    monkeypatch.setattr(online, "built_keys", lambda *a, **k: [])
    erasure.erase(cfg, BRACKET, "PRIV-0004")
    left = fake.text_keys()
    assert keys.online_key("customer_core", BRACKET) not in left
    assert keys.online_key("customer_core", LOOKALIKE) in left        # what an unescaped [1] would match
    erasure.erase(cfg, STAR, "PRIV-0005")
    left = fake.text_keys()
    assert keys.online_key("customer_core", STAR) not in left
    assert all(keys.online_key("customer_core", c) in left for c in (OWNER, MEMBER, OTHER, LOOKALIKE))
    assert _batch_ids(cfg, LOOKALIKE) and not _batch_ids(cfg, BRACKET) and not _batch_ids(cfg, STAR)


def test_tombstones_and_log_never_hold_the_id(store):
    cfg, _ = store
    result = erasure.erase(cfg, MEMBER, "PRIV-0006")
    stones = erase_landing.tombstones(cfg.landing, "orders")
    assert stones and {s["request"] for s in stones} == {"PRIV-0006"}
    assert sum(s["removed"] for s in stones) == 3
    for source in ("orders", "sessions", "refunds", "accounts"):
        path = cfg.landing / source / erase_landing.TOMBSTONES
        assert not path.exists() or MEMBER not in path.read_text()
    text = log.path(cfg).read_text()
    assert MEMBER not in text and "PRIV-0006" in text
    assert result.entry["removed"]["landing"] == 3 + 3 + 1 + 1          # its own membership record too
    assert [e["request"] for e in log.requests_for(cfg, MEMBER)] == ["PRIV-0006"]
    assert log.requests_for(cfg, OWNER) == []


def test_erasure_runs_again_safely(store):
    cfg, fake = store
    erasure.erase(cfg, OWNER, "PRIV-0007")
    files = {p: p.read_bytes() for p in cfg.landing.rglob("*.jsonl")}
    second = erasure.erase(cfg, OWNER, "PRIV-0007")
    assert second.removed.empty() and second.remaining.empty()
    assert {p: p.read_bytes() for p in files} == files
    assert [e["request"] for e in log.entries(cfg)] == ["PRIV-0007", "PRIV-0007"]
    assert erasure.survey(cfg, OWNER).notes == ["erased before for PRIV-0007"]


def test_a_store_of_another_key_format_is_refused_before_anything_changes(store):
    cfg, fake = store
    fake.set(keys.state_key("key_format"), str(keys.KEY_FORMAT + 1))
    files = {p: p.read_bytes() for p in cfg.landing.rglob("*.jsonl")}
    with pytest.raises(online.KeyFormatMismatch):
        erasure.erase(cfg, OWNER, "PRIV-0008")
    assert {p: p.read_bytes() for p in files} == files
    assert _offline(cfg, "SELECT count(*) FROM raw.events WHERE customer_id = ?", [OWNER]) == [(7,)]


def test_an_ambiguous_key_is_left_alone(store, monkeypatch):
    cfg, fake = store
    other = keys.online_key("customer_core", OTHER)
    real = online.built_keys
    monkeypatch.setattr(online, "built_keys",
                        lambda reg, entity_id, entity="customer": real(reg, entity_id, entity) + [other])
    result = erasure.erase(cfg, OWNER, "PRIV-0009")
    assert other in fake.text_keys()
    assert [f.where for f in result.removed.found if f.store == "online" and f.count == 0] == [other]
    # Still held: the request is not done while a key built for the customer may hold its data.
    assert [f.where for f in result.remaining.found] == [other] and result.remaining.total() == 1


def test_a_key_the_encoder_would_not_build_is_not_the_customers(store, monkeypatch):
    cfg, fake = store
    # A decoder that reads a trailing :<digits> as a version gives the member's key to its owner; the
    # encoder never builds that key for the owner, so it stays.
    real = keys.decode_key

    def misreading(key):
        decoded = real(key)
        if decoded and decoded.entity_id == MEMBER:
            return keys.DecodedKey(decoded.kind, decoded.view, OWNER, 2, decoded.parts)
        return decoded
    monkeypatch.setattr(keys, "decode_key", misreading)
    erasure.erase(cfg, OWNER, "PRIV-0012")
    assert keys.online_key("customer_core", MEMBER) in fake.text_keys()


def test_bad_requests(store):
    cfg, _ = store
    from featurely.errors import UsageError
    with pytest.raises(UsageError):
        erasure.erase(cfg, OWNER, "PRIV 1")
    with pytest.raises(UsageError):
        erasure.survey(cfg, " d_0001")
    with pytest.raises(UsageError):
        erasure.survey(cfg, OWNER, stores=["warehouse"])


# --- the operator's script ------------------------------------------------------------------------------

def _tool():
    spec = importlib.util.spec_from_file_location("erase_customer", REPO / "tools" / "erase_customer.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_script_surveys_erases_and_verifies(store, capsys):
    tool = _tool()
    assert tool.main([OTHER, "--dry-run"]) == 0
    assert "would erase 'd_0002'" in capsys.readouterr().out
    assert tool.main([OTHER, "--verify"]) == 1
    capsys.readouterr()
    assert tool.main([OTHER, "--request", "PRIV-0010", "--json"]) == 0
    done = json.loads(capsys.readouterr().out)
    assert done["remaining"]["total"] == 0 and done["removed"]["by_store"]["online"] == 2
    assert tool.main([OTHER, "--verify"]) == 0
    assert "nothing remains of 'd_0002'" in capsys.readouterr().out
    assert tool.main(["--log"]) == 0
    assert "PRIV-0010" in capsys.readouterr().out


def test_the_script_can_erase_one_store(store, capsys):
    cfg, fake = store
    tool = _tool()
    assert tool.main([OTHER, "--request", "PRIV-0011", "--store", "online"]) == 0
    assert keys.online_key("customer_core", OTHER) not in fake.text_keys()
    assert _batch_ids(cfg, OTHER)
    capsys.readouterr()
    assert tool.main([OTHER, "--verify"]) == 1


# --- a week's requests together ---------------------------------------------------------------------------

BATCH = [(OWNER, "PRIV-0101"), (STAR, "PRIV-0102"), (OTHER, "PRIV-0103")]


def test_a_batch_reads_the_landing_area_once_and_ends_where_one_by_one_ends(tmp_path, monkeypatch):
    reads = []
    real = erase_landing._split
    monkeypatch.setattr(erase_landing, "_split", lambda path, ids: reads.append(path) or real(path, ids))
    together, fake_together = _build(tmp_path / "together", monkeypatch)
    results = erasure.erase_many(together, BATCH)
    files = len(list(erase_landing.batch_files(together.landing)))
    assert len(reads) == 2 * files                  # the rewrite, then the survey of what remains
    assert all(r.remaining.empty() for r in results.values())
    assert [results[c].entry["request"] for c, _ in BATCH] == [r for _, r in BATCH]
    alone, fake_alone = _build(tmp_path / "alone", monkeypatch)
    for customer, request in BATCH:
        erasure.erase(alone, customer, request)
    assert fake_together.text_keys() == fake_alone.text_keys()
    for source in ("orders", "sessions", "refunds", "accounts"):
        for path in sorted((together.landing / source / "batches").glob("*.jsonl")):
            assert path.read_bytes() == (alone.landing / source / "batches" / path.name).read_bytes(), path
        assert (sorted(json.dumps(s, sort_keys=True) for s in erase_landing.tombstones(together.landing, source))
                == sorted(json.dumps(s, sort_keys=True) for s in erase_landing.tombstones(alone.landing, source)))
    count = "SELECT count(*), count(DISTINCT customer_id) FROM raw.events"
    assert _offline(together, count) == _offline(alone, count)
    report = Path("reports/plan_report/20260219.csv")
    assert (together.home / report).read_bytes() == (alone.home / report).read_bytes()


def test_a_batch_names_each_customer_once(store):
    cfg, _ = store
    from featurely.errors import UsageError
    with pytest.raises(UsageError, match="twice"):
        erasure.erase_many(cfg, [(OWNER, "PRIV-0201"), (OWNER, "PRIV-0202")])
    with pytest.raises(UsageError):
        erasure.erase_many(cfg, [])


def test_the_script_takes_a_batch_file(store, tmp_path, capsys):
    cfg, fake = store
    queue = tmp_path / "queue.jsonl"
    queue.write_text("".join(json.dumps({"request": r, "customer_id": c}) + "\n" for c, r in BATCH))
    tool = _tool()
    assert tool.main(["--batch", str(queue), "--dry-run"]) == 0
    assert tool.main(["--batch", str(queue)]) == 0
    assert tool.main(["--batch", str(queue), "--verify"]) == 0
    out = capsys.readouterr().out
    assert "PRIV-0102" in out and "nothing of it remains in the store" in out
    assert sorted(e["request"] for e in log.entries(cfg)) == sorted(r for _, r in BATCH)
