"""P6: SES refuses to send from an identity that has not been verified."""
from botocore.exceptions import ClientError
from _probe import TAG, client, finish

ses = client("ses")
message = {"Subject": {"Data": "probe"}, "Body": {"Text": {"Data": "probe"}}}


def send(source):
    try:
        ses.send_email(Source=source, Destination={"ToAddresses": [f"reader-{TAG}@example.invalid"]}, Message=message)
        return "sent"
    except ClientError as exc:
        return exc.response["Error"]["Code"]


unverified = send(f"never-{TAG}@newsdesk.invalid")
ses.verify_email_identity(EmailAddress=f"ok-{TAG}@newsdesk.invalid")
verified = send(f"ok-{TAG}@newsdesk.invalid")
ses.delete_identity(Identity=f"ok-{TAG}@newsdesk.invalid")
removed = send(f"ok-{TAG}@newsdesk.invalid")
finish("P6", unverified == "MessageRejected" and verified == "sent" and removed == "MessageRejected",
       f"unverified sender -> {unverified}; after verify_email_identity -> {verified} (verification is immediate here); "
       f"after delete_identity -> {removed}")
