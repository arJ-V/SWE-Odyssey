"""Terms: how text becomes what the index stores and what a query looks for.

The same function cuts a record's text when it is indexed and a query when it is searched, so the
two always agree. A term is a run of letters and digits, folded to lower case with accents taken
off ("Café_Final-v2.MOV" gives `cafe`, `final`, `v2`, `mov`); letters that carry no separate accent
(`ø`, `æ`, `ł`, ...) are spelled as LETTERS says, so a name typed on any keyboard finds them. Terms of one character, words in
STOPWORDS and runs longer than MAX_TERM (hashes, encoded blobs) are left out.

**An asset is indexed under at most MAX_TERMS terms.** A record's metadata is whatever the client
sent and has no upper bound short of DynamoDB's item limit, so the index takes a bounded part of
it: terms are taken source by source in priority order (SOURCES), each source contributing until
the asset's budget is spent, and no more than MAX_SCAN characters of any one value are read. An
asset that had more is indexed under what fitted and its document says `truncated`. Nothing about
a record's size can make indexing it fail (docs/adr/0016-search.md).
"""

from __future__ import annotations

import re
import unicodedata
from typing import Iterable

# The most terms one asset is indexed under, and the longest term kept.
MAX_TERMS = 200
MAX_TERM = 32
# Characters of one value read for terms; the rest of a longer value is not indexed.
MAX_SCAN = 4096
# Metadata entries looked at, in key order.
MAX_FIELDS = 64

# Where terms come from, best first, with the weight a match there counts for in ranking.
SOURCES = (
    ("name", 8),            # the file name the client gave
    ("metadata_value", 4),  # values of the client's metadata
    ("metadata_key", 2),    # the names of the client's metadata entries
    ("type", 1),            # media type and content type
)
WEIGHTS = dict(SOURCES)

STOPWORDS = frozenset("""
a an and are as at be by for from in into is it of on or the to with
""".split())

_RUN = re.compile(r"[^\W_]+", re.UNICODE)

# Letters that Unicode does not decompose into a base letter and a mark, as a plain keyboard spells them.
LETTERS = str.maketrans({"ø": "o", "æ": "ae", "œ": "oe", "ł": "l", "đ": "d", "ð": "d", "þ": "th", "ħ": "h",
                         "ı": "i", "ŧ": "t", "ŋ": "n"})


def fold(text: str) -> str:
    """Lower case without accents: NFKD, combining marks dropped, case folded."""
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch)).casefold().translate(LETTERS)


def cut(text: str, *, limit: int | None = MAX_SCAN) -> list[str]:
    """The terms of `text` in order of appearance, repeats kept. Only the first `limit`
    characters are read (None reads everything)."""
    if not text:
        return []
    window = text if limit is None else text[:limit]
    found = []
    for run in _RUN.findall(fold(window)):
        if len(run) < 2 or len(run) > MAX_TERM or run in STOPWORDS:
            continue
        found.append(run)
    return found


def _sources(record: dict) -> Iterable[tuple[str, Iterable[str]]]:
    """(source, texts) for each source in SOURCES order."""
    metadata = record.get("metadata") or {}
    keys = sorted(k for k in metadata if isinstance(k, str))[:MAX_FIELDS]
    yield "name", [record.get("original_name") or ""]
    yield "metadata_value", [metadata[k] for k in keys if isinstance(metadata[k], str)]
    yield "metadata_key", keys
    yield "type", [record.get("media_type") or "", record.get("content_type") or ""]


def of_record(record: dict) -> tuple[dict[str, int], bool]:
    """The terms an asset record is indexed under, each with its weight (the best source it
    appears in), and whether anything was left out because of the caps."""
    terms: dict[str, int] = {}
    truncated = False
    metadata = record.get("metadata") or {}
    if len(metadata) > MAX_FIELDS:
        truncated = True
    for source, texts in _sources(record):
        weight = WEIGHTS[source]
        for text in texts:
            if not isinstance(text, str):
                continue
            if len(text) > MAX_SCAN:
                truncated = True
            for term in cut(text):
                if term in terms:
                    continue
                if len(terms) >= MAX_TERMS:
                    return terms, True
                terms[term] = weight
    return terms, truncated


def of_query(text: str, *, most: int = 8) -> list[str]:
    """The distinct terms of a query, in the order typed, at most `most`."""
    seen: list[str] = []
    for term in cut(text, limit=1024):
        if term not in seen:
            seen.append(term)
    return seen[:most]
