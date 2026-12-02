"""The addresses newsdesk mail is sent from, and the one call that sends."""

from common import aws

DIGEST_SENDER = "digest@newsdesk.invalid"
BREAKING_SENDER = "breaking@newsdesk.invalid"


def send(sender, recipient, subject, body):
    aws.client("ses").send_email(
        Source=sender, Destination={"ToAddresses": [recipient]},
        Message={"Subject": {"Data": subject, "Charset": "UTF-8"}, "Body": {"Text": {"Data": body, "Charset": "UTF-8"}}})
