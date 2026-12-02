"""GET /search?q=...: articles that contain every word of the query, best match first."""

import tokens
from common import aws, config, ddb, http

DEFAULT_LIMIT = 20
MAX_LIMIT = 50


def matches(term):
    client, rows = aws.client("dynamodb"), []
    arguments = dict(TableName=config.SEARCH_TABLE, KeyConditionExpression="term = :t",
                     ExpressionAttributeValues={":t": {"S": term}})
    while True:
        page = client.query(**arguments)
        rows += [ddb.from_item(item) for item in page.get("Items", [])]
        if "LastEvaluatedKey" not in page:
            return rows
        arguments["ExclusiveStartKey"] = page["LastEvaluatedKey"]


def run(query, limit=DEFAULT_LIMIT):
    terms = sorted(set(tokens.words(query)))
    if not terms:
        return []
    found = None
    for term in terms:
        rows = {row["article_id"]: row for row in matches(term)}
        if found is None:
            found = {article_id: dict(row) for article_id, row in rows.items()}
        else:
            found = {article_id: {**row, "score": row["score"] + rows[article_id]["score"]}
                     for article_id, row in found.items() if article_id in rows}
    # Best score first; newer first among equals; article id as the last tie-break.
    ranked = sorted(found.values(), key=lambda row: row["article_id"])
    ranked.sort(key=lambda row: row["published_at"], reverse=True)
    ranked.sort(key=lambda row: row["score"], reverse=True)
    return [{"article_id": row["article_id"], "title": row["title"], "section": row["section"], "url": row["url"],
             "published_at": row["published_at"], "score": row["score"]} for row in ranked[:limit]]


def handle(event):
    query = http.query_param(event, "q", "")
    try:
        limit = max(1, min(MAX_LIMIT, int(http.query_param(event, "limit", str(DEFAULT_LIMIT)))))
    except ValueError:
        raise http.ApiError(400, "invalid_limit")
    results = run(query, limit)
    return http.response(200, {"query": query, "count": len(results), "results": results})
