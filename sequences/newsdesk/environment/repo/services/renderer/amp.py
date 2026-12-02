"""The mobile (AMP) page of an article: a stripped-down page under amp/ for articles with
`amp_enabled`. It reuses the article blocks; only the shell differs."""

import pages
import templates
from common import paths


def article_html(article):
    directory = paths.article_dir_of(article)
    blocks = pages.render_blocks(article)
    context = {"title": templates.escape(article["title"]), "article_id": templates.escape(article["article_id"]),
               "canonical": paths.public_url(directory), "headline": blocks["headline"], "body": blocks["body"]}
    return templates.render("amp/article.html", context)
