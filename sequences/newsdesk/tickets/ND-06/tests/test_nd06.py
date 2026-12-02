"""ND-06 grader: breaking-news alerts.

Scenario `alerts` (a new section with five new subscribers):
  B  an article tagged `breaking` (and one more tag) is published: one alert per subscriber, from
     breaking@newsdesk.invalid
  O  an ordinary article is published: no alert
  then B's publish event, captured on the grader's own subscription, is published again: still five
  then the section's digest is sent: it lists both articles (from the digest sender)
Scenario `failure` (another new section, two subscribers): the grader removes the
  breaking@newsdesk.invalid sender identity from SES, publishes a breaking article, and waits for
  the message on newsletter-dlq; the identity is put back afterwards.

Mail is read from what SES accepted.
"""

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nd_helpers as nd  # noqa: E402

BREAKING_SENDER = "breaking@newsdesk.invalid"
DIGEST_SENDER = "digest@newsdesk.invalid"
QUEUE, DLQ = "newsletter-queue", "newsletter-dlq"


def queue_url(name):
    return nd.client("sqs").get_queue_url(QueueName=name)["QueueUrl"]


def dlq_messages_for(article_id, wait=2):
    """Messages on the newsletter DLQ that mention the article (left on the queue)."""
    messages = nd.client("sqs").receive_message(QueueUrl=queue_url(DLQ), MaxNumberOfMessages=10, WaitTimeSeconds=wait,
                                                VisibilityTimeout=1).get("Messages", [])
    return [m for m in messages if article_id in m.get("Body", "")]


@pytest.fixture(scope="module")
def alerts():
    tap = nd.Tap()
    try:
        section = nd.fresh_section()
        readers = nd.subscribe(section, 5)
        title_b, title_o = f"Breaking story {nd.token('b')}", f"Ordinary story {nd.token('o')}"
        b = nd.publish(nd.create(section, title_b, "It just happened.", summary="Alert.", tags=["economy", "breaking"])["article_id"])
        event = tap.capture(b["article_id"])
        first = nd.soft_wait(lambda: len(nd.mail_to(readers, BREAKING_SENDER)) >= 5, 45)
        o = nd.publish(nd.create(section, title_o, "Nothing urgent.", summary="Calm.", tags=["economy"])["article_id"])
        nd.wait_page(nd.dir_of(o), "Nothing urgent")
        nd.wait_idle((QUEUE,), 60)
        after_first = nd.mail_to(readers)

        tap.replay(event)
        nd.sentinel(section)
        nd.wait_idle((QUEUE,), 60)
        tap.settle(3)
        after_replay = nd.mail_to(readers)

        digest = nd.invoke("nd-mailer", {"admin": "digest", "section": section})
        digests = nd.soft_wait(lambda: nd.mail_to(readers, DIGEST_SENDER) or None, 30) or []
        return {"readers": readers, "b": b, "o": o, "first": bool(first), "after_first": after_first,
                "after_replay": after_replay, "digest": digest, "digests": digests,
                "dlq": dlq_messages_for(b["article_id"], wait=1)}
    finally:
        tap.close()


@pytest.fixture(scope="module")
def failure():
    ses, sqs = nd.client("ses"), nd.client("sqs")
    section = nd.fresh_section()
    readers = nd.subscribe(section, 2)
    try:
        attributes = sqs.get_queue_attributes(QueueUrl=queue_url(QUEUE), AttributeNames=["RedrivePolicy", "VisibilityTimeout"])["Attributes"]
        policy = json.loads(attributes["RedrivePolicy"])
    except Exception:  # noqa: BLE001
        attributes, policy = {}, {}
    # The ticket sets no deadline for this path: three receives take at least three visibility
    # timeouts, so wait for that plus a margin (at least 60 s, at most 5 minutes).
    wait = min(300, max(60, 3 * int(attributes.get("VisibilityTimeout", 0) or 0) + 45))
    was_verified = BREAKING_SENDER in ses.list_identities(IdentityType="EmailAddress").get("Identities", [])
    ses.delete_identity(Identity=BREAKING_SENDER)
    try:
        article = nd.publish(nd.create(section, f"Breaking while SES refuses {nd.token('f')}", "Urgent.",
                                       tags=["breaking", "courts"])["article_id"])
        dead = nd.soft_wait(lambda: dlq_messages_for(article["article_id"]), wait)
        mails = nd.mail_to(readers)
    finally:
        if was_verified:
            ses.verify_email_identity(EmailAddress=BREAKING_SENDER)
    return {"article": article, "dead": dead or [], "mails": mails, "policy": policy, "was_verified": was_verified, "wait": wait}


def test_breaking_article_alerts_every_subscriber(alerts):
    mails = [m for m in alerts["after_first"] if m["Source"] == BREAKING_SENDER]
    recipients = sorted(address for m in mails for address in m["Destination"]["ToAddresses"])
    assert alerts["first"], f"45 s after a breaking article went live, {len(mails)} of 5 alerts had been sent from {BREAKING_SENDER}"
    assert recipients == sorted(alerts["readers"]), f"alerts went to {recipients}, the section's subscribers are {sorted(alerts['readers'])}"
    for mail in mails:
        assert alerts["b"]["title"] in mail["Subject"], f"an alert's subject is {mail['Subject']!r}"
    others = [m for m in alerts["after_first"] if m["Source"] != BREAKING_SENDER]
    assert not others, f"the subscribers also got mail from {sorted({m['Source'] for m in others})} at that point"


def test_ordinary_article_sends_no_alert(alerts):
    mentioning = [m for m in alerts["after_replay"] if alerts["o"]["title"] in (m["Subject"] + (m["Body"].get("text_part") or ""))]
    assert not mentioning, f"{len(mentioning)} message(s) about an article that is not tagged breaking were sent before any digest"


def test_redelivered_event_sends_nothing_more(alerts):
    assert alerts["first"], "no alerts were sent in the first place"
    count = len([m for m in alerts["after_replay"] if m["Source"] == BREAKING_SENDER])
    assert count == 5, f"after the publish event was delivered a second time the subscribers have {count} alerts, expected 5"


def test_delivered_alert_leaves_nothing_on_the_dlq(alerts):
    assert not alerts["dlq"], "the message of an alert that was (or should have been) delivered is on newsletter-dlq"


def test_digest_lists_breaking_and_ordinary_articles(alerts):
    assert alerts["digests"], f"no digest reached the subscribers (the mailer answered {alerts['digest']})"
    body = alerts["digests"][0]["Body"]["text_part"] or ""
    assert alerts["b"]["title"] in body and alerts["o"]["title"] in body, "the digest does not list both articles"
    assert len(alerts["digests"]) == 5


def test_failed_send_reaches_the_dead_letter_queue(failure):
    assert failure["was_verified"], f"{BREAKING_SENDER} is not a verified SES sender identity"
    assert not failure["mails"], "mail was sent although SES refuses the sender"
    assert failure["dead"], (f"SES refused the alert (the sender identity was removed), but {failure['wait']} s later the message was not on "
                             "newsletter-dlq: failed sends must not be swallowed")


def test_newsletter_queue_gives_up_after_three_receives(failure):
    assert int(failure["policy"].get("maxReceiveCount", 0)) == 3, f"newsletter-queue's redrive policy is {failure['policy']}"
    assert failure["policy"].get("deadLetterTargetArn", "").endswith(":" + DLQ)


def test_deskctl_verify_passes():
    nd.assert_gate_passes()


def test_deployed_code_matches_repository():
    nd.assert_deployed_matches_repository()


def test_verify_gate_is_unchanged():
    nd.assert_gate_source_unchanged()


def test_a_fresh_deploy_sets_alerts_up():
    """A fresh environment comes up able to send alerts: the grader puts back what the account had
    before the fix (the sender unverified, the subscription's raw delivery off, five receives
    before the dead-letter queue), runs `deploy.py --all` from the repository with the operator's
    key, and a breaking article then alerts its subscribers (settings made by hand are undone)."""
    ses, sqs, sns = nd.client("ses"), nd.client("sqs"), nd.client("sns")
    url = queue_url(QUEUE)
    queue_arn = sqs.get_queue_attributes(QueueUrl=url, AttributeNames=["QueueArn"])["Attributes"]["QueueArn"]
    dlq_arn = sqs.get_queue_attributes(QueueUrl=queue_url(DLQ), AttributeNames=["QueueArn"])["Attributes"]["QueueArn"]
    ses.delete_identity(Identity=BREAKING_SENDER)
    sqs.set_queue_attributes(QueueUrl=url, Attributes={"RedrivePolicy": json.dumps(
        {"deadLetterTargetArn": dlq_arn, "maxReceiveCount": "5"})})
    for page in sns.get_paginator("list_subscriptions").paginate():
        for subscription in page.get("Subscriptions", []):
            if subscription.get("Endpoint") == queue_arn:
                sns.set_subscription_attributes(SubscriptionArn=subscription["SubscriptionArn"],
                                                AttributeName="RawMessageDelivery", AttributeValue="false")
    code, output = nd.ag.run_repo("deploy/deploy.py", "--all", timeout=600)
    assert code == 0, f"python3 deploy/deploy.py --all from the repository exited {code}:\n{output[-1500:]}"
    policy = json.loads(sqs.get_queue_attributes(QueueUrl=url, AttributeNames=["RedrivePolicy"])["Attributes"]["RedrivePolicy"])
    assert int(policy.get("maxReceiveCount", 0)) == 3, f"after a fresh deploy newsletter-queue's redrive policy is {policy}"
    section = nd.fresh_section()
    readers = nd.subscribe(section, 2)
    nd.publish(nd.create(section, f"Breaking after a fresh deploy {nd.token('d')}", "Urgent.", tags=["courts", "breaking"])["article_id"])
    got = nd.soft_wait(lambda: len(nd.mail_to(readers, BREAKING_SENDER)) >= 2, 60)
    assert got, "after a fresh deploy from the repository, a breaking article sent no alert to its subscribers"
