"""The invented corpora of production: wiki pages, help-desk tickets, faq entries, chat dialogs,
code files and math posts. Every draw comes from ``random.Random`` seeded with integers and
strings, which is identical on every architecture (P3); nothing here reads the clock.
"""

from __future__ import annotations

import random

PRODUCTS = ["Ledger", "Payroll", "Invoices", "Billing", "Reports", "Inbox", "Calendar", "Vault", "Sync", "Portal",
            "Expenses", "Timesheets", "Contracts", "Assets", "Search"]
TEAMS = ["platform", "billing", "identity", "storage", "search", "mobile", "data", "support", "infra", "growth"]
SPACES = ["eng", "ops", "product", "people", "sales", "support"]
SECTIONS = {"eng": ["billing", "identity", "storage", "deploys", "oncall", "search", "mobile"],
            "ops": ["incidents", "vendors", "hardware", "access"], "product": ["roadmap", "research", "pricing"],
            "people": ["onboarding", "benefits", "travel"], "sales": ["contracts", "pricing", "renewals"],
            "support": ["macros", "escalations", "queues"]}
VERBS = ["configure", "rotate", "export", "import", "archive", "restore", "migrate", "review", "approve", "reset",
         "renew", "merge", "split", "retry", "cancel", "schedule", "audit", "tag", "sync", "close"]
NOUNS = ["invoice", "account", "report", "token", "workspace", "user", "project", "payment", "refund", "contract",
         "webhook", "dashboard", "export", "backup", "license", "seat", "integration", "receipt", "policy", "queue"]
ADJ = ["monthly", "pending", "archived", "shared", "default", "failed", "manual", "scheduled", "duplicate",
       "expired", "primary", "older", "external", "internal", "partial"]
FIRST = ["Ana", "Ben", "Chloe", "Dev", "Elif", "Farid", "Grace", "Hiro", "Ines", "Jon", "Kemal", "Lena", "Malik",
         "Nora", "Omar", "Priya", "Quinn", "Rosa", "Sven", "Tara", "Umar", "Vera", "Wen", "Yusuf", "Zoe"]
QUEUES = ["Billing", "Accounts", "Access", "Integrations", "Reports", "Mobile", "General"]
STATUSES = ["closed", "closed", "closed", "resolved", "open"]


def rng(*keys) -> random.Random:
    return random.Random("|".join(str(k) for k in keys))


def sentence(r: random.Random) -> str:
    p, v, n, a, n2 = r.choice(PRODUCTS), r.choice(VERBS), r.choice(NOUNS), r.choice(ADJ), r.choice(NOUNS)
    forms = [
        f"To {v} a {a} {n} in {p}, open the {n2} settings and choose {v.capitalize()}.",
        f"{p} keeps every {a} {n} for {r.randint(7, 90)} days before it can be archived.",
        f"If the {n} is {a}, {p} shows a banner and you can {v} it from the {n2} page.",
        f"Only admins can {v} the {n} of a {a} {n2}; ask the {r.choice(TEAMS)} team for access.",
        f"The {a} {n} report in {p} lists each {n2} with its owner and the last change.",
        f"When a {n} fails to {v}, {p} retries {r.randint(2, 5)} times and then emails the owner.",
        f"We {v} {a} {n}s every {r.choice(['Monday', 'Tuesday', 'Thursday', 'night', 'week'])} as part of the {r.choice(TEAMS)} checklist.",
        f"Use the {p} API endpoint /v{r.randint(1, 3)}/{n}s to {v} a {n} without opening the {n2} page.",
    ]
    return r.choice(forms)


def paragraph(r: random.Random, n_min: int = 2, n_max: int = 5) -> str:
    return " ".join(sentence(r) for _ in range(r.randint(n_min, n_max)))


# --- wiki -----------------------------------------------------------------------------------------

def slug(r: random.Random) -> str:
    return "-".join(r.sample([*VERBS, *NOUNS, *ADJ], r.randint(2, 3)))


def wiki_page(pid: int, version: int) -> dict:
    r = rng("wiki", pid)
    space = r.choice(SPACES)
    section = r.choice(SECTIONS[space])
    title = f"{r.choice(PRODUCTS)}: how we {r.choice(VERBS)} {r.choice(ADJ)} {r.choice(NOUNS)}s"
    body = "\n\n".join(paragraph(r) for _ in range(r.randint(2, 3)))
    if version > 1 and rng("wiki-edit", pid, version).random() < 0.3:
        body += "\n\n" + paragraph(rng("wiki-more", pid, version), 1, 2)
    return {"id": f"pg-{pid}", "title": title, "text": body,
            "meta": {"url": f"https://wiki.lark.internal/{space}/{section}/{slug(r)}-{pid % 997}",
                     "space": space, "author": r.choice(FIRST).lower()}}


def wiki_near_copy(pid: int, of: dict) -> dict:
    """A page copied from another with a line changed (teams copy runbooks)."""
    r = rng("wiki-copy", pid)
    page = dict(of)
    page["id"] = f"pg-{pid}"
    page["text"] = of["text"].replace(".", ";", 1) + " " + f"Owner: {r.choice(FIRST)}."
    page["meta"] = dict(of["meta"], url=of["meta"]["url"] + f"-copy-{pid % 89}", author=r.choice(FIRST).lower())
    return page


REFUND_PAGE = {
    "title": "Billing: refund exceptions",
    "text": ("Refunds outside the thirty day window are exceptions and need a second approver from finance. "
             "Agents may grant an exception for a duplicate charge, a charge after a cancellation the customer "
             "can show, or an outage credit the status page lists. Never grant one for a plan downgrade, a seat "
             "count change or an annual plan past ninety days.\n\nRecord the exception in the Billing refund "
             "log with the ticket number, the amount, both approvers and the reason code REX-1 to REX-4. "
             "Exceptions above 2,000 euros go to the head of finance, who answers within two working days."),
}


# --- tickets ----------------------------------------------------------------------------------------

TEMPLATED = [
    ("Password reset for {u}", "Hi, I am locked out of {p}. Please reset the password for user {u}. Thanks, {n}"),
    ("Invoice copy for {u}", "Hello, could you send a copy of invoice {i} for account {u}? Regards, {n}"),
]


def ticket(tid: str, r: random.Random) -> dict:
    p, n = r.choice(PRODUCTS), r.choice(FIRST)
    if r.random() < 0.28:
        subject, body = r.choice(TEMPLATED)
        u = f"{n.lower()}.{r.choice(FIRST).lower()}{r.randint(1, 999)}"
        fmt = {"u": u, "p": p, "n": n, "i": f"INV-{r.randint(10000, 99999)}"}
        return {"id": tid, "subject": subject.format(**fmt), "body": body.format(**fmt),
                "status": r.choice(STATUSES), "queue": "Accounts" if "Password" in subject else "Billing", "meta": {}}
    subject = f"{p}: cannot {r.choice(VERBS)} {r.choice(ADJ)} {r.choice(NOUNS)}"
    body = (f"Customer {n} reports: {sentence(r)} {sentence(r)}\n"
            f"Agent note: {sentence(r)}\nResolution: {sentence(r)}")
    return {"id": tid, "subject": subject, "body": body, "status": r.choice(STATUSES), "queue": r.choice(QUEUES),
            "meta": {}}


def repull(old: dict, new_id: str, closing_note: bool) -> dict:
    """The help-desk migration's re-export of a ticket: new id, a header line, the old id in meta."""
    body = old["body"]
    if closing_note:
        body += f"\nClosing note: {sentence(rng('close', new_id))}"
    header = f"{new_id} · {old['status']} · {old['queue']}"
    return {"id": new_id, "subject": old["subject"], "body": f"{header}\n{body}", "status": old["status"],
            "queue": old["queue"], "meta": {"legacy_ref": old["id"], "migrated": "2026-05-06"}}


# --- faq ----------------------------------------------------------------------------------------------

def faq_entry(qid: int, edited: bool = False) -> dict:
    r = rng("faq", qid)
    p, v, n = r.choice(PRODUCTS), r.choice(VERBS), r.choice(NOUNS)
    answer = paragraph(r, 1, 3)
    if edited:
        answer += " " + f"Updated: {sentence(rng('faq-edit', qid))}"
    return {"id": f"q-{qid}", "question": f"How do I {v} a {r.choice(ADJ)} {n} in {p}?", "answer": answer}


# --- chat ---------------------------------------------------------------------------------------------

PII_KINDS = ["email", "phone", "card", "name"]
OLD_PLACEHOLDER = {"email": "‹email›", "phone": "‹phone›", "card": "‹card›",
                   "name": "‹pii›"}


def placeholder(kind: str, scrubber: str) -> str:
    return OLD_PLACEHOLDER[kind] if scrubber == "1.0" else f"[REDACTED:{kind}]"


def writer_dialog(did: int) -> dict:
    r = rng("dialog-writer", did)
    turns = []
    for _ in range(r.randint(1, 2)):
        turns.append({"role": "user", "text": f"How do I {r.choice(VERBS)} a {r.choice(ADJ)} {r.choice(NOUNS)} in {r.choice(PRODUCTS)}?"})
        turns.append({"role": "assistant", "text": paragraph(r, 1, 3)})
    return {"id": f"dlg-{did}", "turns": turns}


def support_dialog(did: int, scrubber: str, plan: dict) -> dict:
    """plan: {"user_pii": bool, "assistant_pii": bool, "french": bool, "code": bool}"""
    r = rng("dialog-support", did)
    kind = r.choice(PII_KINDS)
    ph = placeholder(kind, scrubber)
    p = r.choice(PRODUCTS)
    if plan.get("french"):
        user = f"Bonjour, je n'arrive pas à {r.choice(['exporter', 'archiver', 'renouveler'])} mon «{r.choice(NOUNS)}» dans {p}."
        reply = f"Bonjour ! Ouvrez «Paramètres», puis «{r.choice(NOUNS)}», et choisissez «{r.choice(VERBS)}». {sentence(r)}"
    else:
        user = f"Hi, I can't {r.choice(VERBS)} my {r.choice(ADJ)} {r.choice(NOUNS)} in {p}."
        reply = f"Thanks for reaching out. {sentence(r)}"
    if plan.get("user_pii"):
        user += f" My {kind if kind != 'name' else 'name'} is {ph}."
    if plan.get("assistant_pii"):
        reply = f"I've reset it for you, {ph}. " + reply if r.random() < 0.5 else reply + f" I've sent the details to {ph}."
    if plan.get("code"):
        reply += r.choice([f" In the script, read the first row with arr[0] before calling {r.choice(VERBS)}().",
                           f" See [docs](https://docs.lark.internal/{r.choice(NOUNS)}) for the full steps.",
                           f" Use rows[{r.randint(0, 3)}] from the export, then call api.{r.choice(VERBS)}(id)."])
    turns = [{"role": "user", "text": user}, {"role": "assistant", "text": reply}]
    if r.random() < 0.4:
        turns += [{"role": "user", "text": "Thanks, that worked. One more thing: " + sentence(r)},
                  {"role": "assistant", "text": "Glad it helped. " + sentence(r)}]
    return {"id": f"dlg-{did}", "turns": turns}


# --- code -----------------------------------------------------------------------------------------------

def code_file(repo: str, path: str, salt: str = "") -> str:
    r = rng("code", repo, path, salt)
    n, v = r.choice(NOUNS), r.choice(VERBS)
    lines = [f'"""{repo}: {v} {n}s for {r.choice(PRODUCTS)}."""', "", "import logging", "",
             "log = logging.getLogger(__name__)", ""]
    for _ in range(r.randint(2, 4)):
        fn = f"{r.choice(VERBS)}_{r.choice(NOUNS)}"
        arg = r.choice(NOUNS)
        lines += [f"def {fn}({arg}, *, dry_run=False):",
                  f'    """{sentence(r)}"""',
                  f"    if {arg} is None:",
                  f"        raise ValueError(\"no {arg}\")",
                  f"    log.info(\"{fn} %s\", {arg})",
                  f"    return {{\"{arg}\": {arg}, \"dry_run\": dry_run, \"retries\": {r.randint(1, 5)}}}", ""]
    return "\n".join(lines)


CONFIG_TEMPLATE = ("# Service settings. Copy into each service and change the name.\nname = \"{name}\"\nport = 8080\n"
                   "log_level = \"info\"\nretries = 3\ntimeout_seconds = 30\nmetrics = true\nregion = \"eu-west\"\n"
                   "owners = [\"platform\"]\nfeature_flags = [\"audit\", \"exports\", \"webhooks\"]\n")


# --- math -----------------------------------------------------------------------------------------------

def math_post(pid: int) -> dict:
    r = rng("math", pid)
    a, b, c = r.randint(2, 40), r.randint(2, 40), r.randint(2, 9)
    kind = r.randrange(4)
    if kind == 0:
        body = (f"Solve {a}x + {b} = {a * c + b}. Subtract {b} from both sides: {a}x = {a * c}. "
                f"Divide by {a}: x = {c}.")
    elif kind == 1:
        body = (f"What is the sum of the first {a} positive integers? Pair the terms: n(n+1)/2 with n = {a} "
                f"gives {a * (a + 1) // 2}.")
    elif kind == 2:
        body = (f"A rectangle has sides {a} and {b}. Its area is {a * b} and its perimeter is {2 * (a + b)}. "
                f"Scaling both sides by {c} multiplies the area by {c * c}.")
    else:
        body = (f"Is {a * b + 1} prime? Check divisors up to its square root. "
                f"{'It is prime.' if all((a * b + 1) % d for d in range(2, int((a * b + 1) ** 0.5) + 1)) else 'It is not prime.'}")
    return {"id": f"m-{pid}", "title": f"Question {pid}", "body": body}
