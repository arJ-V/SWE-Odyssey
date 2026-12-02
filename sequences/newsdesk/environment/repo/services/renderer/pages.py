"""What the renderer writes for one article: the page, its JSON twin and, for articles that
have it switched on, the mobile (AMP) page."""

import json

import amp
import templates
from common import paths

# Template block -> the article field it shows (model/fields.yaml: `render`).
BLOCKS = (("headline", "title"), ("summary", "summary"), ("byline", "author"), ("body", "body"), ("tags", "tags"))

JSON_FIELDS = ("article_id", "section", "slug", "title", "summary", "author", "body", "tags", "revision",
               "published_at", "updated_at")


def block_context(field, value):
    """The values a block template can use for its field."""
    if field == "body":
        paragraphs = [p.strip() for p in value.split("\n\n") if p.strip()]
        return {"paragraphs": "\n".join(f"<p>{templates.escape(p)}</p>" for p in paragraphs)}
    if field == "tags":
        return {"items": "".join(f'<li class="tag">{templates.escape(tag)}</li>' for tag in value)}
    return {field: templates.escape(value)}


def render_blocks(article):
    blocks = {}
    for block, field in BLOCKS:
        value = article.get(field)
        blocks[block] = templates.render(f"blocks/{block}.html", block_context(field, value)) if value else ""
    return blocks


def article_html(article):
    directory = paths.article_dir_of(article)
    head_extra = ""
    if article.get("amp_enabled"):
        head_extra = f'<link rel="amphtml" href="{paths.public_url(paths.amp_dir(directory))}">\n'
    context = {"title": templates.escape(article["title"]), "article_id": templates.escape(article["article_id"]),
               "section": templates.escape(article["section"]), "canonical": paths.public_url(directory),
               "head_extra": head_extra, **render_blocks(article)}
    return templates.render("article.html", context)


def article_json(article):
    directory = paths.article_dir_of(article)
    document = {name: article[name] for name in JSON_FIELDS if name in article}
    document["url"] = paths.public_url(directory)
    return json.dumps(document, indent=1, sort_keys=True) + "\n"


def write_article(article, writer):
    """Write everything an article renders to. Returns its directory."""
    directory = paths.article_dir_of(article)
    writer.put(paths.html_key(directory), article_html(article))
    writer.put(paths.json_key(directory), article_json(article))
    if article.get("amp_enabled"):
        writer.put(paths.html_key(paths.amp_dir(directory)), amp.article_html(article))
    return directory
