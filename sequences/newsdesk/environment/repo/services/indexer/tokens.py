"""Turning text into search terms."""

import re

_WORD = re.compile(r"[a-z0-9]+")
MIN_LENGTH = 3
STOPWORDS = frozenset("""
    the and for with that this from have has had was were are not but his her its their our your
    you they them she him who what when where which while will would could should can may into
    over under about after before than then there here also more most some any all one two new said
""".split())


def words(text):
    """The searchable words of a piece of text, in order, repeats included."""
    return [w for w in _WORD.findall(text.lower()) if len(w) >= MIN_LENGTH and w not in STOPWORDS]
