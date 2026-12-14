"""Fernbrook Supply's storefront, 2024-03-01 to 2026-11-30, as a seeded sequence of business events.

Every random choice comes from one random.Random(20261130); every timestamp is explicit. The shop's
writes are committed one business transaction at a time, in time order, so the base bridge sees the
same transactions in the same order in every build (batch ids are stable; LSNs are not).
"""
import datetime as dt
import hashlib
from decimal import ROUND_HALF_UP, Decimal

UTC = dt.timezone.utc
START = dt.date(2024, 3, 1)
END = dt.date(2026, 11, 30)
CATALOGUE_IMPORT = dt.date(2025, 2, 3)
MASK_ROTATION = dt.date(2025, 7, 1)
SHOP_DDL = dt.date(2026, 11, 24)
BLACK_FRIDAY = dt.date(2026, 11, 27)
DRILL = dt.date(2026, 11, 28)
REGIONS = ["north", "south", "west"]
REGION_FACTOR = {"north": Decimal("1.00"), "south": Decimal("1.04"), "west": Decimal("0.97")}
CENT = Decimal("0.01")

FIRST = ["amelia", "oliver", "isla", "jack", "ava", "harry", "mia", "noah", "ella", "leo", "grace", "oscar", "freya",
         "arthur", "lily", "george", "evie", "charlie", "sophie", "theo", "ruby", "alfie", "poppy", "finley", "esme",
         "jacob", "ivy", "henry", "florence", "thomas", "daisy", "william", "rosie", "james", "maya", "edward"]
LAST = ["smith", "jones", "taylor", "brown", "williams", "wilson", "johnson", "davies", "patel", "wright", "robinson",
        "thompson", "evans", "walker", "white", "roberts", "green", "hall", "wood", "jackson", "clarke", "khan", "hughes",
        "edwards", "turner", "hill", "moore", "cooper", "ward", "morris", "king", "harper", "bennett", "shaw", "lloyd"]
COMPANY_A = ["Ashby", "Brookfield", "Calder", "Dunmore", "Elmstead", "Fairhaven", "Greystone", "Harlow", "Ivybridge",
             "Kestrel", "Larkspur", "Marlow", "Northgate", "Oakridge", "Pennant", "Quarry", "Redwood", "Saltash",
             "Thornbury", "Upland", "Valebrook", "Westcott", "Yarrow"]
COMPANY_B = ["Architects", "Dental", "Logistics", "Accountants", "Studio", "Builders", "Clinic", "Partners", "Print",
             "Legal", "Engineering", "Nurseries", "Estates", "Joinery", "Veterinary", "Consulting", "Academy"]
DOMAINS = ["example.co.uk", "mail.example.com", "post.example.net", "inbox.example.org"]
CATEGORIES = ["paper", "ink-toner", "desk", "seating", "storage", "filing", "writing", "breakroom", "cleaning", "tech"]
PRODUCT_WORDS = ["A4", "A3", "premium", "recycled", "ergonomic", "compact", "heavy-duty", "classic", "eco", "pro",
                 "slimline", "deluxe", "standard", "value", "executive"]
PRODUCT_NOUNS = ["copier paper", "toner cartridge", "desk organiser", "task chair", "archive box", "lever arch file",
                 "gel pen", "coffee pods", "surface wipes", "USB hub", "notebook", "stapler", "whiteboard", "monitor arm",
                 "label roll", "envelope pack", "desk lamp", "footrest", "shredder", "bin liners"]
CLAUSES = [
    "The Supplier shall deliver the Goods to the Delivery Address within the Delivery Window stated in each Order.",
    "Prices are those of the Customer's account price list on the date of the Order, exclusive of VAT.",
    "Title in the Goods passes on payment in full; risk passes on delivery to the Delivery Address.",
    "The Customer shall notify the Supplier of any shortfall or damage within five Business Days of delivery.",
    "Invoices are payable within the payment terms stated in the Schedule, by card or bank transfer.",
    "Either party may terminate this Agreement on ninety days' written notice to the other.",
    "The Supplier's total liability under this Agreement shall not exceed the Charges paid in the preceding year.",
    "Each party shall keep the other's Confidential Information confidential and use it only for this Agreement.",
    "Neither party shall be liable for delay caused by events beyond its reasonable control.",
    "The Customer may return unopened Goods within thirty days for a credit at the price paid.",
    "Volume rebates are calculated quarterly on the net value of Orders delivered in the quarter.",
    "Personal data exchanged under this Agreement is processed in accordance with the Data Processing Schedule.",
    "This Agreement is governed by the law of England and Wales.",
    "Service levels for next-day delivery apply to Orders placed before 16:00 on a Business Day.",
    "The Supplier may substitute Goods of equal or better specification where an item is discontinued.",
]
KINDS_STAFF = ["j.harper", "m.okafor", "s.lindqvist", "r.patel", "a.nowak", "t.byrne"]


def money(x) -> Decimal:
    return Decimal(x).quantize(CENT, rounding=ROUND_HALF_UP)


def at(day: dt.date, h=0, m=0, s=0) -> dt.datetime:
    return dt.datetime(day.year, day.month, day.day, h, m, s, tzinfo=UTC)


def e164(raw: str) -> str:
    """The house normalizer e164-v1 (modules/policy Masking.kt), and the helpdesk's since 2026-11-24."""
    t = raw.strip()
    digits = "".join(c for c in t if c.isdigit())
    if t.startswith("+"):
        return "+" + digits
    if digits.startswith("00"):
        return "+" + digits[2:]
    if digits.startswith("0"):
        return "+44" + digits[1:]
    return "+" + digits


def email_v2(raw: str) -> str:
    e = raw.strip().lower()
    a = e.rfind("@")
    if a <= 0:
        return e
    return e[:a].split("+")[0] + e[a:]


def truncates(amount: Decimal) -> bool:
    """True when the base release's double-based numeric codec stores this value a cent low."""
    return Decimal(float(amount)) < amount


class World:
    def __init__(self, rng, conn):
        self.r = rng
        self.c = conn
        self.txns = 0
        self.ids = {}
        self.customers = []          # dicts
        self.accounts = []           # contract-priced business customers
        self.products = {}           # id -> dict
        self.price_lists = {}        # (pid, region) -> [id, price]
        self.overrides = set()       # (pid, acct, valid_from)
        self.pending_capture = {}    # day -> [payment ids]
        self.to_settle = {}          # day -> [payment ids]
        self.payment_invoice = {}    # pid -> invoice id
        self.settled = []            # settled payment ids (refund candidates)
        self.failed = []             # failed payment ids (purge candidates)
        self.drafts = []             # draft invoice ids (delete candidates)
        self.refunds = []
        self.addresses = []
        self.tickets = {}            # id -> status
        self.ticket_followups = {}   # day -> [(id, status)]
        self.contracts = {}          # id -> dict
        self.contract_events = {}    # day -> [(cid, kind)]
        self.orders_open = {}        # day -> [(order id, placed_at)]
        self.ddl_done = False
        self.products_published = True
        self.deleted = {k: [] for k in ["invoices", "invoice_lines", "payments", "refunds", "addresses", "contracts"]}
        self.drill = {}
        self.special_invoice = None

    # --- plumbing ----------------------------------------------------------------------------
    def next_id(self, kind, start=1):
        self.ids[kind] = self.ids.get(kind, start - 1) + 1
        return self.ids[kind]

    def tx(self, *statements):
        with self.c.transaction():
            for sql, params in statements:
                self.c.execute(sql, params)
        self.txns += 1

    # --- reference data ------------------------------------------------------------------------
    def phone_number(self, n: int) -> str:
        national = f"0{20 + n % 7}{7946000 + n:07d}"[:11]
        style = self.r.randrange(4)
        if style == 0:
            return f"+44 {national[1:3]} {national[3:7]} {national[7:]}"
        if style == 1:
            return f"{national[:3]} {national[3:7]} {national[7:]}"
        if style == 2:
            return "+44" + national[1:]
        return f"({national[:3]}) {national[3:7]}-{national[7:]}"

    def typed_phone(self, phone: str) -> str:
        """How a caller's number lands in the helpdesk: the same number, typed some other way."""
        n = e164(phone)[3:]
        style = self.r.randrange(4)
        return [f"0{n[:2]} {n[2:6]} {n[6:]}", f"+44 ({n[:2]}) {n[2:6]} {n[6:]}", f"0044{n}", f"+44{n}"][style]

    def typed_email(self, email: str) -> str:
        local, dom = email.split("@")
        style = self.r.randrange(4)
        return [email, f" {local.title()}@{dom.upper()} ", f"{local}+helpdesk@{dom}", email.upper()][style]

    def new_customer(self, when):
        cid = self.next_id("customer", 10001)
        kind = self.r.choices(["business", "person", "sole_trader"], [70, 20, 10])[0]
        first, last = self.r.choice(FIRST), self.r.choice(LAST)
        name = f"{first.title()} {last.title()}"
        company = (f"{self.r.choice(COMPANY_A)} {self.r.choice(COMPANY_B)}" if kind == "business"
                   else f"{name} Trading" if kind == "sole_trader" else None)
        email = f"{first}.{last}{cid % 997}@{self.r.choice(DOMAINS)}"
        phone = self.phone_number(cid)
        dob = dt.date(1950 + self.r.randrange(50), 1 + self.r.randrange(12), 1 + self.r.randrange(28)) if kind != "business" else None
        region = self.r.choice(REGIONS)
        cust = dict(id=cid, kind=kind, region=region, email=email, phone=phone, name=name, company=company)
        self.customers.append(cust)
        aid = self.next_id("address")
        self.tx(("INSERT INTO app.customers VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                 (cid, kind, company, name, email, phone, dob, region, when, when)),
                ("INSERT INTO app.addresses VALUES (%s,%s,'billing',%s,NULL,%s,%s,'GB',%s)",
                 (aid, cid, f"{1 + cid % 180} {self.r.choice(LAST).title()} Road", self.r.choice(
                     ["Leeds", "Bristol", "Exeter", "York", "Norwich", "Truro", "Durham", "Bath"]),
                  f"{self.r.choice('BLNSEY')}{1 + cid % 20} {cid % 9}{self.r.choice('ABDEFG')}{self.r.choice('HJLNPQ')}", when)))
        self.addresses.append(aid)
        if kind == "business" and len(self.accounts) < 80 and self.r.random() < 0.06:
            self.accounts.append(cust)
        return cust

    def new_product(self, when, pid=None):
        pid = pid or self.next_id("product")
        price = money(Decimal(self.r.randrange(150, 45000)) / 100)
        name = f"{self.r.choice(PRODUCT_WORDS).title()} {self.r.choice(PRODUCT_NOUNS)}"
        self.products[pid] = dict(price=price, discontinued=False, stock=0)
        stmts = [("INSERT INTO app.products VALUES (%s,%s,%s,%s,%s,false,0,%s)",
                  (pid, f"FB-{pid:05d}", name, self.r.choice(CATEGORIES), price, when))]
        for i, region in enumerate(REGIONS):
            plid = pid * 10 + i
            p = money(price * REGION_FACTOR[region])
            self.price_lists[(pid, region)] = [plid, p]
            stmts.append(("INSERT INTO app.price_lists VALUES (%s,%s,%s,%s,%s)", (plid, pid, region, p, when)))
        self.tx(*stmts)

    def reprice(self, when):
        pid = self.r.choice(list(self.products))
        p = self.products[pid]
        p["price"] = money(p["price"] * Decimal(self.r.choice(["0.95", "0.97", "1.02", "1.03", "1.05", "1.08"])))
        stmts = [("UPDATE app.products SET list_price = %s, updated_at = %s WHERE id = %s", (p["price"], when, pid))]
        for region in REGIONS:
            pl = self.price_lists[(pid, region)]
            pl[1] = money(p["price"] * REGION_FACTOR[region])
            stmts.append(("UPDATE app.price_lists SET price = %s, updated_at = %s WHERE id = %s", (pl[1], when, pl[0])))
        self.tx(*stmts)

    def product_stock(self, when):
        pid = self.r.choice(list(self.products))
        p = self.products[pid]
        if not p["discontinued"] and self.r.random() < 0.15:
            p["discontinued"] = True
            p["stock"] = self.r.choice([0, 0, 0, 12, 40])
        else:
            p["stock"] = self.r.choice([0, 0, 6, 24, 60])
        self.tx(("UPDATE app.products SET discontinued = %s, stock_on_order = %s, updated_at = %s WHERE id = %s",
                 (p["discontinued"], p["stock"], when, pid)))

    def new_override(self, day, when):
        if not self.accounts:
            return
        acct = self.r.choice(self.accounts)
        pid = self.r.choice(list(self.products))
        start = day + dt.timedelta(days=self.r.randrange(-60, 30))
        if (pid, acct["id"], start) in self.overrides:
            return
        self.overrides.add((pid, acct["id"], start))
        end = start + dt.timedelta(days=self.r.choice([30, 90, 180, 365])) if self.r.random() < 0.55 else None
        if self.r.random() < 0.5:
            price, pct = money(self.products[pid]["price"] * Decimal(self.r.choice(["0.82", "0.88", "0.9", "0.93"]))), None
        else:
            price, pct = None, Decimal(self.r.choice(["5", "7.5", "10", "12.5", "15", "20"]))
        self.tx(("INSERT INTO app.price_overrides VALUES (%s,%s,%s,%s,%s,%s,%s)",
                 (pid, acct["id"], start, end, price, pct, f"agreed by {self.r.choice(KINDS_STAFF)}")))

    # --- orders, invoices, payments ---------------------------------------------------------------
    def order(self, day, when, cust=None, card=True):
        cust = cust or self.r.choice(self.customers)
        oid = self.next_id("order", 500001)
        lines, subtotal = [], Decimal(0)
        for n in range(1, 1 + self.r.choice([1, 1, 2, 2, 3, 4, 5])):
            pid = self.r.choice(list(self.products))
            qty = self.r.choice([1, 1, 2, 3, 5, 10])
            unit = self.price_lists[(pid, cust["region"])][1]
            total = money(unit * qty)
            subtotal += total
            lines.append((oid, n, pid, qty, unit, total, when))
        gift = "Happy retirement, from all at the office" if self.r.random() < 0.01 else None
        self.tx(("INSERT INTO app.orders VALUES (%s,%s,%s,'placed','GBP',%s,%s,%s)",
                 (oid, when, cust["id"], subtotal, gift, when)),
                *[("INSERT INTO app.order_lines VALUES (%s,%s,%s,%s,%s,%s,%s)", line) for line in lines])
        self.orders_open.setdefault(day + dt.timedelta(days=self.r.choice([1, 2, 3])), []).append((oid, when))
        self.invoice(day, when + dt.timedelta(hours=1), cust, oid, lines, card)

    def invoice(self, day, when, cust, oid, lines, card=True):
        iid = self.next_id("invoice", 100001)
        subtotal = sum(l[5] for l in lines)
        if iid == 118204:
            target = next(a for a in (Decimal("1049.99") - Decimal(k) / 100 for k in range(200)) if truncates(a))
            tax = money(target / 6)
            subtotal = target - tax
            last = lines[-1]
            others = sum(l[5] for l in lines[:-1])
            if others >= subtotal:
                lines = [last]
                others = Decimal(0)
            lines[-1] = (last[0], last[1], last[2], 1, subtotal - others, subtotal - others, last[6])
            self.special_invoice = dict(id=iid, total=str(target))
        tax = money(subtotal * Decimal("0.2")) if iid != 118204 else money(Decimal(self.special_invoice["total"]) / 6)
        total = subtotal + tax
        currency, fx = ("GBP", Decimal("1.0000")) if self.r.random() < 0.9 else ("EUR", Decimal(self.r.choice(["1.1634", "1.1702", "1.1589"])))
        draft = self.r.random() < 0.03 and iid != 118204
        status = "draft" if draft else "issued"
        stmts = [("INSERT INTO app.invoices (id, customer_id, order_id, number, currency, total_amount, tax_amount, fx_rate, "
                  "status, issued_at, due_on, notes, updated_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                  (iid, cust["id"], oid, f"INV-{when.year}-{iid:06d}", currency, total, tax, fx, status, when,
                   (when + dt.timedelta(days=30)).date(), "call before delivery" if self.r.random() < 0.05 else None, when))]
        if self.ddl_done:
            stmts = [(stmts[0][0].replace("notes, updated_at)", "notes, updated_at, payment_terms_days, billing_contact_email)")
                      .replace("%s,%s)", "%s,%s,%s,%s)"),
                      stmts[0][1] + (self.r.choice([14, 30, 30, 45, 60]),
                                     cust["email"] if self.r.random() < 0.4 else None))]
        for (o, n, pid, qty, unit, total_line, _) in lines:
            lid = self.next_id("invoice_line", 100001)
            stmts.append(("INSERT INTO app.invoice_lines VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
                          (lid, iid, n, f"FB-{pid:05d}", f"order {o} line {n}", qty, unit, total_line)))
        self.tx(*stmts)
        if draft:
            self.drafts.append(iid)
        elif card:
            self.payment(day, when + dt.timedelta(hours=1), iid, total)
        return iid

    def payment(self, day, when, iid, amount):
        pid = self.next_id("payment", 100001)
        self.payment_invoice[pid] = iid
        self.tx(("INSERT INTO app.payments VALUES (%s,%s,'card',%s,'authorized',%s,NULL,NULL,%s,%s)",
                 (pid, iid, amount, when, f"ch_{hashlib.sha1(str(pid).encode()).hexdigest()[:16]}", when)))
        self.pending_capture.setdefault(day + dt.timedelta(days=1), []).append(pid)
        return pid

    def capture(self, pid, when, day, fail_ok=True):
        if fail_ok and self.r.random() < 0.02:
            self.tx(("UPDATE app.payments SET status = 'failed', updated_at = %s WHERE id = %s", (when, pid)))
            self.failed.append(pid)
            return False
        self.tx(("UPDATE app.payments SET status = 'captured', captured_at = %s, updated_at = %s WHERE id = %s",
                 (when, when, pid)))
        self.to_settle.setdefault(day + dt.timedelta(days=1), []).append(pid)
        return True

    def settle(self, pid, when):
        self.tx(("UPDATE app.payments SET status = 'settled', settled_at = %s, updated_at = %s WHERE id = %s", (when, when, pid)),
                ("UPDATE app.invoices SET status = 'paid', updated_at = %s WHERE id = %s", (when, self.payment_invoice[pid])))
        self.settled.append(pid)

    # --- support -----------------------------------------------------------------------------------
    def ticket(self, day, when, known=None, channel=None):
        tid = self.next_id("ticket")
        channel = channel or self.r.choices(["phone", "email", "web"], [70, 20, 10])[0]
        known = (self.r.random() < 0.8) if known is None else known
        cust = self.r.choice(self.customers) if known else None
        email = phone = None
        if channel == "phone":
            phone = self.typed_phone(cust["phone"]) if cust else f"07{self.r.randrange(700000000, 999999999)}"
        else:
            email = self.typed_email(cust["email"]) if cust else f"{self.r.choice(FIRST)}{self.r.randrange(1000)}@{self.r.choice(DOMAINS)}"
        subject = self.r.choice(["Missing item", "Invoice query", "Delivery late", "Change of address", "Return request",
                                 "Damaged goods", "Account access", "Price check"])
        prio = self.r.choice(["low", "normal", "normal", "high"])
        if self.ddl_done:
            self.tx(("INSERT INTO app.support_tickets (id, channel, requester_email, contact_phone, subject, body, status, "
                     "priority, opened_at, closed_at, updated_at) VALUES (%s,%s,%s,%s,%s,%s,'open',%s,%s,NULL,%s)",
                     (tid, channel, email, e164(phone) if phone else None, subject, f"Customer wrote about: {subject}",
                      prio, when, when)))
        else:
            self.tx(("INSERT INTO app.support_tickets VALUES (%s,%s,%s,%s,%s,%s,'open',%s,%s,NULL,%s)",
                     (tid, channel, email, phone, subject, f"Customer wrote about: {subject}", prio, when, when)))
        self.tickets[tid] = "open"
        self.ticket_followups.setdefault(day + dt.timedelta(days=1), []).append((tid, "in_progress"))
        self.ticket_followups.setdefault(day + dt.timedelta(days=self.r.choice([1, 2, 3, 5])), []).append((tid, "closed"))
        return tid, cust

    def ticket_update(self, tid, status, when):
        if self.tickets.get(tid) in (None, "closed") or (status == "in_progress" and self.tickets[tid] != "open"):
            return
        self.tickets[tid] = status
        self.tx(("UPDATE app.support_tickets SET status = %s, closed_at = %s, updated_at = %s WHERE id = %s",
                 (status, when if status == "closed" else None, when, tid)))

    # --- contracts ----------------------------------------------------------------------------------
    def terms_text(self, cid, version):
        n = self.r.randrange(4000, 9000)
        out = [f"MASTER SUPPLY AGREEMENT {cid}-v{version}\n\nBetween Fernbrook Supply Ltd and the Customer named in the Schedule.\n"]
        k = 1
        while sum(len(x) for x in out) < n:
            out.append(f"{k}. {self.r.choice(CLAUSES)} {self.r.choice(CLAUSES)}\n")
            k += 1
        return "".join(out)[:n]

    def contract(self, day, when):
        cid = self.next_id("contract")
        cust = self.r.choice([c for c in self.customers[-400:] if c["kind"] != "person"] or self.customers)
        starts = day + dt.timedelta(days=self.r.randrange(7, 30))
        ends = starts + dt.timedelta(days=self.r.choice([365, 365, 730]))
        terms = self.terms_text(cid, 1)
        self.contracts[cid] = dict(id=cid, status="draft", terms=terms, ends=ends, scrubbed=False, purged=False,
                                   version=1, last="value", history=[terms])
        self.tx(("INSERT INTO app.contracts VALUES (%s,%s,%s,'draft',%s,%s,%s,%s,%s)",
                 (cid, cust["id"], f"Supply agreement {cust['company'] or cust['name']}", terms,
                  money(Decimal(self.r.randrange(500000, 25000000)) / 100), starts, ends, when)),
                self.event_stmt(cid, "created", self.r.choice(KINDS_STAFF), when))
        self.schedule(cid, day + dt.timedelta(days=self.r.randrange(3, 14)), "sign")
        if self.r.random() < 0.55:
            self.schedule(cid, day + dt.timedelta(days=self.r.randrange(20, 330)), "amend")
        if self.r.random() < 0.2:
            self.schedule(cid, day + dt.timedelta(days=self.r.randrange(40, 300)), "touch")
        if self.r.random() < 0.3:
            self.schedule(cid, ends - dt.timedelta(days=10), "renew")
        else:
            self.schedule(cid, ends, "expire")

    def schedule(self, cid, day, kind):
        self.contract_events.setdefault(day, []).append((cid, kind))

    def event_stmt(self, cid, kind, actor, when, note=None):
        eid = self.next_id("contract_event")
        return ("INSERT INTO app.contract_events VALUES (%s,%s,%s,%s,%s,%s)", (eid, cid, kind, actor, note, when))

    def contract_event(self, cid, kind, day, when):
        k = self.contracts[cid]
        if k["purged"]:
            return
        if kind == "sign" and k["status"] == "draft":
            k["status"], k["last"] = "active", "marker"
            self.tx(("UPDATE app.contracts SET status = 'active', updated_at = %s WHERE id = %s", (when, cid)),
                    self.event_stmt(cid, "signed", "docusign-sync", when))
        elif kind == "amend" and k["status"] == "active" and not k["scrubbed"]:
            k["version"] += 1
            k["terms"] = self.terms_text(cid, k["version"])
            k["history"].append(k["terms"])
            k["last"] = "value"
            self.tx(("UPDATE app.contracts SET terms = %s, updated_at = %s WHERE id = %s", (k["terms"], when, cid)),
                    self.event_stmt(cid, "amended", self.r.choice(KINDS_STAFF), when))
        elif kind == "touch" and k["status"] == "active":
            k["last"] = "marker" if k["terms"] is not None else k["last"]
            self.tx(("UPDATE app.contracts SET value = value + 100, updated_at = %s WHERE id = %s", (when, cid)),
                    self.event_stmt(cid, "repriced", self.r.choice(KINDS_STAFF), when, "annual uplift"))
        elif kind == "renew" and k["status"] == "active":
            k["ends"] = k["ends"] + dt.timedelta(days=365)
            k["last"] = "marker" if k["terms"] is not None else k["last"]
            self.tx(("UPDATE app.contracts SET ends_on = %s, updated_at = %s WHERE id = %s", (k["ends"], when, cid)),
                    self.event_stmt(cid, "renewed", self.r.choice(KINDS_STAFF), when))
            self.schedule(cid, k["ends"], "expire")
        elif kind == "expire" and k["status"] in ("active", "draft"):
            k["status"] = "expired"
            k["last"] = "marker" if k["terms"] is not None else k["last"]
            self.tx(("UPDATE app.contracts SET status = 'expired', updated_at = %s WHERE id = %s", (when, cid)),
                    self.event_stmt(cid, "expired", "system", when))

    def scrub(self, cid, when):
        k = self.contracts[cid]
        k["scrubbed"], k["terms"], k["last"] = True, None, "scrub"
        self.tx(("UPDATE app.contracts SET terms = NULL, updated_at = %s WHERE id = %s", (when, cid)),
                self.event_stmt(cid, "scrubbed", "legal-scrubber", when,
                                f"terms removed under data subject request DSR-{cid * 7 % 9000 + 1000}"))

    def purge(self, cid, when):
        k = self.contracts[cid]
        k["purged"] = True
        self.deleted["contracts"].append(cid)
        self.tx(("DELETE FROM app.contracts WHERE id = %s", (cid,)),
                self.event_stmt(cid, "purged", "retention-job", when, "expired contract past retention review"))
