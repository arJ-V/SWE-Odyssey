"""Reads of the articles table that more than one service needs.

Writes belong to the content service (services/content/articles.py); everything else reads.
"""

from common import aws, config, ddb


def get_article(article_id):
    response = aws.client("dynamodb").get_item(TableName=config.ARTICLES_TABLE, Key={"article_id": {"S": article_id}},
                                               ConsistentRead=True)
    return ddb.from_item(response.get("Item"))


def section_articles(section, *, after=None, newest_first=True, limit=None):
    """Articles of a section that have a publication time, ordered by it (the by-section-date index).

    after: only articles published later than this timestamp.
    """
    names = {"#section": "section"}
    values = {":section": {"S": section}}
    condition = "#section = :section"
    if after:
        names["#published"] = "published_at"
        values[":after"] = {"S": after}
        condition += " AND #published > :after"
    arguments = dict(TableName=config.ARTICLES_TABLE, IndexName=config.SECTION_DATE_INDEX,
                     KeyConditionExpression=condition, ExpressionAttributeNames=names,
                     ExpressionAttributeValues=values, ScanIndexForward=not newest_first)
    items = []
    while True:
        if limit is not None:
            arguments["Limit"] = limit - len(items)
        page = aws.client("dynamodb").query(**arguments)
        items += [ddb.from_item(item) for item in page.get("Items", [])]
        if "LastEvaluatedKey" not in page or (limit is not None and len(items) >= limit):
            return items
        arguments["ExclusiveStartKey"] = page["LastEvaluatedKey"]


def scan_articles():
    items, arguments = [], {"TableName": config.ARTICLES_TABLE}
    while True:
        page = aws.client("dynamodb").scan(**arguments)
        items += [ddb.from_item(item) for item in page.get("Items", [])]
        if "LastEvaluatedKey" not in page:
            return items
        arguments["ExclusiveStartKey"] = page["LastEvaluatedKey"]
