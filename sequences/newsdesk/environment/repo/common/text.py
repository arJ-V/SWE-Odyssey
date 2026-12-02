"""Text helpers shared by services: slugs and HTML escaping."""

import html
import re
import unicodedata

_SLUG_DROP = re.compile(r"[^a-z0-9]+")
MAX_SLUG = 80


def slugify(title):
    """The URL form of a headline: lower-case ASCII words joined by hyphens."""
    folded = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode("ascii").lower()
    slug = _SLUG_DROP.sub("-", folded).strip("-")[:MAX_SLUG].rstrip("-")
    return slug or "untitled"


def escape(value):
    return html.escape(str(value), quote=True)
