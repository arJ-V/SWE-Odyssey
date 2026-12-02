"""The inverted index: one search_terms item per (term, article).

An item carries the article's score for the term and what a result row shows, so a search is one
query per term. Scoring is described in docs/search.md.
"""

from collections import Counter

import tokens
from common import aws, config, ddb, paths

TITLE_WEIGHT = 3      # fields declared `index: boost`
TEXT_WEIGHT = 1       # fields declared `index: yes`
MOBILE_BOOST = 2      # articles with a mobile page rank higher
MAX_ACTIONS = 100     # DynamoDB's limit for one transaction


def term_scores(article):
    """term -> score for one article."""
    scores = Counter()
    for word in tokens.words(article["title"]):
        scores[word] += TITLE_WEIGHT
    text = " ".join([article.get("summary", ""), article["body"], article.get("author", ""),
                     " ".join(article.get("tags", []))])
    for word in tokens.words(text):
        scores[word] += TEXT_WEIGHT
    if article.get("amp_enabled"):
        for word in scores:
            scores[word] *= MOBILE_BOOST
    return dict(scores)


def indexed_rows(article_id):
    """term -> the row the index currently holds for an article (the by-article index)."""
    client, rows = aws.client("dynamodb"), {}
    arguments = dict(TableName=config.SEARCH_TABLE, IndexName=config.TERMS_BY_ARTICLE_INDEX,
                     KeyConditionExpression="article_id = :a", ExpressionAttributeValues={":a": {"S": article_id}})
    while True:
        page = client.query(**arguments)
        for item in page.get("Items", []):
            row = ddb.from_item(item)
            rows[row["term"]] = row
        if "LastEvaluatedKey" not in page:
            return rows
        arguments["ExclusiveStartKey"] = page["LastEvaluatedKey"]


def indexed_terms(article_id):
    """The terms the index currently holds for an article."""
    return sorted(indexed_rows(article_id))


def _transact(actions):
    """Apply index writes, at most MAX_ACTIONS per transaction."""
    client = aws.client("dynamodb")
    for start in range(0, len(actions), MAX_ACTIONS):
        client.transact_write_items(TransactItems=actions[start:start + MAX_ACTIONS])


def _delete(article_id, term):
    return {"Delete": {"TableName": config.SEARCH_TABLE, "Key": {"term": {"S": term}, "article_id": {"S": article_id}}}}


def remove_terms(article_id, terms):
    _transact([_delete(article_id, term) for term in terms])


def replace_article(article):
    """Make the article's index entries exactly those of this document. Returns the number of terms."""
    scores = term_scores(article)
    row = {"article_id": article["article_id"], "title": article["title"], "section": article["section"],
           "published_at": article["published_at"], "url": paths.public_url(paths.article_dir_of(article))}
    wanted = {term: {**row, "term": term, "score": score} for term, score in scores.items()}
    current = indexed_rows(article["article_id"])
    # Only what differs is written, and removals and additions go in together, so a search never
    # sees an article half indexed and indexing an unchanged article again costs one query.
    actions = [_delete(article["article_id"], term) for term in sorted(current) if term not in wanted]
    actions += [{"Put": {"TableName": config.SEARCH_TABLE, "Item": ddb.to_item(item)}}
                for term, item in sorted(wanted.items()) if current.get(term) != item]
    _transact(actions)
    return len(scores)
