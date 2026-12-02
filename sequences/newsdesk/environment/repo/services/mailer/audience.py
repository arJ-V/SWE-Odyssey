"""Who receives a section's mail: the subscribers table (one item per section and email)."""

from common import aws, config


def subscribers(section):
    client, emails = aws.client("dynamodb"), []
    arguments = dict(TableName=config.SUBSCRIBERS_TABLE, KeyConditionExpression="#section = :s",
                     ExpressionAttributeNames={"#section": "section"}, ExpressionAttributeValues={":s": {"S": section}})
    while True:
        page = client.query(**arguments)
        emails += [item["email"]["S"] for item in page.get("Items", [])]
        if "LastEvaluatedKey" not in page:
            return sorted(emails)
        arguments["ExclusiveStartKey"] = page["LastEvaluatedKey"]
