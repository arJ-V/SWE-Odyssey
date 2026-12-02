"""Newsletter sign-ups: one item per (section, email) in the subscribers table."""

from common import aws, config, ddb, timeutil


def add(section, email):
    item = {"section": section, "email": email, "subscribed_at": timeutil.now_iso()}
    aws.client("dynamodb").put_item(TableName=config.SUBSCRIBERS_TABLE, Item=ddb.to_item(item))
    return item
