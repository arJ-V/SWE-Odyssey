"""Articles: the content service's writes to the articles table.

An item is the editor's working copy (title, body, ..., `revision`), bookkeeping (`status`,
timestamps) and, once published, `live`: the article exactly as its last published revision went
out. Every save increments `revision`; publishing sends the working copy out as that revision.
"""

import uuid

from botocore.exceptions import ClientError

import publisher
from common import aws, config, ddb, http, paths, site, store, text, timeutil

# The fields of the article document (model/article.schema.json) that travel in events.
DOCUMENT_FIELDS = ("article_id", "section", "slug", "title", "summary", "body", "author", "tags", "amp_enabled",
                   "revision", "published_at", "updated_at")


def require(article_id):
    article = store.get_article(article_id) if article_id else None
    if article is None:
        raise http.ApiError(404, "no_such_article")
    return article


def document(article):
    """The article document of an item: what an event carries and what `live` keeps."""
    return {name: article[name] for name in DOCUMENT_FIELDS if article.get(name) is not None}


def view(article):
    """An item as the API returns it."""
    body = {name: value for name, value in article.items() if name != "live"}
    body["live_revision"] = (article.get("live") or {}).get("revision")
    if article.get("published_at"):
        body["address"] = paths.address(paths.article_dir_of(article))
    return body


def summary(article):
    return {"article_id": article["article_id"], "title": article["title"], "slug": article["slug"],
            "status": article["status"], "published_at": article.get("published_at"),
            "revision": article["revision"]}


def _slug_taken(section, slug, article_id):
    page = aws.client("dynamodb").query(
        TableName=config.ARTICLES_TABLE, IndexName=config.SLUG_INDEX,
        KeyConditionExpression="slug = :slug AND #section = :section",
        ExpressionAttributeNames={"#section": "section"},
        ExpressionAttributeValues={":slug": {"S": slug}, ":section": {"S": section}})
    return any(item["article_id"]["S"] != article_id for item in page.get("Items", []))


def slug_for(section, title, article_id):
    """The slug of a headline, with a numeric suffix when another article of the section has it."""
    base = text.slugify(title)
    slug, n = base, 1
    while _slug_taken(section, slug, article_id):
        n += 1
        slug = f"{base}-{n}"
    return slug


def _put(article, *, expected_revision=None):
    arguments = {"TableName": config.ARTICLES_TABLE, "Item": ddb.to_item(article)}
    if expected_revision is None:
        arguments["ConditionExpression"] = "attribute_not_exists(article_id)"
    else:
        arguments["ConditionExpression"] = "revision = :expected"
        arguments["ExpressionAttributeValues"] = {":expected": {"N": str(expected_revision)}}
    try:
        aws.client("dynamodb").put_item(**arguments)
    except ClientError as exc:
        if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
            raise http.ApiError(409, "edit_conflict")
        raise
    return article


def create(fields):
    article_id = uuid.uuid4().hex[:16]
    now = timeutil.now_iso()
    article = {"article_id": article_id, "status": "draft", "revision": 1, "created_at": now, "updated_at": now,
               "summary": "", "author": "", "tags": [], "amp_enabled": False, **fields}
    article["slug"] = slug_for(article["section"], article["title"], article_id)
    return _put(article)


def update(article_id, fields):
    article = require(article_id)
    expected = article["revision"]
    article.update(fields)
    article["slug"] = slug_for(article["section"], article["title"], article_id)
    article["revision"] = expected + 1
    article["updated_at"] = timeutil.now_iso()
    return _put(article, expected_revision=expected)


def publish(article_id):
    """Send the working copy out as the live revision."""
    article = require(article_id)
    expected = article["revision"]
    article["status"] = "published"
    article.setdefault("published_at", timeutil.now_iso())
    article["live"] = document(article)
    _put(article, expected_revision=expected)
    publisher.article_published(article["live"])
    return article


def unpublish(article_id):
    """Take the article's page down."""
    article = require(article_id)
    if article["status"] != "published":
        raise http.ApiError(409, "not_published")
    expected = article["revision"]
    article["status"] = "unpublished"
    _put(article, expected_revision=expected)
    writer = site.SiteWriter()
    writer.delete(paths.html_key(paths.article_dir_of(article["live"])))
    writer.commit()
    return article
