"""Indexer: the search_terms table and nd-indexer, fed by search-queue."""

import support
from common import config

ORDER = 40
ROLE = "nd-indexer-role"


def deploy() -> None:
    support.ensure_table(config.SEARCH_TABLE, "term", sort="article_id", indexes=[
        {"name": config.TERMS_BY_ARTICLE_INDEX, "key": "article_id", "sort": "term"},
    ])
    role_arn = support.ensure_role(ROLE, support.LAMBDA_TRUST, managed=[support.BASIC_EXECUTION],
                                   inline={"nd-indexer": support.role_policy(ROLE)})
    support.ensure_function(
        config.INDEXER_FUNCTION, role_arn=role_arn, runtime="python3.11", handler="handler.handler",
        code=support.package_service(support.REPO / "services" / "indexer"),
        environment=support.function_environment(), timeout=120, memory=256)
    queue_url = support.client("sqs").get_queue_url(QueueName="search-queue")["QueueUrl"]
    support.ensure_mapping(config.INDEXER_FUNCTION, support.queue_arn(queue_url), batch_size=10)
