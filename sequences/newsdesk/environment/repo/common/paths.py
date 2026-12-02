"""Where things live in the site bucket. Every key written to nd-site is built here.

An article renders into its own directory,

    <section>/<yyyy>/<mm>/<slug>/index.html      the page
    <section>/<yyyy>/<mm>/<slug>/index.json      the same article as JSON

where yyyy/mm come from the article's first publication time. The mobile (AMP) page of an
article mirrors that directory under amp/. The cache manifest sits at the bucket root.
"""

from common import config

MANIFEST_KEY = "cache-manifest.json"
HTML_NAME = "index.html"
JSON_NAME = "index.json"
AMP_PREFIX = "amp"


def article_dir(section, published_at, slug):
    """The directory of an article: section, year and month of first publication, slug."""
    return f"{section}/{published_at[0:4]}/{published_at[5:7]}/{slug}"


def article_dir_of(article):
    return article_dir(article["section"], article["published_at"], article["slug"])


def html_key(directory):
    return f"{directory}/{HTML_NAME}"


def json_key(directory):
    return f"{directory}/{JSON_NAME}"


def amp_dir(directory):
    return f"{AMP_PREFIX}/{directory}"


def address(directory):
    """The site-relative address readers use for a directory."""
    return f"/{directory}/"


def public_url(directory):
    return f"{config.SITE_ORIGIN}{address(directory)}"
