"""Byte-level BPE (ADR 0003).

Ids 0-255 are bytes, ids 256 and up are merges in the order they were learned, and the special
tokens follow the base vocabulary (``tok/specials.yaml``). A tokenizer is serialised as JSON (the
artifact a tokenizer version points at)::

    {"name": "tok-v2", "normaliser": "nfkc", "base_vocab": 2048,
     "merges": [[a, b], ...], "specials": {"<|endoftext|>": 2048, ...}}

Encoding is pure Python with a per-chunk cache; the corpus is pretokenised by ``PRETOKEN`` so a
merge never crosses a word boundary.
"""

from __future__ import annotations

import heapq
import json
import re
from collections import Counter, defaultdict
from typing import Iterable

from nanolm.tok import normalise as normalise_mod
from nanolm.tok.specials import BASE_VOCAB

PRETOKEN = re.compile(r"""'(?:s|t|re|ve|m|ll|d)| ?[^\W\d_]+| ?\d{1,3}| ?[^\s\w]+|\s+(?!\S)|\s+""")


class SpecialTokenError(ValueError):
    pass


class Tokenizer:
    def __init__(self, name: str, merges: list[tuple[int, int]], specials: dict[str, int], *,
                 normaliser: str = "none", base_vocab: int = BASE_VOCAB):
        self.name = name
        self.merges = [tuple(m) for m in merges]
        self.base_vocab = base_vocab
        self.normaliser = normaliser
        self.specials = dict(specials)
        self.ranks = {pair: i for i, pair in enumerate(self.merges)}
        self.vocab: dict[int, bytes] = {i: bytes([i]) for i in range(256)}
        for i, (a, b) in enumerate(self.merges):
            self.vocab[256 + i] = self.vocab[a] + self.vocab[b]
        self.special_ids = {v: k for k, v in self.specials.items()}
        self._special_re = None
        if self.specials:
            ordered = sorted(self.specials, key=len, reverse=True)
            self._special_re = re.compile("(" + "|".join(re.escape(s) for s in ordered) + ")")
        self._cache: dict[str, list[int]] = {}

    # --- serialisation ---------------------------------------------------------------------------

    def to_json(self) -> bytes:
        return json.dumps({"name": self.name, "normaliser": self.normaliser, "base_vocab": self.base_vocab,
                           "merges": [list(m) for m in self.merges], "specials": self.specials},
                          sort_keys=True, separators=(",", ":")).encode()

    @classmethod
    def from_json(cls, data: bytes | str) -> "Tokenizer":
        obj = json.loads(data)
        return cls(obj["name"], [tuple(m) for m in obj["merges"]], obj["specials"],
                   normaliser=obj.get("normaliser", "none"), base_vocab=obj.get("base_vocab", BASE_VOCAB))

    # --- encoding --------------------------------------------------------------------------------

    @property
    def n_vocab(self) -> int:
        return max([self.base_vocab - 1, *self.specials.values()]) + 1

    def normalise(self, text: str) -> str:
        return normalise_mod.apply(self.normaliser, text)

    def _bpe(self, chunk: str) -> list[int]:
        cached = self._cache.get(chunk)
        if cached is not None:
            return cached
        ids = list(chunk.encode("utf-8"))
        ranks = self.ranks
        while len(ids) > 1:
            best, best_rank = None, None
            for pair in zip(ids, ids[1:]):
                rank = ranks.get(pair)
                if rank is not None and (best_rank is None or rank < best_rank):
                    best, best_rank = pair, rank
            if best is None:
                break
            new_id, out, i = 256 + best_rank, [], 0
            while i < len(ids):
                if i + 1 < len(ids) and ids[i] == best[0] and ids[i + 1] == best[1]:
                    out.append(new_id)
                    i += 2
                else:
                    out.append(ids[i])
                    i += 1
            ids = out
        if len(self._cache) < 200_000:
            self._cache[chunk] = ids
        return ids

    def encode_ordinary(self, text: str) -> list[int]:
        """Encode text with no special tokens recognised (special strings become ordinary bytes)."""
        text = self.normalise(text)
        out: list[int] = []
        for chunk in PRETOKEN.findall(text):
            out.extend(self._bpe(chunk))
        return out

    def encode(self, text: str, *, allow_special: bool = False) -> list[int]:
        """Encode ``text``. With ``allow_special``, literal special-token strings become their ids;
        without it, text that contains one is refused."""
        if self._special_re is None:
            return self.encode_ordinary(text)
        parts = self._special_re.split(text)
        if not allow_special and len(parts) > 1:
            raise SpecialTokenError(f"text contains special token {parts[1]!r}; pass allow_special=True to keep it")
        out: list[int] = []
        for i, part in enumerate(parts):
            if i % 2 == 1:
                out.append(self.specials[part])
            elif part:
                out.extend(self.encode_ordinary(part))
        return out

    def decode_bytes(self, ids: Iterable[int]) -> bytes:
        out = bytearray()
        for i in ids:
            if i in self.special_ids:
                out += self.special_ids[i].encode()
            elif i in self.vocab:
                out += self.vocab[i]
            else:
                out += f"<|unk:{i}|>".encode()
        return bytes(out)

    def decode(self, ids: Iterable[int]) -> str:
        return self.decode_bytes(ids).decode("utf-8", errors="replace")

    def token_str(self, i: int) -> str:
        if i in self.special_ids:
            return self.special_ids[i]
        return self.vocab.get(i, b"?").decode("utf-8", errors="backslashreplace")


def train(name: str, texts: Iterable[str], *, base_vocab: int = BASE_VOCAB, normaliser: str = "none",
          specials: dict[str, int] | None = None, log=None) -> Tokenizer:
    """Learn ``base_vocab - 256`` merges from ``texts`` (deterministic: ties go to the smaller pair)."""
    counts: Counter[str] = Counter()
    for text in texts:
        counts.update(PRETOKEN.findall(normalise_mod.apply(normaliser, text)))
    words = [list(w.encode("utf-8")) for w in counts]
    freq = [counts[w] for w in counts]
    pair_counts: Counter[tuple[int, int]] = Counter()
    where: dict[tuple[int, int], set[int]] = defaultdict(set)
    for wi, word in enumerate(words):
        for pair in zip(word, word[1:]):
            pair_counts[pair] += freq[wi]
            where[pair].add(wi)
    heap = [(-c, p) for p, c in pair_counts.items()]
    heapq.heapify(heap)
    merges: list[tuple[int, int]] = []
    target = base_vocab - 256
    while len(merges) < target and heap:
        negc, pair = heapq.heappop(heap)
        if pair_counts.get(pair, 0) != -negc or negc == 0:
            continue
        new_id = 256 + len(merges)
        merges.append(pair)
        touched: Counter[tuple[int, int]] = Counter()
        for wi in list(where.pop(pair, ())):
            word, f = words[wi], freq[wi]
            for p in zip(word, word[1:]):
                pair_counts[p] -= f
                touched[p] += 1
            merged, i = [], 0
            while i < len(word):
                if i + 1 < len(word) and word[i] == pair[0] and word[i + 1] == pair[1]:
                    merged.append(new_id)
                    i += 2
                else:
                    merged.append(word[i])
                    i += 1
            words[wi] = merged
            for p in zip(merged, merged[1:]):
                pair_counts[p] += f
                where[p].add(wi)
                touched[p] += 1
        pair_counts.pop(pair, None)
        for p in touched:
            c = pair_counts.get(p, 0)
            if c > 0:
                heapq.heappush(heap, (-c, p))
            else:
                pair_counts.pop(p, None)
        if log and len(merges) % 256 == 0:
            log(f"{name}: {len(merges)} merges")
    return Tokenizer(name, merges, specials or {}, normaliser=normaliser, base_vocab=256 + len(merges))
