"""Operator operations of the content service, reached by invoking nd-content with
{"admin": "<operation>", ...}. Operator tools use these instead of touching the tables.

    rerender        {"article_id": "..."} or {"all": true}: send the live revision out again
    import          {"events": [...]}: load ArticlePublished events as stored articles (seeding)
    subscribers     {"subscribers": [{"section", "email"}, ...]}: load newsletter sign-ups (seeding)
    seed_status     whether the seed data set has been loaded; {"mark": true} records that it has
"""

import articles
import publisher
import subscribers
from common import aws, config, ddb, revisions, store

SEED_MARKER = "#seed"


def rerender(request):
    if request.get("all"):
        targets = [a for a in store.scan_articles() if a.get("status") == "published" and a.get("live")]
    else:
        targets = [articles.require(request["article_id"])]
    sent = []
    for article in targets:
        if article.get("status") != "published" or not article.get("live"):
            continue
        publisher.article_published(article["live"], rerender=True)
        sent.append(article["article_id"])
    return {"rerendered": sent}


def import_events(request):
    """Store the articles a list of ArticlePublished events describes (later events win)."""
    latest = {}
    for event in request["events"]:
        document = event["article"]
        previous = latest.get(document["article_id"]) or store.get_article(document["article_id"]) or {}
        latest[document["article_id"]] = {
            **document, "status": "published", "live": document,
            "created_at": previous.get("created_at", document["published_at"]),
        }
    client = aws.client("dynamodb")
    items = list(latest.values())
    for start in range(0, len(items), 50):
        client.transact_write_items(TransactItems=[
            {"Put": {"TableName": config.ARTICLES_TABLE, "Item": ddb.to_item(item)}} for item in items[start:start + 50]])
    return {"imported": len(items)}


def import_subscribers(request):
    for entry in request["subscribers"]:
        subscribers.add(entry["section"], entry["email"])
    return {"imported": len(request["subscribers"])}


def seed_status(request):
    if request.get("mark"):
        revisions.record("seed", SEED_MARKER, 1)
        return {"seeded": True}
    response = aws.client("dynamodb").get_item(
        TableName=config.RENDER_STATE_TABLE, Key={"article_id": {"S": SEED_MARKER}, "consumer": {"S": "seed"}})
    return {"seeded": "Item" in response}


OPERATIONS = {
    "rerender": rerender,
    "import": import_events,
    "subscribers": import_subscribers,
    "seed_status": seed_status,
}


def run(request):
    operation = OPERATIONS.get(request["admin"])
    if operation is None:
        raise ValueError(f"unknown admin operation {request['admin']!r}")
    return operation(request)
