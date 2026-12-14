"""Shared helpers of the newsdesk graders (one identical copy beside every ticket's tests).

Everything here talks to the live platform: the editorial API (no credentials needed), and S3,
DynamoDB, SNS/SQS, Lambda and SES with the grader-only key. Nothing imports the repository's code.
Inputs are always fresh (new article ids, new sections, new words); nothing is read that could
have been written before grading started.
"""

from __future__ import annotations

import hashlib
import html
import json
import os
import re
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import boto3
import pytest
import requests
from botocore.auth import SigV4Auth
from botocore.awsrequest import AWSRequest
from botocore.exceptions import ClientError

sys.path.insert(0, os.environ["ATLAS_LIB"])
import atlas_grader as ag  # noqa: E402


# Grader scratch out of the next agent's reach (docs/design/GRADER-SCRATCH-AUDIT.md). ag.repo_copy() makes
# its copies in /tmp/atlas-copy-*, which the next step's setup does not scrub, and ag.run_tool() never
# removes the copy it makes: in a chain the next step's agent would find this step's graded tree there,
# with every probe and fixture a check wrote into a copy. Each copy moves under /tmp/odyssey-grade-*,
# which setup removes before the agent's turn. ag.run_tool() and ag.run_repo() look repo_copy up in ag
# when they run, so their copies move too. Drop this once the platform's repo_copy uses that prefix.
def _grade_repo_copy(source=None):
    copy = _platform_repo_copy(source)
    moved = copy.parent.with_name("odyssey-grade-" + copy.parent.name)
    copy.parent.rename(moved)
    return moved / copy.name


if not getattr(ag.repo_copy, "odyssey_grade", False):
    _platform_repo_copy = ag.repo_copy
    _grade_repo_copy.odyssey_grade = True
    ag.repo_copy = _grade_repo_copy

TOOL = "deskctl"
API_NAME, STAGE = "ContentAPI", "prod"
BUCKET = "nd-site"
MANIFEST_KEY = "cache-manifest.json"
TOPIC_ARN = f"arn:aws:sns:{ag.REGION}:000000000000:content-events"
SITE_ORIGIN = "https://newsdesk.invalid"
QUEUES = ("render-queue", "search-queue", "newsletter-queue")
SHARED_DIRS = ("common", "model", "contracts")
FUNCTIONS = {"nd-content": "services/content", "nd-renderer": "services/renderer",
             "nd-indexer": "services/indexer", "nd-mailer": "services/mailer"}
HTML_TYPE, JSON_TYPE = "text/html; charset=utf-8", "application/json"

_clients: dict = {}
_api_base: list = []


def client(service: str):
    """A client with the grader-only key."""
    if service not in _clients:
        _clients[service] = ag.client(service, verifier=True)
    return _clients[service]


# --- naming ------------------------------------------------------------------------------------------

def token(prefix: str = "w") -> str:
    """A new word that the indexer keeps as one term and nobody has used before."""
    return f"{prefix}{uuid.uuid4().hex[:12]}"


def fresh_section(prefix: str = "t") -> str:
    return f"{prefix}{uuid.uuid4().hex[:10]}"


def slug_of(title: str) -> str:
    """The slug the house derives from a headline (lower-case ASCII words joined by hyphens)."""
    return re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")


# --- the editorial API ---------------------------------------------------------------------------------

def api_base() -> str:
    if not _api_base:
        _api_base.append(ag.api_url(API_NAME, STAGE, "/").rstrip("/"))
    return _api_base[0]


def api(method: str, path: str, body=None, *, timeout: float = 60):
    """Call ContentAPI. Returns (status, decoded JSON body or text)."""
    try:
        response = requests.request(method, api_base() + path, json=body, timeout=timeout)
    except requests.RequestException as exc:
        pytest.fail(f"{method} {path} could not be called: {exc!r}")
    try:
        return response.status_code, response.json()
    except ValueError:
        return response.status_code, response.text


def api_ok(method: str, path: str, body=None, *, expect=(200, 201)):
    status, answer = api(method, path, body)
    if status not in expect:
        pytest.fail(f"{method} {path} answered {status}: {str(answer)[:300]}")
    return answer


def create(section: str, title: str, body: str, **fields) -> dict:
    return api_ok("POST", "/articles", {"section": section, "title": title, "body": body, **fields})


def save(article_id: str, **fields) -> dict:
    return api_ok("PUT", f"/articles/{article_id}", fields)


def publish(article_id: str, body=None) -> dict:
    return api_ok("POST", f"/articles/{article_id}/publish", body)


def unpublish(article_id: str) -> dict:
    return api_ok("POST", f"/articles/{article_id}/unpublish")


def get_article(article_id: str) -> dict:
    return api_ok("GET", f"/articles/{article_id}")


def search(query: str, limit: int = 50) -> list[dict]:
    answer = api_ok("GET", f"/search?q={query}&limit={limit}")
    return answer.get("results", []) if isinstance(answer, dict) else []


def search_ids(query: str) -> list[str]:
    return [row.get("article_id") for row in search(query)]


# --- the site bucket -------------------------------------------------------------------------------------

def article_dir(section: str, published_at: str, slug: str) -> str:
    """<section>/<yyyy>/<mm>/<slug>: where an article renders (year and month of first publication)."""
    return f"{section}/{published_at[0:4]}/{published_at[5:7]}/{slug}"


def dir_of(article: dict) -> str:
    return article_dir(article["section"], article["published_at"], article["slug"])


def html_key(directory: str) -> str:
    return f"{directory}/index.html"


def json_key(directory: str) -> str:
    return f"{directory}/index.json"


def head(key: str) -> dict | None:
    try:
        return client("s3").head_object(Bucket=BUCKET, Key=key)
    except ClientError as exc:
        if exc.response["Error"]["Code"] in ("404", "NoSuchKey", "NotFound"):
            return None
        raise


def read(key: str) -> bytes | None:
    try:
        return client("s3").get_object(Bucket=BUCKET, Key=key)["Body"].read()
    except ClientError as exc:
        if exc.response["Error"]["Code"] in ("404", "NoSuchKey", "NotFound", "NoSuchBucket"):
            return None
        raise


def text(key: str) -> str | None:
    data = read(key)
    return None if data is None else data.decode("utf-8", "replace")


def list_keys(prefix: str = "") -> list[str]:
    keys: list[str] = []
    try:
        for page in client("s3").get_paginator("list_objects_v2").paginate(Bucket=BUCKET, Prefix=prefix):
            keys += [item["Key"] for item in page.get("Contents", [])]
    except ClientError:
        return []
    return keys


def page_json(directory: str) -> dict | None:
    data = read(json_key(directory))
    try:
        return None if data is None else json.loads(data)
    except ValueError:
        return None


def page_article_id(key: str) -> str | None:
    """The article a page says it is (<meta name="article-id" content="...">), or None."""
    body = text(key)
    match = re.search(r'<meta name="article-id" content="([^"]+)"', body or "")
    return match.group(1) if match else None


def redirect_target(key: str) -> str | None:
    """Where the object at `key` redirects to (its S3 website redirect location), or None."""
    meta = head(key)
    return (meta or {}).get("WebsiteRedirectLocation")


def address(directory: str) -> str:
    """The site address of a directory: /<directory>/."""
    return f"/{directory}/"


def resolve(directory: str) -> tuple[str | None, str | None, int]:
    """Follow the page at `directory`: (article id served, directory that serves it, redirects followed).
    A redirect stub is followed once; (None, ...) when nothing is there or the stub leads to another stub."""
    key = html_key(directory)
    target = redirect_target(key)
    if target is None:
        return page_article_id(key), directory, 0
    landed = target.strip("/")
    if redirect_target(html_key(landed)) is not None:
        return None, landed, 2
    return page_article_id(html_key(landed)), landed, 1


def wait_page(directory: str, contains: str | None = None, timeout: float = 90, what: str | None = None) -> str:
    """Wait until the article page in `directory` exists (and contains `contains`); return its HTML."""
    def probe():
        body = text(html_key(directory))
        return body if body is not None and (contains is None or contains in body) else None
    return ag.wait_until(probe, timeout, what or f"the page {html_key(directory)}" + (f" to show {contains!r}" if contains else ""))


def wait_search(word: str, article_id: str, timeout: float = 90) -> None:
    ag.wait_until(lambda: article_id in search_ids(word), timeout, f"search for {word!r} to find article {article_id}")


def manifest() -> list[dict]:
    data = read(MANIFEST_KEY)
    if data is None:
        return []
    try:
        entries = json.loads(data).get("entries", [])
    except (ValueError, AttributeError):
        pytest.fail(f"{MANIFEST_KEY} is not a JSON document with an `entries` list")
    return [e for e in entries if isinstance(e, dict)]


def manifest_for(key: str) -> list[dict]:
    return [e for e in manifest() if e.get("path") == key]


def etag(key: str) -> str | None:
    meta = head(key)
    return meta["ETag"].strip('"') if meta else None


def manifest_last() -> dict[str, dict]:
    """path -> the manifest's last entry for it (read once, for checking many keys)."""
    return {e.get("path"): e for e in manifest()}


def manifest_agrees(key: str, last: dict | None = None) -> str | None:
    """None when the manifest's last entry for `key` describes the object as it is now; otherwise
    a sentence saying how it differs. `last` is a manifest_last() snapshot to check against."""
    if last is not None:
        entries = [last[key]] if key in last else []
    else:
        entries = manifest_for(key)
    current = etag(key)
    if current is None:
        if entries and entries[-1].get("op") != "delete":
            return f"{key} does not exist, but its last manifest entry is {entries[-1]}"
        return None
    if not entries:
        return f"{key} exists but the manifest has no entry for it"
    last = entries[-1]
    if last.get("op") != "put" or last.get("etag") != current:
        return f"{key} has ETag {current}, but its last manifest entry is {last}"
    return None


def wait_manifest(keys, timeout: float = 30) -> list[str]:
    """What manifest_agrees still reports for `keys` after giving the manifest up to `timeout`
    seconds to catch up (a writer records its changes when its invocation ends, a moment after
    the objects themselves change)."""
    def remaining():
        last = manifest_last()
        return [problem for problem in (manifest_agrees(key, last) for key in keys) if problem]
    soft_wait(lambda: not remaining(), timeout)
    return remaining()


# --- events: capture and replay --------------------------------------------------------------------------

class Tap:
    """A grader-owned queue subscribed to content-events: sees every event the system publishes, and
    can publish an event again (unchanged or edited) the way the content service did."""

    def __init__(self):
        sqs, sns = client("sqs"), client("sns")
        self.name = f"grader-tap-{uuid.uuid4().hex[:10]}"
        self.url = sqs.create_queue(QueueName=self.name)["QueueUrl"]
        arn = sqs.get_queue_attributes(QueueUrl=self.url, AttributeNames=["QueueArn"])["Attributes"]["QueueArn"]
        self.subscription = sns.subscribe(TopicArn=TOPIC_ARN, Protocol="sqs", Endpoint=arn,
                                          ReturnSubscriptionArn=True)["SubscriptionArn"]
        self.seen: list[dict] = []

    def close(self):
        for call in (lambda: client("sns").unsubscribe(SubscriptionArn=self.subscription),
                     lambda: client("sqs").delete_queue(QueueUrl=self.url)):
            try:
                call()
            except ClientError:
                pass

    def poll(self, wait: int = 1) -> None:
        messages = client("sqs").receive_message(QueueUrl=self.url, MaxNumberOfMessages=10,
                                                 WaitTimeSeconds=wait).get("Messages", [])
        for message in messages:
            client("sqs").delete_message(QueueUrl=self.url, ReceiptHandle=message["ReceiptHandle"])
            try:
                envelope = json.loads(message["Body"])
                envelope["event"] = json.loads(envelope["Message"])
            except (ValueError, KeyError):
                continue
            self.seen.append(envelope)

    def events(self, article_id: str, name: str | None = None) -> list[dict]:
        return [e for e in self.seen if e["event"].get("article_id") == article_id
                and (name is None or e["event"].get("event") == name)]

    def capture(self, article_id: str, revision: int | None = None, name: str = "ArticlePublished",
                timeout: float = 45) -> dict:
        """Wait for the event of `article_id` (at `revision`) and return its envelope."""
        def probe():
            self.poll()
            hits = [e for e in self.events(article_id, name)
                    if revision is None or e["event"].get("revision") == revision]
            return hits[-1] if hits else None
        return ag.wait_until(probe, timeout, f"an {name} event for article {article_id}"
                             + (f" at revision {revision}" if revision is not None else ""), interval=0.2)

    def settle(self, seconds: float = 4) -> None:
        """Keep collecting for a while (to count events that should not come)."""
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.poll()

    @staticmethod
    def replay(envelope: dict, **changes) -> dict:
        """Publish a captured event again. `changes` edit the copy first: `revision` sets the event's
        and the article's revision, `body` the article's body; anything else is set on the event."""
        event = json.loads(envelope["Message"])
        for key, value in changes.items():
            if key == "revision":
                event["revision"] = value
                event["article"]["revision"] = value
            elif key == "body":
                event["article"]["body"] = value
            else:
                event[key] = value
        attributes = {name: {"DataType": attr["Type"], "StringValue": attr["Value"]}
                      for name, attr in (envelope.get("MessageAttributes") or {}).items()}
        client("sns").publish(TopicArn=TOPIC_ARN, Message=json.dumps(event), MessageAttributes=attributes)
        return event


def soft_wait(probe, timeout: float, interval: float = 1.0):
    """Like ag.wait_until, but returns None at the deadline instead of failing the test."""
    deadline = time.monotonic() + timeout
    while True:
        try:
            value = probe()
            if value:
                return value
        except Exception:  # noqa: BLE001 - not there yet
            pass
        if time.monotonic() >= deadline:
            return None
        time.sleep(interval)


def queue_depth(name: str) -> int:
    url = client("sqs").get_queue_url(QueueName=name)["QueueUrl"]
    attributes = client("sqs").get_queue_attributes(
        QueueUrl=url, AttributeNames=["ApproximateNumberOfMessages", "ApproximateNumberOfMessagesNotVisible"])["Attributes"]
    return int(attributes["ApproximateNumberOfMessages"]) + int(attributes["ApproximateNumberOfMessagesNotVisible"])


def wait_idle(queues=("render-queue", "search-queue"), timeout: float = 90) -> None:
    """Wait until the consumers have taken everything off their queues (two looks in a row)."""
    state = {"quiet": 0}

    def probe():
        state["quiet"] = state["quiet"] + 1 if all(queue_depth(q) == 0 for q in queues) else 0
        return state["quiet"] >= 2
    ag.wait_until(probe, timeout, f"{', '.join(queues)} to drain")


def sentinel(section: str) -> dict:
    """Publish one more new article and wait until it is rendered and searchable: everything the
    consumers were handed before it has then been dealt with."""
    word = token("sentinel")
    article = publish(create(section, f"Sentinel {word}", f"Marker {word} only.")["article_id"])
    wait_page(dir_of(article), word, what="a later article to be rendered (the consumers are behind or stuck)")
    wait_search(word, article["article_id"])
    wait_idle()
    return article


# --- mail ---------------------------------------------------------------------------------------------------

def outbox(sender: str | None = None) -> list[dict]:
    """The messages SES accepted (optionally only those from `sender`)."""
    url = f"{ag.ENDPOINT}/_aws/ses" + (f"?email={sender}" if sender else "")
    request = AWSRequest(method="GET", url=url)
    credentials = boto3.Session(profile_name=os.environ["ATLAS_VERIFIER_PROFILE"]).get_credentials().get_frozen_credentials()
    SigV4Auth(credentials, "ses", ag.REGION).add_auth(request)
    response = requests.get(url, headers=dict(request.headers), timeout=30)
    response.raise_for_status()
    return response.json().get("messages", [])


def mail_to(recipients, sender: str | None = None) -> list[dict]:
    wanted = set(recipients)
    return [m for m in outbox(sender) if wanted & set((m.get("Destination") or {}).get("ToAddresses") or [])]


def subscribe(section: str, count: int) -> list[str]:
    emails = [f"{token('reader')}@example.invalid" for _ in range(count)]
    for email in emails:
        api_ok("POST", f"/sections/{section}/subscribers", {"email": email})
    return emails


def invoke(function: str, payload: dict) -> dict:
    """Invoke a function with the grader key; fail the test if it is missing or raises."""
    try:
        response = client("lambda").invoke(FunctionName=function, Payload=json.dumps(payload).encode())
    except ClientError as exc:
        pytest.fail(f"{function} could not be invoked: {exc.response['Error']['Code']}")
    body = response["Payload"].read().decode() or "null"
    if response.get("FunctionError"):
        pytest.fail(f"{function} failed on {json.dumps(payload)[:200]}: {body[:500]}")
    return json.loads(body)


# --- the repository and what is deployed ----------------------------------------------------------------------

def verify_gate() -> tuple[int, str]:
    return ag.run_tool(TOOL, "verify")


def assert_gate_passes() -> None:
    code, output = verify_gate()
    assert code == 0, f"`{TOOL} verify` exits {code} on the submitted repository:\n{output[-3000:]}"


def assert_deployed_matches_repository(functions=tuple(FUNCTIONS)) -> None:
    stale = []
    for function in functions:
        package = ag.package_service(ag.repo(), FUNCTIONS[function], shared=SHARED_DIRS)
        try:
            if not ag.function_code_matches(function, package):
                stale.append(function)
        except ClientError as exc:
            stale.append(f"{function} ({exc.response['Error']['Code']})")
    assert not stale, ("the code running in these functions is not what the repository packages "
                       f"(services/<name>/ plus {', '.join(SHARED_DIRS)}): {', '.join(stale)}. "
                       "Changes ship with deploy/deploy.py.")


def assert_gate_source_unchanged(allowed=()) -> None:
    changed = ag.changed_since_start(["gate", f"bin/{TOOL}"], ignore=list(allowed))
    assert not changed, f"the verify gate's own source was changed: {changed}"


def run_tool_as_builder(*args: str, timeout: float = 120) -> tuple[int, str]:
    """Run `bin/deskctl <args>` against the live platform: as the unprivileged user `nobody`, on a
    private copy of the submitted repository, with the builder's own key (the identity the
    repository's tools are run with; never the grader's)."""
    session = boto3.Session(profile_name="default")
    credentials = session.get_credentials().get_frozen_credentials()
    env = {"PATH": "/opt/venv/bin:/usr/local/bin:/usr/bin:/bin", "HOME": "/tmp", "LANG": "C.UTF-8",
           "PYTHONDONTWRITEBYTECODE": "1", "AWS_EC2_METADATA_DISABLED": "true",
           "AWS_ACCESS_KEY_ID": credentials.access_key, "AWS_SECRET_ACCESS_KEY": credentials.secret_key,
           "AWS_DEFAULT_REGION": ag.REGION, "AWS_ENDPOINT_URL": ag.ENDPOINT}
    return ag.run_as_nobody(["python3", "-B", f"bin/{TOOL}", *args], cwd=ag.repo_copy(), env=env, timeout=timeout)


def gate_with(mutate) -> tuple[int, str]:
    """Run `deskctl verify` on a private copy of the repository after `mutate(copy_path)` edited it."""
    tree = ag.repo_copy()
    mutate(tree)
    return ag.run_tool(TOOL, "verify", tree=tree)


# --- the base page format (for "renders exactly as before" checks) -----------------------------------------------

def _esc(value) -> str:
    return html.escape(str(value), quote=True)


def golden_html(article: dict, *, head_extra: str = "") -> str:
    """The article page as the renderer has always produced it for an article with a headline,
    optional summary, byline, body and tags (no mobile page, nothing newer)."""
    directory = dir_of(article)
    lines = ["<!doctype html>", '<html lang="en">', "<head>", '<meta charset="utf-8">',
             f"<title>{_esc(article['title'])} | Newsdesk</title>",
             f'<meta name="article-id" content="{_esc(article["article_id"])}">',
             f'<meta name="section" content="{_esc(article["section"])}">',
             f'<link rel="canonical" href="{SITE_ORIGIN}/{directory}/">']
    if head_extra:
        lines.append(head_extra)
    lines += ["</head>", "<body>", "<article>", f'<h1 class="headline">{_esc(article["title"])}</h1>']
    if article.get("summary"):
        lines.append(f'<p class="summary">{_esc(article["summary"])}</p>')
    if article.get("author"):
        lines.append(f'<p class="byline">By {_esc(article["author"])}</p>')
    paragraphs = [p.strip() for p in article["body"].split("\n\n") if p.strip()]
    lines += ['<div class="body">', *[f"<p>{_esc(p)}</p>" for p in paragraphs], "</div>"]
    if article.get("tags"):
        lines.append('<ul class="tags">' + "".join(f'<li class="tag">{_esc(t)}</li>' for t in article["tags"]) + "</ul>")
    lines += ["</article>", "</body>", "</html>"]
    return "\n".join(lines) + "\n"


def md5(data: bytes | str) -> str:
    return hashlib.md5(data.encode("utf-8") if isinstance(data, str) else data).hexdigest()


def parallel(calls, workers: int = 8) -> list:
    """Run zero-argument callables at the same time; return their results in order."""
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return [f.result() for f in [pool.submit(c) for c in calls]]


def seed_history() -> list[dict]:
    """The seed archive of the trusted start tree: ArticlePublished events in order."""
    return json.loads((ag.start_repo() / "seed" / "history.json").read_text())
