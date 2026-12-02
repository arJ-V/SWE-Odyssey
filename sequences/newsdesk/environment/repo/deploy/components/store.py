"""Article store: the articles table with its two indexes, and render_state."""

import support
from common import config

ORDER = 10


def deploy() -> None:
    support.ensure_table(config.ARTICLES_TABLE, "article_id", indexes=[
        {"name": config.SECTION_DATE_INDEX, "key": "section", "sort": "published_at"},
        {"name": config.SLUG_INDEX, "key": "slug", "sort": "section"},
    ])
    support.ensure_table(config.RENDER_STATE_TABLE, "article_id", sort="consumer")
