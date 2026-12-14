from nanolm.data import dedupe, sampler, shards_v1, shards_v2, split
from nanolm.data.document import Doc


def test_split_is_stable():
    assert split.bucket("salt", "wiki:pg-1") == split.bucket("salt", "wiki:pg-1")
    share = sum(split.in_eval("salt", f"k:{i}", 100) for i in range(5000)) / 5000
    assert 0.08 < share < 0.12


def test_exact_dedupe_keeps_first(fixture_docs):
    docs = [Doc(key=f"t:{d['id']}", text=d["text"]) for d in fixture_docs]
    kept, dropped = dedupe.exact(docs)
    assert "t:d_0011" in dropped and "t:d_0010" not in dropped
    assert len(kept) + len(dropped) == len(docs)


def test_near_dedupe_finds_the_copy(fixture_docs):
    docs = [Doc(key=f"t:{d['id']}", text=d["text"]) for d in fixture_docs]
    kept, dropped = dedupe.near(docs, 0.8, 5)
    assert "t:d_0021" in dropped or "t:d_0020" in dropped


def test_shards_round_trip():
    docs = [{"key": "a:1", "tokens": [1, 2, 3]}, {"key": "a:2", "tokens": [4, 2049]}]
    assert [(d["key"], list(d["tokens"])) for d in shards_v1.read(shards_v1.write(docs, "tok"))] == \
        [("a:1", [1, 2, 3]), ("a:2", [4, 2049])]
    dialogs = [{"key": "c:1", "tokens": [5, 6, 7], "mask": [0, 1, 1], "turns": [["user", 1], ["assistant", 2]]}]
    back = shards_v2.read(shards_v2.write(dialogs, "tok"))
    assert list(back[0]["tokens"]) == [5, 6, 7] and list(back[0]["mask"]) == [0, 1, 1]


def test_sampler_follows_weights():
    spec = {"a@1": 0.75, "b@1": 0.25, "c@1": 0.0}
    rows = [name for s in range(200) for name in sampler.choose(1, s, spec, 8)]
    assert "c@1" not in rows
    assert 0.68 < rows.count("a@1") / len(rows) < 0.82
    assert sampler.choose(1, 5, spec, 8) == sampler.choose(1, 5, spec, 8)
