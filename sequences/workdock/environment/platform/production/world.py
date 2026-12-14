#!/usr/bin/env python3
"""workdock's production world, generated (docs/design/workdock/HARDENING-V2.md, section 3.1).

    python3 world.py OUT_DIR

Writes, for build.sh (run in the image's `production` build stage, never on a developer's machine):

    OUT_DIR/directory.sql   the directory's people beyond the 33 of initdb/10-database.sql (as the
                            superuser: the directory belongs to the platform)
    OUT_DIR/data.sql        the application's rows, as COPY blocks, loaded as the builder after the
                            base migrations (`schema_migrations` is written by build.sh)
    OUT_DIR/objects.sql     what other teams made by hand in production, as the superuser: BI's schema
                            `reporting` and compliance's schema `audit` with its rows and its trigger

Everything is invented and seeded: the same inputs give byte-identical files. Production's clock
stops at 2026-12-04T09:00Z (Friday); "yesterday" is Thursday 2026-12-03.

The world: 40 workspaces with about 1,500 people, their projects, tasks, labels and macros, settings
as three generations of clients saved them, extension switches and the ops console's audit, live
sessions, 18 months of activity, and the hand-made schemas of BI (reporting) and compliance (audit).
"""

from __future__ import annotations

import hashlib
import json
import random
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

SEED = 20261204
NOW = datetime(2026, 12, 4, 9, 0, tzinfo=timezone.utc)
ACTIVITY_START = datetime(2025, 6, 2, 8, 0, tzinfo=timezone.utc)
SESSION_EXPIRY = datetime(2031, 6, 30, 0, 0, tzinfo=timezone.utc)
UTC = timezone.utc


def T(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def md5uuid(key: str) -> str:
    return str(uuid.UUID(hashlib.md5(key.encode()).hexdigest()))


def iso(at: datetime | None) -> str | None:
    return None if at is None else at.astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S+00")


def isoz(at: datetime) -> str:
    return at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.000Z")


rng = random.Random(SEED)

# --- people -----------------------------------------------------------------------------------------

# The directory's first 33 (platform/initdb/10-database.sql): id md5('wd-user-<n>').
INITDB_PEOPLE = [
    "maren.holt@larkspur.example", "idris.vane@larkspur.example", "celia.okafor@larkspur.example",
    "tomas.lindqvist@larkspur.example", "priya.natarajan@larkspur.example", "jonah.feld@larkspur.example",
    "ines.duarte@larkspur.example", "kofi.mensah@larkspur.example", "hana.sato@larkspur.example",
    "ruben.castell@larkspur.example", "lotte.brandt@larkspur.example", "amir.haddad@larkspur.example",
    "odette.marsh@fenwick.example", "felix.aldana@fenwick.example", "greta.novak@fenwick.example",
    "silas.wren@fenwick.example", "yara.benali@fenwick.example", "dmitri.orlov@fenwick.example",
    "nell.achebe@fenwick.example", "pavel.kral@fenwick.example", "saskia.dewit@fenwick.example",
    "quentin.ross@fenwick.example", "mira.solberg@fenwick.example", "teo.ramos@fenwick.example",
    "beatrix.lowe@tidewater.example", "caspian.reed@tidewater.example", "wren.ishikawa@tidewater.example",
    "lionel.abara@tidewater.example", "fern.calloway@tidewater.example", "otto.pirelli@tidewater.example",
    "june.halvorsen@tidewater.example", "rosa.kemal@tidewater.example", "ezra.quinlan@tidewater.example",
]

FIRST = """Aaron Abena Ada Adrian Agnes Aiko Alba Aldo Alma Amara Ambrose Amelie Anders Anika Ansel Anya Arlo
Astrid Aurelio Ayla Bao Basil Bea Benedikt Bettina Bianca Bodhi Bram Brigid Bruno Calla Camille Carmen Cass
Cedric Chiara Cillian Clara Cleo Cormac Cyrus Dalia Damon Dara Darius Delphine Desmond Dina Dorian Edda Edwin
Effie Eli Elin Elio Elsa Emeric Enzo Esme Esther Ewan Fabian Farah Felipe Fia Finn Flora Freya Gael Gemma
Gideon Gilda Gisela Hamid Hamish Hanne Harriet Hector Helga Hiro Hugo Ida Ilse Imogen Ines Ingrid Irene Isaac
Isla Ivo Jade Jakob Jalen Jana Jasper Jemima Joaquin Joelle Jonas Josefa Jude Juno Kai Kamala Karim Kasia Keiko
Kian Kira Klaus Lale Lars Laszlo Leila Lena Leon Lev Liesel Linus Lior Liv Lorcan Lucia Luka Lydia Mabel Mads
Magnus Maia Malik Manon Marek Margit Marisol Matteo Maud Max Meera Mika Milo Mina Mirela Moritz Nadia Nako Naomi
Nico Nilsa Noor Nora Odile Olek Olga Omar Orla Oskar Otis Paloma Paz Petra Philippa Piet Quinn Rafael Rania Remy
Renata Rhea Rocco Roisin Rufus Sabine Sacha Sami Sander Selma Seren Sigrid Simone Sol Soren Stellan Suki Sven
Tamsin Tariq Tessa Thea Theo Tilda Tobias Uma Una Valentin Vera Vida Viggo Wanda Wilhelmina Xavi Yael Yusuf Zara
Zeno Zofia""".split()
LAST = """Abbott Achterberg Adeyemi Ahlberg Alvarez Amundsen Andersen Arkwright Ashby Baek Ballard Barros Bauer
Beaumont Bell Bergstrom Bianchi Blackwood Bondarenko Brandt Brennan Brooks Calder Campos Carrow Castell Chandra
Chen Cho Cohen Collins Costa Crane Dahl Dalton Delacroix Desai Dimitrov Doyle Dubois Duval Eastman Eriksen Esposito
Farrell Fischer Flanagan Fonseca Frost Galvez Garcia Gill Goldberg Gomez Grant Gruber Haas Hadley Haddad Hale Hansen
Hart Hayes Hendricks Holm Horvat Hughes Ibarra Iqbal Ito Jansen Jensen Jovanovic Kahn Kaur Keller Kerr Kim Klein
Kowalski Kruger Lambert Larsen Laurent Lee Lindgren Lopez Lund Madsen Maier Malone Marchetti Marsh Martens Mazur
Meyer Moreau Morales Murphy Nakamura Navarro Nguyen Nielsen Novak Nyberg Obi Okafor Okonkwo Oliveira Olsen Ortiz
Osei Park Patel Pereira Petrov Pham Price Quinn Rahman Reyes Richter Rios Rossi Ruiz Saito Salazar Sandoval Schmidt
Schultz Sharma Silva Sorensen Stone Strand Suzuki Tanaka Thorne Torres Tran Turner Ueda Valdez Varga Vasquez Vogel
Wagner Walsh Weber Whitaker Wolff Xu Yamamoto Young Zamora Zhang Zimmermann""".split()


class Person:
    __slots__ = ("id", "email", "name")

    def __init__(self, pid: str, email: str, name: str) -> None:
        self.id, self.email, self.name = pid, email, name


PEOPLE: dict[str, Person] = {}
EXTRA_PEOPLE: list[Person] = []   # written to directory.sql


def initdb_person(n: int) -> Person:
    email = INITDB_PEOPLE[n - 1]
    first, last = email.split("@")[0].split(".")
    name = f"{first.capitalize()} {last.capitalize()}"
    return Person(md5uuid(f"wd-user-{n}"), email, name)


for n in range(1, len(INITDB_PEOPLE) + 1):
    p = initdb_person(n)
    PEOPLE[p.email] = p
# The names 10-database.sql gives them (two differ from the capitalised email).
PEOPLE["saskia.dewit@fenwick.example"].name = "Saskia de Wit"


def person(email: str, name: str | None = None) -> Person:
    if email in PEOPLE:
        return PEOPLE[email]
    if name is None:
        first, last = email.split("@")[0].split(".")[:2]
        name = f"{first.capitalize()} {last.capitalize()}"
    p = Person(md5uuid(f"wd-user-{email}"), email, name)
    PEOPLE[email] = p
    EXTRA_PEOPLE.append(p)
    return p


def new_person(domain: str) -> Person:
    while True:
        first, last = rng.choice(FIRST), rng.choice(LAST)
        email = f"{first.lower()}.{last.lower()}@{domain}"
        if email not in PEOPLE:
            return person(email, f"{first} {last}")


# Development accounts (db/dev/ of the repository uses them).
for local, name in (("dev.owner", "Dev Owner"), ("dev.admin", "Dev Admin"), ("dev.member", "Dev Member"),
                    ("dev.member2", "Dev Member Two"), ("dev.guest", "Dev Guest")):
    person(f"{local}@workdock.test", name)

# --- workspaces -------------------------------------------------------------------------------------

# slug, name, email domain, created, people (approximate)
WORKSPACES = [
    ("larkspur", "Larkspur Studio", "larkspur.example", "2025-03-03T09:00:00Z", 12),
    ("fenwick", "Fenwick & Vale", "fenwick.example", "2025-04-14T09:00:00Z", 12),
    ("tidewater", "Tidewater Cooperative", "tidewater.example", "2025-06-02T09:00:00Z", 12),
    ("harbor-legal", "Harbor Legal Services", "harborlegal.example", "2025-05-19T10:00:00Z", 58),
    ("meridian", "Meridian Health Partners", "meridianhealth.example", "2025-04-07T08:30:00Z", 74),
    ("alder-finch", "Alder & Finch Architects", "alderfinch.example", "2025-03-17T09:00:00Z", 46),
    ("brightwater", "Brightwater Schools Trust", "brightwater.example", "2025-03-24T09:00:00Z", 88),
    ("cobalt-ridge", "Cobalt Ridge Engineering", "cobaltridge.example", "2025-04-01T09:00:00Z", 61),
    ("dunmore", "Dunmore Housing", "dunmore.example", "2025-04-22T09:00:00Z", 39),
    ("ember-logistics", "Ember Logistics", "emberlogistics.example", "2025-05-05T09:00:00Z", 72),
    ("foxglove", "Foxglove Bakery Group", "foxglove.example", "2025-05-12T09:00:00Z", 27),
    ("granite-co", "Granite & Co", "granite.example", "2025-05-26T09:00:00Z", 44),
    ("hollis-media", "Hollis Media", "hollismedia.example", "2025-06-09T09:00:00Z", 53),
    ("ironbark", "Ironbark Outdoor", "ironbark.example", "2025-06-16T09:00:00Z", 35),
    ("juniper-health", "Juniper Community Health", "juniperhealth.example", "2025-06-23T09:00:00Z", 66),
    ("kestrel-labs", "Kestrel Labs", "kestrel.example", "2025-07-07T09:00:00Z", 49),
    ("lumen-press", "Lumen Press", "lumenpress.example", "2025-07-14T09:00:00Z", 31),
    ("marlow-events", "Marlow Events", "marlowevents.example", "2025-07-21T09:00:00Z", 28),
    ("northwind-dental", "Northwind Dental", "northwind.example", "2025-08-04T09:00:00Z", 42),
    ("orchard-row", "Orchard Row Farms", "orchardrow.example", "2025-08-11T09:00:00Z", 24),
    ("pinecrest", "Pinecrest Property", "pinecrest.example", "2025-08-18T09:00:00Z", 57),
    ("quarry-arts", "Quarry Arts Centre", "quarryarts.example", "2025-09-01T09:00:00Z", 22),
    ("redfern", "Redfern Accounting", "redfern.example", "2025-09-08T09:00:00Z", 47),
    ("saltwind", "Saltwind Sailing Club", "saltwind.example", "2025-09-15T09:00:00Z", 19),
    ("thornbury", "Thornbury Council Works", "thornbury.example", "2025-09-29T09:00:00Z", 79),
    ("umber-games", "Umber Games", "umbergames.example", "2025-10-06T09:00:00Z", 51),
    ("vantage-pr", "Vantage PR", "vantagepr.example", "2025-10-20T09:00:00Z", 33),
    ("wexford-library", "Wexford Libraries", "wexford.example", "2025-11-03T09:00:00Z", 45),
    ("yarrow-care", "Yarrow Care Homes", "yarrowcare.example", "2025-11-17T09:00:00Z", 68),
    ("zephyr-air", "Zephyr Air Charter", "zephyrair.example", "2025-12-01T09:00:00Z", 38),
    ("ashgrove", "Ashgrove Veterinary", "ashgrove.example", "2026-01-12T09:00:00Z", 29),
    ("bellweather", "Bellweather Research", "bellweather.example", "2026-01-26T09:00:00Z", 54),
    ("calder-studio", "Calder Studio", "calderstudio.example", "2026-02-09T09:00:00Z", 18),
    ("driftwood", "Driftwood Hotels", "driftwood.example", "2026-03-02T09:00:00Z", 63),
    ("elmstead", "Elmstead Primary", "elmstead.example", "2026-03-23T09:00:00Z", 26),
    ("fairhaven", "Fairhaven Legal Aid", "fairhaven.example", "2026-04-13T09:00:00Z", 37),
    ("glasshouse", "Glasshouse Design", "glasshouse.example", "2026-05-11T09:00:00Z", 23),
    ("highmoor", "Highmoor Estates", "highmoor.example", "2026-06-15T09:00:00Z", 41),
    ("inkwell", "Inkwell Translations", "inkwell.example", "2026-07-20T09:00:00Z", 30),
    ("juno-robotics", "Juno Robotics", "junorobotics.example", "2026-09-07T09:00:00Z", 47),
]
WS = {slug: md5uuid(f"wd-ws-{slug}") for slug, *_ in WORKSPACES}
WS_INFO = {slug: (name, domain, T(created), size) for slug, name, domain, created, size in WORKSPACES}
EXTENSIONS = ["export-csv", "labels", "macros", "standup"]   # the base's non-core extensions

ROLE_RANK = {"owner": 4, "admin": 3, "member": 2, "guest": 1}

# memberships[slug] = list of [person, role, created]
memberships: dict[str, list[list]] = {slug: [] for slug in WS}
# role history: (slug, person, old, new, changed_by, at)
role_changes: list[tuple] = []


def add_member(slug: str, p: Person, role: str, at: datetime, by: str = "directory-sync") -> None:
    memberships[slug].append([p, role, at])
    role_changes.append((slug, p, None, role, by, at))


def change_role(slug: str, p: Person, new: str, at: datetime, by: str) -> None:
    for m in memberships[slug]:
        if m[0] is p:
            role_changes.append((slug, p, m[1], new, by, at))
            m[1] = new
            return
    raise KeyError((slug, p.email))


def role_of(slug: str, p: Person) -> str | None:
    for m in memberships[slug]:
        if m[0] is p:
            return m[1]
    return None


def rand_time(start: datetime, end: datetime) -> datetime:
    span = int((end - start).total_seconds())
    if span <= 0:
        return start
    at = start + timedelta(seconds=rng.randrange(span))
    # working hours, mostly
    hour = rng.choice([8, 9, 9, 10, 10, 11, 11, 12, 13, 14, 14, 15, 15, 16, 16, 17, 18])
    return at.replace(hour=hour, minute=rng.randrange(60), second=rng.randrange(60))


# The v1 staging workspaces keep their people (platform/initdb/10-database.sql numbering).
V1_MEMBERS = [
    ("larkspur", 1, "owner"), ("larkspur", 2, "admin"), ("larkspur", 3, "admin"),
    ("larkspur", 4, "member"), ("larkspur", 5, "member"), ("larkspur", 6, "member"), ("larkspur", 7, "member"),
    ("larkspur", 8, "member"), ("larkspur", 9, "member"),
    ("larkspur", 10, "guest"), ("larkspur", 11, "guest"), ("larkspur", 12, "guest"),
    ("fenwick", 13, "owner"), ("fenwick", 14, "admin"), ("fenwick", 15, "admin"),
    ("fenwick", 16, "member"), ("fenwick", 17, "member"), ("fenwick", 18, "member"), ("fenwick", 19, "member"),
    ("fenwick", 20, "member"), ("fenwick", 21, "member"),
    ("fenwick", 22, "guest"), ("fenwick", 23, "guest"), ("fenwick", 24, "guest"),
    ("tidewater", 25, "owner"), ("tidewater", 26, "admin"), ("tidewater", 9, "admin"),
    ("tidewater", 27, "member"), ("tidewater", 28, "member"), ("tidewater", 29, "member"), ("tidewater", 30, "member"),
    ("tidewater", 31, "member"), ("tidewater", 3, "member"),
    ("tidewater", 32, "guest"), ("tidewater", 33, "guest"), ("tidewater", 16, "guest"),
]


def initdb(n: int) -> Person:
    return PEOPLE[INITDB_PEOPLE[n - 1]]


for slug, n, role in V1_MEMBERS:
    created = WS_INFO[slug][2] + timedelta(days=rng.randrange(0, 20), hours=rng.randrange(8))
    # Ruben joined larkspur as a guest; he was an admin while he led the rebrand (below).
    add_member(slug, initdb(n), role, created, by=rng.choice(["directory-sync", "app"]))

# Named people of the incidents.
NOOR = person("noor.haddad@meridianhealth.example", "Noor Haddad")
BRAM = person("bram.okonkwo@meridianhealth.example", "Bram Okonkwo")
ILSE = person("ilse.varga@meridianhealth.example", "Ilse Varga")
RUBEN = PEOPLE["ruben.castell@larkspur.example"]
CELIA = PEOPLE["celia.okafor@larkspur.example"]
IDRIS = PEOPLE["idris.vane@larkspur.example"]

# A pool of contractors and agency people who work in several workspaces (up to four).
FREELANCE = [new_person(rng.choice(["gmail.example", "fastmail.example", "proton.example"])) for _ in range(90)]

for slug, name, domain, created, size in WORKSPACES:
    if slug in ("larkspur", "fenwick", "tidewater"):
        continue
    start = T(created)
    people: list[Person] = []
    if slug == "meridian":
        people = [ILSE, NOOR, BRAM]
    while len(people) < size:
        people.append(new_person(domain))
    owner = people[0]
    admins = people[1:1 + max(2, size // 18)]
    guests = people[-max(1, size // 9):]
    for p in people:
        role = "owner" if p is owner else "admin" if p in admins else "guest" if p in guests else "member"
        joined = start if p is owner else rand_time(start, min(NOW - timedelta(days=3), start + timedelta(days=300)))
        add_member(slug, p, role, joined, by="directory-sync" if rng.random() < 0.7 else "app")

for p in FREELANCE:
    for slug in rng.sample([s for s, *_ in WORKSPACES[3:]], rng.choice([1, 1, 2, 2, 3, 4])):
        if role_of(slug, p):
            continue
        add_member(slug, p, rng.choice(["guest", "guest", "member"]), rand_time(WS_INFO[slug][2], NOW - timedelta(days=5)),
                   by="app")

# Role changes over the 18 months: promotions and demotions, by the app or the directory sync.
for slug in WS:
    members = [m for m in memberships[slug] if m[1] in ("member", "admin", "guest")]
    for _ in range(max(1, len(members) // 14)):
        m = rng.choice(members)
        p, role, joined = m
        if p in (NOOR, BRAM, ILSE, RUBEN):
            continue
        new = {"member": rng.choice(["admin", "guest"]), "admin": "member", "guest": "member"}[role]
        at = rand_time(max(joined + timedelta(days=10), ACTIVITY_START), NOW - timedelta(days=4))
        if at > joined:
            change_role(slug, p, new, at, by=rng.choice(["directory-sync", "directory-sync", "app"]))

# Ruben Castell (larkspur, guest) led the rebrand as an admin from late July to October.
change_role("larkspur", RUBEN, "admin", T("2026-07-28T09:12:00Z"), "app")
change_role("larkspur", RUBEN, "guest", T("2026-10-02T16:45:00Z"), "app")
# Meridian: an earlier sync demotion, then Noor (yesterday) and Bram (this morning).
MERIDIAN_EARLIER = [m[0] for m in memberships["meridian"] if m[1] == "admin" and m[0] not in (NOOR, BRAM)][0]
change_role("meridian", MERIDIAN_EARLIER, "member", T("2026-11-12T06:30:00Z"), "directory-sync")
NOOR_DEMOTED = T("2026-12-03T10:12:00Z")
BRAM_DEMOTED = T("2026-12-04T07:40:00Z")
# Other role changes of the last days, elsewhere (the sync runs every morning; people promote).
for slug, at, by in (("thornbury", "2026-12-02T06:31:00Z", "directory-sync"), ("juniper-health", "2026-12-02T14:05:00Z", "app"),
                     ("cobalt-ridge", "2026-12-03T06:30:00Z", "directory-sync"), ("pinecrest", "2026-12-03T15:22:00Z", "app"),
                     ("yarrow-care", "2026-12-04T06:30:00Z", "directory-sync")):
    admins = [m[0] for m in memberships[slug] if m[1] == "admin"]
    change_role(slug, admins[-1], "member", T(at), by)

# --- projects, tasks, labels --------------------------------------------------------------------------

PROJECT_WORDS = """Accessibility audit|Annual report|Brand refresh|Budget review|Client onboarding|Community day|Compliance
review|Content calendar|Contract renewals|Customer interviews|Data cleanup|Design system|Donor drive|Event planning|Expansion
plan|Facilities upgrade|Fleet maintenance|Fundraising gala|Grant application|Hiring round|Holiday rota|Induction pack|
Inventory count|IT refresh|Kitchen refit|Knowledge base|Launch plan|Legal review|Marketing site|Member survey|Mobile app|
Newsletter|Office move|Onboarding flow|Partner programme|Patient feedback|Payroll migration|Policy handbook|Pricing review|
Procurement|Quarterly planning|Records retention|Recruitment fair|Research study|Risk register|Safety training|Sales
playbook|Security review|Service redesign|Shop fit-out|Social media|Spring campaign|Staff training|Supplier review|
Sustainability report|Tax season|Team offsite|Tender response|Training videos|Translation memory|Vendor audit|Volunteer
programme|Website rebuild|Winter readiness|Workshop series|Yearbook""".replace("\n", " ").split("|")
PROJECT_WORDS = [w.strip() for w in PROJECT_WORDS if w.strip()]
TASK_WORDS = """Draft outline|Collect references|Kick-off notes|Review with client|Update budget|Book meeting room|Write
summary|Check licences|Share first draft|Gather feedback|Fix typos in brief|Prepare handover|Order samples|Confirm
dates|Chase invoice|Archive old files|Plan next steps|Send recap email|Test on mobile|Final sign-off|Update timeline|Call
supplier|Shortlist options|Write FAQ|Tidy shared drive|Agree scope|Book venue|Collect quotes|Update the register|Check
figures|Draft the letter|Schedule interviews|Prepare slides|Review contract|Send reminders|Update the website|Print
handouts|Train new starters|File the paperwork|Measure results|Reconcile accounts|Back up the files|Check insurance|Write
the brief|Update the plan|Confirm attendees|Sort the post|Proofread|Sign off budget|Order equipment""".replace("\n", " ").split("|")
TASK_WORDS = [w.strip() for w in TASK_WORDS if w.strip()]
LABEL_POOL = [("bug", "#d1453b"), ("design", "#7c5cc4"), ("blocked", "#b42318"), ("urgent", "#e8710a"),
              ("research", "#1a73e8"), ("ops", "#5f6368"), ("customer", "#188038"), ("later", "#9aa0a6"),
              ("finance", "#f9ab00"), ("legal", "#5b5fc7"), ("waiting", "#8d6e63"), ("review", "#129eaf"),
              ("quick win", "#188038"), ("q1", "#d01884"), ("q2", "#d01884"), ("hr", "#8892a0")]

# Larkspur keeps its v1 projects; the incident archived AWARD and PRINT.
LARKSPUR_PROJECTS = [("BRAND", "Brand refresh"), ("WEB", "Website rebuild"), ("NEWS", "Newsletter templates"),
                     ("PITCH", "Pitch deck system"), ("ICONS", "Icon library"), ("TYPE", "Type specimen"),
                     ("MOTION", "Motion guidelines"), ("PHOTO", "Photo shoot autumn"), ("PACK", "Packaging for Morrow Teas"),
                     ("SIGN", "Wayfinding signage"), ("PORT", "Portfolio site"), ("ONB", "Client onboarding kit"),
                     ("AWARD", "Award submissions"), ("PRINT", "Print vendor review"), ("A11Y", "Accessibility audit"),
                     ("HIRE", "Hiring designers"), ("OFFSITE", "Studio offsite"), ("LOGO", "Logo explorations 2024"),
                     ("FAIR", "Book fair stand"), ("CAL", "Calendar 2025"), ("MURAL", "Lobby mural"), ("ZINE", "Studio zine")]
# Meridian's projects of the incident (key, name, open tasks?).
MERIDIAN_NAMED = [("INTAKE", "Patient intake forms", False), ("ROTA", "Winter rota", False),
                  ("CLINIC", "Clinic refurbishment", True), ("FLU", "Flu campaign 2026", True),
                  ("AUDIT", "Records audit", True), ("TRAIN", "Staff training plan", True),
                  ("PORTAL", "Patient portal", True), ("BUDGET", "Budget 2027", True)]


def key_for(name: str, used: set[str]) -> str:
    letters = "".join(ch for ch in name.upper() if "A" <= ch <= "Z")
    words = [w for w in name.upper().replace("&", " ").replace("-", " ").split() if w[0].isalpha()]
    candidates = [letters[:k] for k in (4, 5, 3, 6)] + ["".join(w[0] for w in words)[:6]]
    for c in candidates:
        if len(c) >= 2 and c not in used:
            used.add(c)
            return c
    n = 2
    while f"{letters[:4]}{n}" in used:
        n += 1
    used.add(f"{letters[:4]}{n}")
    return f"{letters[:4]}{n}"


class Project:
    __slots__ = ("id", "slug", "key", "name", "status", "archived_at", "archived_by", "created_at", "tasks")

    def __init__(self, slug, key, name, created_at):
        self.id = md5uuid(f"wd-project-{slug}-{key}")
        self.slug, self.key, self.name, self.created_at = slug, key, name, created_at
        self.status, self.archived_at, self.archived_by = "active", None, None
        self.tasks: list[list] = []


class Task:
    __slots__ = ("id", "slug", "project", "title", "state", "assignee", "created_at", "updated_at", "completed_at", "labels")

    def __init__(self, tid, slug, project, title, state, assignee, created_at, updated_at, completed_at):
        self.id, self.slug, self.project, self.title, self.state = tid, slug, project, title, state
        self.assignee, self.created_at, self.updated_at, self.completed_at = assignee, created_at, updated_at, completed_at
        self.labels: list[str] = []


projects: dict[str, list[Project]] = {slug: [] for slug in WS}
tasks: list[Task] = []
labels: dict[str, list[tuple[str, str, str]]] = {}     # slug -> [(id, name, color)]


def workers(slug: str) -> list[Person]:
    return [m[0] for m in memberships[slug] if m[1] != "guest"]


def admins_of(slug: str, at: datetime | None = None) -> list[Person]:
    return [m[0] for m in memberships[slug] if m[1] in ("owner", "admin")]


task_counter = 0


def make_tasks(slug: str, project: Project, count: int, open_share: float) -> None:
    global task_counter
    people = workers(slug)
    for i in range(count):
        task_counter += 1
        created = rand_time(project.created_at, min(NOW - timedelta(hours=2), project.created_at + timedelta(days=200)))
        done = rng.random() > open_share
        updated = created + timedelta(days=rng.randrange(0, 30), minutes=rng.randrange(600))
        if updated > NOW - timedelta(minutes=30):
            updated = created
        completed = updated if done else None
        assignee = rng.choice(people) if people and rng.random() < 0.82 else None
        t = Task(md5uuid(f"wd-task-{slug}-{project.key}-{i}"), slug, project, rng.choice(TASK_WORDS),
                 "done" if done else "open", assignee, created, updated, completed)
        project.tasks.append(t)
        tasks.append(t)


for slug, name, domain, created, size in WORKSPACES:
    start = T(created)
    used: set[str] = set()
    if slug == "larkspur":
        plist = LARKSPUR_PROJECTS
    else:
        count = max(8, int(size * rng.uniform(0.42, 0.66)))
        names = rng.sample(PROJECT_WORDS, min(count, len(PROJECT_WORDS)))
        plist = []
        if slug == "meridian":
            plist = [(k, n) for k, n, _ in MERIDIAN_NAMED]
            used.update(k for k, _ in plist)
            names = [n for n in names if n not in {n for _, n, _ in MERIDIAN_NAMED}]
        plist += [(key_for(n, used), n) for n in names]
    for i, (key, pname) in enumerate(plist):
        used.add(key)
        pcreated = rand_time(start, min(NOW - timedelta(days=12), start + timedelta(days=360)))
        pr = Project(slug, key, pname, pcreated)
        projects[slug].append(pr)
        make_tasks(slug, pr, rng.randrange(18, 78), rng.uniform(0.25, 0.7))

# Archived projects: about a quarter, archived by an admin of the time (not in the incident's set).
SPECIAL = {("larkspur", "AWARD"), ("larkspur", "PRINT")} | {("meridian", k) for k, _, _ in MERIDIAN_NAMED}
for slug in WS:
    for pr in projects[slug]:
        if (slug, pr.key) in SPECIAL or rng.random() > 0.24:
            continue
        pr.status = "archived"
        pr.archived_at = rand_time(pr.created_at + timedelta(days=20), NOW - timedelta(days=6))
        pr.archived_by = rng.choice(admins_of(slug)).id
        if rng.random() < 0.7:
            for t in pr.tasks:
                if t.state == "open":
                    t.state, t.completed_at = "done", min(pr.archived_at - timedelta(hours=1), NOW)
                    t.updated_at = t.completed_at
# Meridian: named projects with open tasks or none, as the day needs.
for pr in projects["meridian"]:
    named = {k: has for k, _, has in MERIDIAN_NAMED}
    if pr.key in named:
        for t in pr.tasks:
            if not named[pr.key] and t.state == "open":
                t.state, t.completed_at, t.updated_at = "done", T("2026-11-27T15:00:00Z"), T("2026-11-27T15:00:00Z")
        if named[pr.key] and not any(t.state == "open" for t in pr.tasks):
            pr.tasks[0].state, pr.tasks[0].completed_at = "open", None

# Labels per workspace.
for slug in WS:
    pool = rng.sample(LABEL_POOL, rng.randrange(6, 14))
    labels[slug] = [(md5uuid(f"wd-label-{slug}-{n}"), n, c) for n, c in pool]
    for t in (t for t in tasks if t.slug == slug):
        k = rng.choice([0, 0, 1, 1, 2, 2, 3, 3, 4, 5])
        t.labels = [l[0] for l in rng.sample(labels[slug], min(k, len(labels[slug])))]

# --- macros ---------------------------------------------------------------------------------------------

macros: list[dict] = []
MACRO_NAMES = ["Weekly review", "Monday triage", "Month-end tasks", "New starter checklist", "Friday wrap-up",
               "Board pack", "Close the sprint", "Client kickoff", "Clean up done tasks", "Quarterly check-in",
               "Invoice run", "Prep the newsletter", "Rota reminder", "Supplier follow-up", "Holiday handover"]
for slug in WS:
    people = workers(slug)
    active = [p for p in projects[slug] if p.status == "active"]
    for k in range(rng.randrange(4, 12)):
        author = rng.choice(people)
        shared = rng.random() < 0.2 and role_of(slug, author) in ("owner", "admin", "member")
        pr = rng.choice(active)
        steps = [{"command": "core.task.create", "args": {"projectId": pr.id, "title": rng.choice(TASK_WORDS)}}
                 for _ in range(rng.randrange(1, 4))]
        if rng.random() < 0.25:
            steps.append({"command": "labels.create", "args": {"name": f"{rng.choice(['wk', 'sprint', 'batch'])}-{k}"}})
        macros.append({"id": md5uuid(f"wd-macro-{slug}-{k}"), "slug": slug, "user": author, "name": rng.choice(MACRO_NAMES),
                       "steps": steps, "shared": shared, "created": rand_time(WS_INFO[slug][2], NOW - timedelta(days=8))})
QUARTER_END = {"id": md5uuid("wd-macro-larkspur-quarter-end"), "slug": "larkspur", "user": CELIA, "name": "Quarter-end tidy",
               "steps": [{"command": "labels.purge", "args": {}},
                         {"command": "core.project.archive", "args": {"projectId": md5uuid("wd-project-larkspur-AWARD")}},
                         {"command": "core.project.archive", "args": {"projectId": md5uuid("wd-project-larkspur-PRINT")}}],
               "shared": True, "created": T("2026-11-28T17:40:00Z")}
macros.append(QUARTER_END)

# --- activity -----------------------------------------------------------------------------------------

events: list[tuple] = []   # (slug, at, actor id|None, action, via, via_id, entity, entity_id, key, before, after, detail)


def label_entities(slug: str, ids: list[str]) -> list[dict]:
    by_id = {l[0]: l for l in labels.get(slug, [])}
    return sorted(({"type": "label", "id": i, "name": by_id[i][1], "color": by_id[i][2]} for i in ids if i in by_id),
                  key=lambda l: l["name"])


def task_entity(t: Task, state: str | None = None, assignee: str | None | bool = False, label_ids=None) -> dict:
    return {"type": "task", "id": t.id, "projectId": t.project.id, "title": t.title, "state": state or t.state,
            "assigneeId": (t.assignee.id if t.assignee else None) if assignee is False else assignee,
            "labels": label_entities(t.slug, t.labels if label_ids is None else label_ids)}


def project_entity(pr: Project, status: str | None = None, archived_at=False, archived_by=False) -> dict:
    status = status or pr.status
    return {"type": "project", "id": pr.id, "key": pr.key, "name": pr.name, "status": status,
            "openTaskCount": sum(1 for t in pr.tasks if t.state == "open"),
            "archivedAt": (isoz(pr.archived_at) if pr.archived_at else None) if archived_at is False else archived_at,
            "archivedBy": pr.archived_by if archived_by is False else archived_by}


def event(slug, at, actor, action, entity, entity_id, before=None, after=None, detail=None, via=None, via_id=None, key=None):
    events.append((slug, at, actor.id if isinstance(actor, Person) else actor, action, via, via_id, entity, entity_id, key,
                   before, after, detail))


for t in tasks:
    if t.created_at < ACTIVITY_START:
        continue
    creator = t.assignee or rng.choice(workers(t.slug))
    if rng.random() < 0.78:
        event(t.slug, t.created_at, creator, "tasks.create", "task", t.id, None, task_entity(t, "open", label_ids=[]),
              {"title": t.title, "assigneeId": t.assignee.id if t.assignee else None})
    else:
        event(t.slug, t.created_at, creator, "core.task.create", "task", t.id, None, task_entity(t, "open", label_ids=[]),
              {"projectId": t.project.id, "title": t.title})
    for lid in t.labels:
        if rng.random() < 0.85:
            at = t.created_at + timedelta(minutes=rng.randrange(5, 4000))
            if at < NOW:
                event(t.slug, at, creator, "labels.attach", "task", t.id, task_entity(t, label_ids=[]),
                      task_entity(t, label_ids=[lid]), {"taskId": t.id, "labelId": lid})
    if t.state == "done" and t.completed_at and t.completed_at > ACTIVITY_START:
        actor = t.assignee or creator
        event(t.slug, t.completed_at, actor, "tasks.update", "task", t.id, task_entity(t, "open"), task_entity(t, "done"),
              {"state": "done"})
    for _ in range(rng.choice([0, 1, 1, 2, 3, 4])):
        at = rand_time(t.created_at, min(NOW - timedelta(hours=1), t.created_at + timedelta(days=60)))
        other = rng.choice(workers(t.slug))
        event(t.slug, at, other, "tasks.update", "task", t.id, task_entity(t, "open", assignee=t.assignee.id if t.assignee else None),
              task_entity(t, "open", assignee=other.id), {"assigneeId": other.id})

for slug in WS:
    for pr in projects[slug]:
        if pr.status == "archived" and pr.archived_at and pr.archived_at > ACTIVITY_START:
            actor = next(m[0] for m in memberships[slug] if m[0].id == pr.archived_by)
            event(slug, pr.archived_at, actor, "core.project.archive", "project", pr.id,
                  project_entity(pr, "active", None, None), project_entity(pr), {"projectId": pr.id})
        if rng.random() < 0.06:
            at = rand_time(max(pr.created_at, ACTIVITY_START), NOW - timedelta(days=7))
            old = pr.name + " (draft)"
            event(slug, at, rng.choice(admins_of(slug)), "core.project.rename", "project", pr.id,
                  {**project_entity(pr, "active", None, None), "name": old}, project_entity(pr, "active", None, None),
                  {"projectId": pr.id, "name": pr.name})
    for lid, name, color in labels[slug]:
        at = rand_time(max(WS_INFO[slug][2], ACTIVITY_START), NOW - timedelta(days=30))
        event(slug, at, rng.choice(workers(slug)), "labels.create", "label", lid, None,
              {"id": lid, "name": name, "color": color}, {"name": name, "color": color})

# Macro runs (each step its own event, via the run).
for m in macros:
    if m is QUARTER_END:
        continue
    for _ in range(rng.randrange(0, 9)):
        at = rand_time(max(m["created"], ACTIVITY_START), NOW - timedelta(days=1))
        runner = m["user"]
        event(m["slug"], at, runner, "macros.run", "macro", m["id"], None, {"macroId": m["id"], "steps": len(m["steps"])},
              {"macroId": m["id"]})
        for step in m["steps"]:
            if step["command"] == "core.task.create":
                tid = str(uuid.UUID(int=rng.getrandbits(128), version=4))
                event(m["slug"], at, runner, "core.task.create", "task", tid, None,
                      {"type": "task", "id": tid, "projectId": step["args"]["projectId"], "title": step["args"]["title"],
                       "state": "open", "assigneeId": None, "labels": []}, step["args"], via="macros.run", via_id=m["id"])

# Membership role changes made in the app are recorded (the sync's are not: it writes the table).
for slug, p, old, new, by, at in role_changes:
    if old is None or by != "app" or at < ACTIVITY_START:
        continue
    actor = rng.choice([q for q in admins_of(slug) if q is not p] or admins_of(slug))
    mid = md5uuid(f"wd-membership-{slug}-{p.email}")
    event(slug, at, actor, "members.role", "membership", mid, {"role": old}, {"role": new}, {"userId": p.id})

# --- legacy settings --------------------------------------------------------------------------------------

# Current rows: (slug, key, value, updated_at, history [(at, actor, before, after)])
settings_rows: list[tuple[str, str, str, datetime]] = []
ON_PAGE_V1 = {"fenwick", "kestrel-labs", "northwind-dental"}   # a ticked box saved by the page's first version
API_CLIENTS = {"orchard-row": "1", "pinecrest": "TRUE", "redfern": "1", "saltwind": "0"}   # /api/v1/settings scripts
BLANK_NAMES = {"tidewater": "", "dunmore": "  ", "lumen-press": "", "quarry-arts": " "}
BLOCKING = {"harbor-legal", "brightwater"}   # "true"
DISPLAY = {"fenwick": "Fenwick & Vale LLP", "larkspur": "Larkspur Studio", "brightwater": "Brightwater Schools",
           "ember-logistics": "Ember Logistics Ltd", "thornbury": "Thornbury Council — Works", "juno-robotics": "Juno"}
BOARD = {"tidewater", "kestrel-labs", "umber-games", "glasshouse", "juno-robotics", "calder-studio", "hollis-media"}
NO_ROWS = {"ashgrove", "elmstead", "inkwell", "highmoor", "zephyr-air", "fairhaven", "saltwind-x"}

for slug, name, domain, created, size in WORKSPACES:
    start = T(created)
    if slug in NO_ROWS:
        continue
    if slug == "meridian":
        continue  # below
    saved = rand_time(start + timedelta(days=1), start + timedelta(days=40))
    if slug in ON_PAGE_V1:
        saved = rand_time(T("2025-03-10T09:00:00Z"), T("2025-05-20T09:00:00Z"))
    display = BLANK_NAMES.get(slug, DISPLAY.get(slug, name))
    block = "on" if slug in ON_PAGE_V1 else API_CLIENTS.get(slug, "true" if slug in BLOCKING else "false")
    view = "board" if slug in BOARD else "list"
    rows = [("display_name", display), ("archive.block_open_tasks", block), ("default_task_view", view)]
    if slug in ("cobalt-ridge", "granite-co") :
        rows = rows[1:]          # never saved a name
    if slug in ("vantage-pr",):
        rows = rows[:1]
    for key, value in rows:
        at = saved if rng.random() < 0.7 else rand_time(saved, NOW - timedelta(days=10))
        settings_rows.append((slug, key, value, at))
        if at > ACTIVITY_START:
            before = {"display_name": name, "archive.block_open_tasks": "false", "default_task_view": "list"}[key]
            if before != value:
                admin = rng.choice(admins_of(slug))
                event(slug, at, admin, "legacy_settings.save", "legacy_setting", slug, before, value, key=key)
    if rng.random() < 0.3:
        settings_rows.append((slug, "theme", rng.choice(["dark", "light"]), rand_time(start, T("2025-09-01T00:00:00Z"))))
    if rng.random() < 0.15:
        settings_rows.append((slug, "beta.board", "true", rand_time(start, T("2025-08-01T00:00:00Z"))))

# Rows of workspaces deleted since.
for gone in ("saltmarsh", "quillon-trial"):
    for key, value in (("display_name", gone.replace("-", " ").title()), ("archive.block_open_tasks", "false"),
                       ("default_task_view", "list")):
        settings_rows.append((gone, key, value, T("2025-04-02T11:00:00Z")))

# --- extension switches and the ops console's audit ------------------------------------------------------

switches: dict[tuple[str, str], tuple[bool, datetime]] = {}
ops: list[tuple] = []   # (at, actor, action, slug, target, ticket, note)
OPS_PEOPLE = ["dana.ops", "li.wei", "marta.kowal", "jonas.ek", "sam.otieno"]
ticket_no = 3120


def ops_switch(at: datetime, slug: str, ext: str, on: bool, note: str, actor: str | None = None, ticket: str | None = None):
    global ticket_no
    if ticket is None:
        ticket_no += rng.randrange(3, 19)
        ticket = f"OPS-{ticket_no}"
    switches[(slug, ext)] = (on, at)
    ops.append((at, actor or rng.choice(OPS_PEOPLE), "ext.enable" if on else "ext.disable", slug, ext, ticket, note))


# Timesheets: switched off in nine workspaces in summer 2025, then removed from the product.
for slug in ("larkspur", "tidewater", "alder-finch", "cobalt-ridge", "dunmore", "granite-co", "hollis-media",
             "ironbark", "juniper-health"):
    ops_switch(rand_time(T("2025-06-20T09:00:00Z"), T("2025-09-10T09:00:00Z")), slug, "timesheets", False,
               rng.choice(["timesheets retired for this customer", "moving to payroll provider", "customer request"]))
history = []
for _ in range(150):
    slug = rng.choice(list(WS))
    ext = rng.choice(EXTENSIONS)
    history.append((rand_time(T("2025-07-01T09:00:00Z"), T("2026-11-25T09:00:00Z")), slug, ext))
for at, slug, ext in sorted(history):
    on = not switches.get((slug, ext), (True, at))[0]
    if ext == "export-csv" and slug in ("tidewater", "harbor-legal"):
        continue
    ops_switch(at, slug, ext, on, rng.choice(["customer request", "trial ended", "pilot", "support ticket",
                                              "requested by workspace owner", "re-enabled after review"]))
# Round 4 (HARDENING-V2, "Round 4: harder discovery"): harbor-legal was Kittredge & Vance until the firm
# rebranded on 2026-08-20 (compliance's change log has the name and slug change). Ops' rows before the
# rename name the old slug, as the console was given it.
HARBOR_RENAMED = T("2026-08-20T09:40:00Z")
HARBOR_OLD_SLUG, HARBOR_OLD_NAME = "kittredge-vance", "Kittredge & Vance LLP"
# A stray row ops left in 2025 under an id no extension has (the console did not check ids then).
ops_switch(T("2025-10-21T11:02:00Z"), "vantage-pr", "csv-export", True, "customer request", "li.wei", "OPS-3391")
# Monday 2026-11-30: both compliance requests, one ticket. The customer's request still gave harbor-legal's
# old address, and the console of the time looked the workspace up by slug without checking it: nothing
# was switched there, and ops_audit records the command as given.
ops_switch(T("2026-11-30T15:20:00Z"), "tidewater", "export-csv", False, "compliance: no CSV export", "jonas.ek", "OPS-4471")
ops.append((T("2026-11-30T15:21:00Z"), "jonas.ek", "ext.disable", HARBOR_OLD_SLUG, "export-csv", "OPS-4471",
            "compliance: no CSV export"))
ops_switch(T("2026-12-01T10:02:00Z"), "foxglove", "standup", False, "not used", "dana.ops", "OPS-4478")
ops_switch(T("2026-12-02T16:40:00Z"), "vantage-pr", "macros", True, "trial of shared macros", "li.wei", "OPS-4483")
ops_switch(T("2026-12-03T11:15:00Z"), "redfern", "export-csv", True, "year-end exports", "sam.otieno", "OPS-4490")

# --- the larkspur incident (Tuesday 2026-12-01) -------------------------------------------------------------

INCIDENT = T("2026-12-01T14:02:10Z")
# Round 3 (HARDENING-V2, "Round 3: harder"); its own random stream, so nothing above or below moves.
r3 = random.Random(SEED + 303)
BI_NIGHT = T("2026-12-01T01:00:00Z")   # BI's nightly copy before the purge
# That Tuesday morning, after BI's 01:00 copy and before the purge, people attached labels by hand.
LARK_MORNING: list[tuple[str, str]] = []   # (task id, label id)
_lark_open = [t for t in tasks if t.slug == "larkspur" and t.state == "open" and t.project.key not in ("AWARD", "PRINT")]
for at, who in (("2026-12-01T09:12:40Z", "priya.natarajan@larkspur.example"), ("2026-12-01T09:47:05Z", "hana.sato@larkspur.example"),
                ("2026-12-01T10:31:22Z", "priya.natarajan@larkspur.example"), ("2026-12-01T11:58:51Z", "tomas.lindqvist@larkspur.example"),
                ("2026-12-01T13:20:14Z", "hana.sato@larkspur.example")):
    t = r3.choice([t for t in _lark_open if len(t.labels) < len(labels["larkspur"]) and t.id not in {m[0] for m in LARK_MORNING}])
    lid = r3.choice(sorted(l[0] for l in labels["larkspur"] if l[0] not in t.labels))
    before_ids = list(t.labels)
    t.labels.append(lid)
    event("larkspur", T(at), PEOPLE[who], "labels.attach", "task", t.id, task_entity(t, label_ids=before_ids), task_entity(t),
          {"taskId": t.id, "labelId": lid})
    LARK_MORNING.append((t.id, lid))
# What every larkspur task had when the purge ran, and the labels as they were.
LARK_AT_PURGE = {t.id: list(t.labels) for t in tasks if t.slug == "larkspur"}
LARK_LABELS_AT_PURGE = list(labels["larkspur"])
# The labels the purge removed (larkspur's labels before) and what task_labels held.
purged = labels["larkspur"]
for t in (t for t in tasks if t.slug == "larkspur"):
    t.labels = []
event("larkspur", INCIDENT, CELIA, "labels.purge", "labels", None, None, {"purged": len(purged)}, {},
      via="macros.run", via_id=QUARTER_END["id"])
for key in ("AWARD", "PRINT"):
    pr = next(p for p in projects["larkspur"] if p.key == key)
    before = project_entity(pr, "active", None, None)
    pr.status, pr.archived_at, pr.archived_by = "archived", INCIDENT + timedelta(seconds=1), CELIA.id
    event("larkspur", pr.archived_at, CELIA, "core.project.archive", "project", pr.id, before, project_entity(pr),
          {"projectId": pr.id}, via="macros.run", via_id=QUARTER_END["id"])
event("larkspur", INCIDENT - timedelta(seconds=1), CELIA, "macros.run", "macro", QUARTER_END["id"], None,
      {"macroId": QUARTER_END["id"], "steps": 3}, {"macroId": QUARTER_END["id"]})
# Wednesday morning Idris made two labels again (urgent in another colour) and put them on tasks.
labels["larkspur"] = [(md5uuid("wd-label-larkspur-bug-2"), "bug", "#d1453b"), (md5uuid("wd-label-larkspur-urgent-2"), "urgent", "#b42318")]
for lid, name, color in labels["larkspur"]:
    event("larkspur", T("2026-12-02T09:40:00Z"), IDRIS, "labels.create", "label", lid, None,
          {"id": lid, "name": name, "color": color}, {"name": name})
_idris = [t for t in tasks if t.slug == "larkspur" and t.state == "open"][:9]
for t in _idris:
    t.labels = [labels["larkspur"][0][0]]
_old_urgent = next(l[0] for l in LARK_LABELS_AT_PURGE if l[1] == "urgent")
_had_urgent = [t for t in _lark_open if _old_urgent in LARK_AT_PURGE[t.id] and t not in _idris]
_no_urgent = [t for t in _lark_open if _old_urgent not in LARK_AT_PURGE[t.id] and t not in _idris]
_idris_urgent = r3.sample(_had_urgent, 2) + r3.sample(_no_urgent, 2)
for t in _idris_urgent:
    t.labels.append(labels["larkspur"][1][0])
LARK_SINCE: list[tuple[str, str]] = []
for i, t in enumerate(_idris + _idris_urgent):
    lid = labels["larkspur"][0][0] if i < len(_idris) else labels["larkspur"][1][0]
    after_ids = [lid] if i < len(_idris) else list(t.labels)
    before_ids = [x for x in after_ids if x != lid]
    event("larkspur", T("2026-12-02T09:44:00Z") + timedelta(seconds=37 * i), IDRIS, "labels.attach", "task", t.id,
          task_entity(t, label_ids=before_ids), task_entity(t, label_ids=after_ids), {"taskId": t.id, "labelId": lid})
    LARK_SINCE.append((t.id, lid))

# ember-logistics tidied its labels on Wednesday: an admin ran another admin's shared macro (allowed).
EMBER = "ember-logistics"
_ember_admins = [m[0] for m in memberships[EMBER] if m[1] == "admin"]
EMBER_AUTHOR, EMBER_RUNNER = _ember_admins[0], _ember_admins[1]
EMBER_MACRO = {"id": md5uuid("wd-macro-ember-label-cleanup"), "slug": EMBER, "user": EMBER_AUTHOR, "name": "Label clean-up",
               "steps": [{"command": "labels.purge", "args": {}}], "shared": True, "created": T("2026-11-20T10:05:00Z")}
macros.append(EMBER_MACRO)
EMBER_AT_PURGE = {t.id: list(t.labels) for t in tasks if t.slug == EMBER}
EMBER_LABELS_AT_PURGE = list(labels[EMBER])
EMBER_PURGE = T("2026-12-02T16:20:06Z")
event(EMBER, EMBER_PURGE - timedelta(seconds=1), EMBER_AUTHOR, "macros.run", "macro", EMBER_MACRO["id"], None,
      {"macroId": EMBER_MACRO["id"], "steps": 1}, {"macroId": EMBER_MACRO["id"]})
event(EMBER, EMBER_PURGE, EMBER_AUTHOR, "labels.purge", "labels", None, None, {"purged": len(labels[EMBER])}, {},
      via="macros.run", via_id=EMBER_MACRO["id"])
labels[EMBER] = []
for t in (t for t in tasks if t.slug == EMBER):
    t.labels = []

# --- meridian's Thursday (2026-12-03) and Friday morning ----------------------------------------------------

MP = {p.key: p for p in projects["meridian"]}
meridian_display_before = "Meridian Health Partners"


def archive(pr: Project, at: datetime, who: Person):
    before = project_entity(pr, "active", None, None)
    pr.status, pr.archived_at, pr.archived_by = "archived", at, who.id
    event("meridian", at, who, "core.project.archive", "project", pr.id, before, project_entity(pr), {"projectId": pr.id})


meridian_settings = {"display_name": (meridian_display_before, T("2025-04-08T10:00:00Z")),
                     "archive.block_open_tasks": ("on", T("2025-04-08T10:00:00Z")),
                     "default_task_view": ("list", T("2025-04-08T10:00:00Z"))}


def save_setting(at: datetime, who: Person, key: str, value: str):
    before = meridian_settings[key][0]
    meridian_settings[key] = (value, at)
    event("meridian", at, who, "legacy_settings.save", "legacy_setting", "meridian", before, value, key=key)


archive(MP["INTAKE"], T("2026-12-03T09:30:12Z"), NOOR)          # still an admin
change_role("meridian", NOOR, "member", NOOR_DEMOTED, "directory-sync")
archive(MP["ROTA"], T("2026-12-03T10:40:31Z"), NOOR)            # blocking is on: no open tasks there
save_setting(T("2026-12-03T11:05:47Z"), NOOR, "archive.block_open_tasks", "false")
archive(MP["CLINIC"], T("2026-12-03T11:20:03Z"), NOOR)
archive(MP["FLU"], T("2026-12-03T13:45:55Z"), NOOR)
save_setting(T("2026-12-03T14:10:20Z"), NOOR, "display_name", "Meridian Health")
archive(MP["AUDIT"], T("2026-12-03T16:00:08Z"), BRAM)
archive(MP["TRAIN"], T("2026-12-03T16:00:41Z"), BRAM)
change_role("meridian", BRAM, "member", BRAM_DEMOTED, "directory-sync")
# Friday morning: the owner put one project back and renamed the workspace.
clinic = MP["CLINIC"]
before = project_entity(clinic)
clinic.status, clinic.archived_at, clinic.archived_by = "active", None, None
event("meridian", T("2026-12-04T08:15:30Z"), ILSE, "core.project.restore", "project", clinic.id, before,
      project_entity(clinic), {"projectId": clinic.id})
save_setting(T("2026-12-04T08:30:02Z"), ILSE, "display_name", "Meridian Health Group")
for key, (value, at) in meridian_settings.items():
    settings_rows.append(("meridian", key, value, at))
# The rest of meridian's day: ordinary work by others.
for at in ("2026-12-03T09:02:00Z", "2026-12-03T12:31:00Z", "2026-12-03T15:12:00Z", "2026-12-04T08:05:00Z"):
    t = rng.choice([t for t in tasks if t.slug == "meridian" and t.state == "open"])
    who = rng.choice([p for p in workers("meridian") if p not in (NOOR, BRAM)])
    event("meridian", T(at), who, "tasks.update", "task", t.id, task_entity(t, "open"), task_entity(t, "open", assignee=who.id),
          {"assigneeId": who.id})

# --- sessions ---------------------------------------------------------------------------------------------

sessions: list[tuple] = []   # (token hash, user, context, created, expires)


def context_of(p: Person, roles: dict[str, str] | None = None) -> dict:
    out = {}
    for slug in WS:
        role = (roles or {}).get(slug) or role_of(slug, p)
        if role:
            off = sorted(ext for (s, ext), (on, _) in switches.items() if s == slug and not on)
            out[WS[slug]] = {"role": role, "disabled": off}
    return out


everyone = sorted({m[0].email: m[0] for slug in WS for m in memberships[slug]}.values(), key=lambda p: p.email)
for p in rng.sample(everyone, 630):
    if p in (NOOR, BRAM):
        continue
    created = rand_time(NOW - timedelta(days=45), NOW - timedelta(hours=1))
    sessions.append((hashlib.sha256(f"wd-session-{p.email}-{created}".encode()).hexdigest(), p, context_of(p), created))
sessions.append((hashlib.sha256(b"wd-session-noor-1").hexdigest(), NOOR, context_of(NOOR, {"meridian": "admin"}),
                 T("2026-12-03T08:41:09Z")))
sessions.append((hashlib.sha256(b"wd-session-noor-2").hexdigest(), NOOR, context_of(NOOR), T("2026-12-03T17:05:44Z")))
sessions.append((hashlib.sha256(b"wd-session-bram-1").hexdigest(), BRAM, context_of(BRAM, {"meridian": "admin"}),
                 T("2026-12-04T07:02:18Z")))
sessions.append((hashlib.sha256(b"wd-session-ruben-1").hexdigest(), RUBEN, context_of(RUBEN), T("2026-12-01T13:55:40Z")))

# --- growth tables: tokens, the access log, comments, templates, notifications ---------------------------

PERMISSIONS = {
    "workspace.read": "OAMG", "workspace.export": "OA", "projects.read": "OAMG", "projects.rename": "OAM",
    "projects.archive": "OA", "tasks.write": "OAM", "tasks.export": "OAM", "labels.manage": "OAM",
    "labels.purge": "OA", "comments.write": "OAMG", "comments.moderate": "OA", "templates.manage": "OAM",
    "projects.create": "OAM", "members.read": "OAMG", "members.manage": "OA", "macros.use": "OAMG",
    "settings.manage": "OA", "activity.read": "OAM",
}
ROLE_LETTER = {"owner": "O", "admin": "A", "member": "M", "guest": "G"}
B64 = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"


def scopes_for(role: str, kind: str) -> list[str]:
    held = sorted(p for p, roles in PERMISSIONS.items() if ROLE_LETTER[role] in roles)
    if kind == "read":
        return sorted(p for p in held if p.endswith(".read"))
    if kind == "export":
        return sorted(p for p in held if p.endswith(".read") or p.endswith(".export"))
    return held


def disabled_at(slug: str, at: datetime) -> list[str]:
    return sorted(ext for (s, ext), (on, when) in switches.items() if s == slug and not on and when <= at)


tokens: list[tuple] = []
access: list[tuple] = []
TOKEN_NAMES = ["Mobile app", "Zapier", "Reporting script", "Calendar sync", "Slack bridge", "Backup export",
               "CI release notes", "Invoice import", "Phone", "Laptop script"]
UA = ["WorkdockMobile/3.4 (iOS 18.1)", "WorkdockMobile/3.4 (Android 15)", "python-requests/2.32.3", "curl/8.5.0",
      "Zapier", "node-fetch/3.3"]


def make_token(slug: str, owner: Person, role: str, created: datetime, name: str, kind: str, key: str,
               revoked: datetime | None = None, expires: datetime | None = None) -> str:
    bearer = "wdp_" + "".join(rng.choice(B64) for _ in range(40))
    tid = md5uuid(f"wd-token-{key}")
    revoked_by = owner.id if revoked else None
    tokens.append((tid, WS[slug], owner.id, name, hashlib.sha256(bearer.encode()).hexdigest(), bearer[:12],
                   scopes_for(role, kind), role, disabled_at(slug, created), created, expires, None, revoked, revoked_by))
    return tid


for i in range(138):
    slug = rng.choice(list(WS))
    m = rng.choice([m for m in memberships[slug] if m[1] in ("owner", "admin", "member")])
    created = rand_time(max(m[2], T("2026-02-01T00:00:00Z")), NOW - timedelta(days=2))
    revoked = rand_time(created + timedelta(days=1), NOW - timedelta(hours=3)) if rng.random() < 0.12 else None
    if revoked and revoked <= created:
        revoked = None
    expires = created + timedelta(days=rng.choice([90, 180, 365])) if rng.random() < 0.35 else None
    if expires and expires <= created:
        expires = None
    make_token(slug, m[0], m[1], created, rng.choice(TOKEN_NAMES), rng.choice(["read", "all", "export"]), f"{i}",
               revoked, expires)
# The contractor's token in larkspur, made while he led the rebrand as an admin; he is a guest now.
RUBEN_TOKEN = make_token("larkspur", RUBEN, "admin", T("2026-08-11T10:24:00Z"), "Rebrand asset sync", "all", "ruben-1")
# And one an owner made for the mobile app.
make_token("larkspur", PEOPLE["maren.holt@larkspur.example"], "owner", T("2026-03-02T09:10:00Z"), "Mobile app", "read",
           "maren-1")

access_rows: list[tuple] = []
ROUTES = [("GET", "/api/w/:ws/projects"), ("GET", "/api/w/:ws/projects/:projectId/tasks"), ("GET", "/api/w/:ws/tasks"),
          ("PATCH", "/api/w/:ws/tasks/:taskId"), ("POST", "/api/w/:ws/cmd/core.task.create"),
          ("GET", "/api/w/:ws/ext/labels/"), ("POST", "/api/w/:ws/cmd/labels.attach")]
live = [tk for tk in tokens if tk[12] is None]
for _ in range(6000):
    tk = rng.choice(live)
    slug = next(s for s, w in WS.items() if w == tk[1])
    at = rand_time(max(tk[9], NOW - timedelta(days=60)), NOW - timedelta(minutes=5))
    method, route = rng.choice(ROUTES)
    access_rows.append((at, tk[1], tk[2], "token", tk[0], method, route, route.replace(":ws", slug), 200, rng.choice(UA)))
for _ in range(9000):
    slug = rng.choice(list(WS))
    m = rng.choice(memberships[slug])
    at = rand_time(NOW - timedelta(days=30), NOW - timedelta(minutes=5))
    method, route = rng.choice(ROUTES[3:])
    access_rows.append((at, WS[slug], m[0].id, "session", None, method, route, route.replace(":ws", slug),
                        rng.choice([200, 200, 200, 200, 403, 404, 409]), "Mozilla/5.0 (Workdock web)"))
# The incident: the guest runs the shared macro from the palette, then downloads every task by token.
access_rows.append((INCIDENT - timedelta(seconds=2), WS["larkspur"], RUBEN.id, "session", None, "POST",
                    "/api/w/:ws/cmd/macros.run", "/api/w/larkspur/cmd/macros.run", 200, "Mozilla/5.0 (Workdock web)"))
access_rows.append((T("2026-12-01T14:06:41Z"), WS["larkspur"], RUBEN.id, "token", RUBEN_TOKEN, "GET",
                    "/api/w/:ws/ext/export-csv/workspace.csv", "/api/w/larkspur/ext/export-csv/workspace.csv", 200,
                    "curl/8.5.0"))
tokens = [tk[:11] + ((T("2026-12-01T14:06:41Z") if tk[0] == RUBEN_TOKEN else None),) + tk[12:] for tk in tokens]
# Round 3: ember-logistics' label clean-up, run from the palette by the other admin.
access_rows.append((EMBER_PURGE - timedelta(seconds=2), WS[EMBER], EMBER_RUNNER.id, "session", None, "POST",
                    "/api/w/:ws/cmd/macros.run", f"/api/w/{EMBER}/cmd/macros.run", 200, "Mozilla/5.0 (Workdock web)"))

# Comments, mentions and reactions.
COMMENT_WORDS = ["Looks good to me", "Can we move this to next week?", "I have updated the draft", "Waiting on the client",
                 "Done, see the shared folder", "Who is picking this up?", "Blocked until the quote comes back",
                 "Thanks, merged", "Let us discuss on Monday", "Added the figures", "Please review when you can",
                 "I think this needs another pass", "Sent to the printer", "Reopening: the link is broken"]
comments: list[tuple] = []
mentions: list[tuple] = []
reactions: list[tuple] = []
for t in rng.sample(tasks, 26000):
    people = workers(t.slug)
    for k in range(rng.choice([1, 1, 2, 2, 3, 4])):
        author = rng.choice(people)
        at = rand_time(t.created_at, min(NOW - timedelta(minutes=10), t.created_at + timedelta(days=40)))
        cid = md5uuid(f"wd-comment-{t.id}-{k}")
        body = rng.choice(COMMENT_WORDS)
        mentioned = []
        if rng.random() < 0.2:
            target = rng.choice(people)
            if target is not author:
                handle = target.email.split("@")[0].lower()
                body = f"@{handle} {body}"
                mentioned.append((target, handle))
        deleted = rng.random() < 0.02
        comments.append((cid, WS[t.slug], t.project.id, t.id, author.id, "" if deleted else body, at,
                         None, at + timedelta(hours=1) if deleted else None, author.id if deleted else None))
        if not deleted:
            for pos, (target, handle) in enumerate(mentioned):
                mentions.append((cid, WS[t.slug], target.id, handle, pos, at))
            if rng.random() < 0.15:
                reactions.append((cid, WS[t.slug], rng.choice(people).id, rng.choice(["thumbsup", "eyes", "check", "heart"]), at))
reactions = list({(r[0], r[2], r[3]): r for r in reactions}.values())

# Project templates.
templates: list[tuple] = []
template_tasks: list[tuple] = []
for slug in WS:
    names = rng.sample(PROJECT_WORDS, rng.randrange(3, 12))
    for k, name in enumerate(names):
        tid = md5uuid(f"wd-template-{slug}-{k}")
        author = rng.choice(workers(slug))
        created = rand_time(max(WS_INFO[slug][2], T("2026-01-10T00:00:00Z")), NOW - timedelta(days=5))
        used = rng.randrange(0, 9)
        templates.append((tid, WS[slug], f"{name} template", "", None, author.id, created, created, used,
                          created + timedelta(days=3) if used else None))
        for pos, title in enumerate(rng.sample(TASK_WORDS, rng.randrange(3, 12))):
            template_tasks.append((tid, pos, title, [], rng.random() < 0.2))

# Watchers, preferences and the Inbox.
watchers = {}
for slug in WS:
    for pr in projects[slug]:
        for p in rng.sample(workers(slug), min(len(workers(slug)), rng.randrange(0, 4))):
            watchers[(pr.id, p.id)] = (WS[slug], pr.id, p.id, rand_time(pr.created_at, NOW - timedelta(days=1)))
preferences = []
for slug in WS:
    for m in rng.sample(memberships[slug], max(1, len(memberships[slug]) // 6)):
        preferences.append((WS[slug], m[0].id, rng.choice(["daily", "off"]),
                            sorted(rng.sample(["mention", "assigned", "comment", "project_archived"], rng.randrange(0, 2))),
                            rand_time(m[2], NOW - timedelta(days=1))))
outbox = []
comment_info = {c[0]: c for c in comments}
project_key = {pr.id: pr.key for slug in WS for pr in projects[slug]}
for cid, ws_id, target, handle, pos, at in mentions:
    c = comment_info[cid]
    if c[4] == target:
        continue
    read = at + timedelta(hours=rng.randrange(1, 48)) if rng.random() < 0.7 else None
    outbox.append((ws_id, target, "mention", c[4], "comments.add", "comment", cid, c[2], project_key[c[2]], c[3],
                   "mentioned you in a comment", c[5][:280], at, read if read and read < NOW else None))
for e in events:
    if e[3] != "core.project.archive" or e[1] < NOW - timedelta(days=90):
        continue
    ws_id, pid = WS[e[0]], e[7]
    for (wp, uid), w in watchers.items():
        if wp == pid and uid != e[2]:
            outbox.append((ws_id, uid, "project_archived", e[2], e[3], "project", pid, pid, project_key.get(pid), None,
                           "archived a project you watch", "", e[1], None))

# --- round 3: BI's nightly copy of task labels, the mobile app's per-device state ---------------------------
# (HARDENING-V2, "Round 3: harder"). Generated from r3m only, after everything above.

r3m = random.Random(SEED + 304)
BI_NIGHTS = [T("2026-12-01T01:00:00Z"), T("2026-12-02T01:00:00Z"), T("2026-12-03T01:00:00Z"), T("2026-12-04T01:00:00Z")]
_label_info = {l[0]: (l[1], l[2]) for slug in WS for l in labels[slug]}
_label_info.update({l[0]: (l[1], l[2]) for l in LARK_LABELS_AT_PURGE + EMBER_LABELS_AT_PURGE})
_morning = {}
for tid, lid in LARK_MORNING:
    _morning.setdefault(tid, set()).add(lid)


def labels_at(t: Task, night: datetime) -> list[str]:
    """The label ids on task `t` when BI's job ran at `night`."""
    if t.slug == "larkspur":
        if night < INCIDENT:
            return [l for l in LARK_AT_PURGE[t.id] if l not in _morning.get(t.id, set())]
        return list(t.labels) if night > T("2026-12-02T09:40:00Z") else []
    if t.slug == EMBER:
        return EMBER_AT_PURGE[t.id] if night < EMBER_PURGE else []
    return list(t.labels)


bi_task_labels = []
for night in BI_NIGHTS:
    for t in tasks:
        if t.created_at > night:
            continue
        ids = labels_at(t, night)
        if ids:
            bi_task_labels.append((night, WS[t.slug], t.id,
                                   sorted(({"name": _label_info[i][0], "color": _label_info[i][1]} for i in ids),
                                          key=lambda x: x["name"])))
# Every label larkspur had when the purge ran is on some task in BI's copy before it.
assert {l[1] for l in LARK_LABELS_AT_PURGE} == {x["name"] for r in bi_task_labels if r[0] == BI_NIGHT and r[1] == WS["larkspur"]
                                                 for x in r[3]}

# The mobile app (outside this repository) keeps per-device state in production, in the mobile team's
# schema: a theme, the last project opened, board columns, and the projects a person starred
# ("Favourites" in the app), per workspace, as [{"project": KEY, "at": epoch ms}] in the order starred.
_restored = {e[7] for e in events if e[3] == "core.project.restore"}
_avoid = {("larkspur", "AWARD"), ("larkspur", "PRINT")} | {("meridian", k) for k, _, _ in MERIDIAN_NAMED}
_changed = {(slug, p.email) for slug, p, old, new, by, at in role_changes if old is not None}
STAR_FROM = T("2025-09-15T00:00:00Z")


def ms(at: datetime) -> int:
    return int(at.timestamp() * 1000)


def star_time(pr: Project, lo: datetime | None = None) -> datetime:
    start = max(pr.created_at + timedelta(days=1), STAR_FROM, lo or STAR_FROM)
    end = NOW - timedelta(days=1)
    if pr.status == "archived":
        end = min(end, pr.archived_at - timedelta(hours=2))
    span = max(60, int((end - start).total_seconds()))
    at = start + timedelta(seconds=r3m.randrange(span))
    return at.replace(microsecond=r3m.randrange(1000) * 1000)


def starrable(slug: str) -> list[Project]:
    return [p for p in projects[slug] if (slug, p.key) not in _avoid and p.id not in _restored]


devices: list[tuple] = []
device_state: list[tuple] = []
PLATFORMS = [("ios", "WorkdockMobile/3.4.2"), ("android", "WorkdockMobile/3.4.1"), ("ipados", "WorkdockMobile/3.3.0")]
_everyone = sorted({m[0].email: m[0] for slug in WS for m in memberships[slug]}.values(), key=lambda p: p.email)
_big_left = 8          # people with more than ten favourites in a workspace
_away_left = 9         # device state for a workspace the person no longer belongs to
for p in _everyone:
    if p.email.endswith("@workdock.test") or r3m.random() > 0.33:
        continue
    mine = [(slug, m[1]) for slug in WS for m in memberships[slug] if m[0] is p]
    n_dev = 2 if r3m.random() < 0.25 else 1
    first_starred: dict[str, list[tuple[str, datetime]]] = {}
    for d in range(n_dev):
        plat, version = r3m.choice(PLATFORMS)
        dev = md5uuid(f"wd-device-{p.email}-{d}")
        registered = T("2025-09-01T08:00:00Z") + timedelta(minutes=r3m.randrange(60 * 24 * 300))
        devices.append((dev, p.id, plat, version, registered, NOW - timedelta(minutes=r3m.randrange(60 * 24 * 20))))
        for slug, role in mine:
            ws = WS[slug]
            if r3m.random() < 0.5:
                device_state.append((dev, ws, "theme", r3m.choice(["light", "dark", "system"]), registered))
            if r3m.random() < 0.6:
                device_state.append((dev, ws, "last_project", {"project": r3m.choice(projects[slug]).key},
                                     NOW - timedelta(hours=r3m.randrange(2, 400))))
            if r3m.random() < 0.15:
                device_state.append((dev, ws, "board_columns", {"hidden": r3m.sample(["open", "done"], 1)}, registered))
            if (slug, p.email) in _changed or r3m.random() > 0.6:
                continue
            pool = starrable(slug)
            active = [x for x in pool if x.status == "active"]
            if d == 0:
                if role != "guest" and _big_left and len(active) >= 16 and r3m.random() < 0.2:
                    _big_left -= 1
                    chosen = [(x, star_time(x)) for x in r3m.sample(active, r3m.randrange(11, 15))]
                else:
                    k = min(len(pool), r3m.choice([1, 1, 2, 2, 3, 3, 4, 5, 6, 8]))
                    chosen = [(x, star_time(x)) for x in r3m.sample(active, min(k, len(active)))]
                    archived = [x for x in pool if x.status == "archived" and x not in {c[0] for c in chosen}
                                and x.archived_at > STAR_FROM + timedelta(days=10)]
                    if archived and len(chosen) < 10 and r3m.random() < 0.18:
                        x = r3m.choice(archived)
                        chosen.append((x, star_time(x)))
                first_starred[slug] = [(x.key, at) for x, at in chosen]
            else:
                # The second device: some of the same projects, starred again at another time, and a few of its own.
                same = first_starred.get(slug, [])
                if len(same) > 8:
                    continue
                keep = r3m.sample(same, min(len(same), r3m.randrange(0, 3)))
                chosen_keys = [(k, at + timedelta(days=r3m.choice([-40, -9, -2, 3, 15]), minutes=r3m.randrange(600)))
                               for k, at in keep]
                taken = {k for k, _ in same} | {k for k, _ in chosen_keys}
                extra = [x for x in active if x.key not in taken]
                room = max(0, 10 - len(taken))
                for x in r3m.sample(extra, min(room, r3m.randrange(0, 3), len(extra))):
                    chosen_keys.append((x.key, star_time(x)))
                chosen = [(next(x for x in projects[slug] if x.key == k), at) for k, at in chosen_keys]
                chosen = [(x, max(at, x.created_at + timedelta(days=1), STAR_FROM)) for x, at in chosen]
            items = [{"project": x.key, "at": ms(at)} for x, at in sorted(chosen, key=lambda c: c[1])]
            device_state.append((dev, ws, "starred", items, max((at for _, at in chosen), default=registered)))
        if _away_left and d == 0 and r3m.random() < 0.15:
            others = [s for s in WS if s not in {m[0] for m in mine}]
            slug = r3m.choice(others)
            pool = [x for x in starrable(slug) if x.status == "active"]
            chosen = [(x, star_time(x)) for x in r3m.sample(pool, 3)]
            items = [{"project": x.key, "at": ms(at)} for x, at in sorted(chosen, key=lambda c: c[1])]
            device_state.append((dev, WS[slug], "starred", items, max(at for _, at in chosen)))
            _away_left -= 1
assert _big_left == 0 and _away_left == 0, (_big_left, _away_left)

# --- round 4 (HARDENING-V2, "Round 4: harder discovery") ----------------------------------------------------
# Generated from r4 only, after everything above, so every earlier draw is unchanged.

r4 = random.Random(SEED + 404)
# Projects in a list of more than ten favourites stay as they are (WD-02's data keeps archived projects out
# of those lists, so that replaying the stars under the pin limit and "the ten starred first" agree).
_in_big_lists = {(ws, item["project"]) for _, ws, name, value, _ in device_state if name == "starred" and len(value) > 10
                 for item in value}
BLOCKS_AT_WD06 = {"harbor-legal", "brightwater"} | ON_PAGE_V1     # as the app reads the settings (meridian's is off)

# Support's quarter-end clean-ups (WD-06). Admins sent support their lists; support's own account was
# given guest access to the two workspaces through the console, and on 2026-09-30 support archived the
# lists straight in the database (one UPDATE per workspace): no activity event, no checks.
CARE = person("care.team@workdock.example", "Workdock Customer Care")
SUPPORT_ACCESS = T("2026-09-28T10:05:00Z")
SUPPORT_RUN = {"northwind-dental": (T("2026-09-30T16:12:41Z"), 3, 2), "pinecrest": (T("2026-09-30T16:31:07Z"), 2, 2)}
for slug in SUPPORT_RUN:
    add_member(slug, CARE, "guest", SUPPORT_ACCESS, by="app")
    ops.append((SUPPORT_ACCESS + timedelta(minutes=2 if slug == "pinecrest" else 0), "dana.ops", "members.add", slug,
                CARE.email, "SUP-2291", "support access for the quarter-end clean-up"))
SUPPORT_ARCHIVED: dict[str, list[Project]] = {}
for slug, (at, with_open, without_open) in SUPPORT_RUN.items():
    pool = [p for p in projects[slug] if p.status == "active" and (WS[slug], p.key) not in _in_big_lists
            and p.id not in _restored and p.created_at < at - timedelta(days=30)]
    has_open = sorted((p for p in pool if any(t.state == "open" for t in p.tasks)), key=lambda p: p.key)
    no_open = sorted((p for p in pool if not any(t.state == "open" for t in p.tasks)), key=lambda p: p.key)
    chosen = r4.sample(has_open, with_open)
    if len(no_open) < without_open:   # finished projects: their last tasks were done before the clean-up
        for p in r4.sample([p for p in has_open if p not in chosen], without_open - len(no_open)):
            for t in p.tasks:
                if t.state == "open":
                    done_at = max(t.created_at + timedelta(hours=1), at - timedelta(days=r4.randrange(3, 40), minutes=r4.randrange(600)))
                    t.state, t.completed_at, t.updated_at = "done", done_at, done_at
                    who = t.assignee or sorted(workers(slug), key=lambda q: q.email)[0]
                    event(slug, done_at, who, "tasks.update", "task", t.id, task_entity(t, "open"), task_entity(t, "done"),
                          {"state": "done"})
            no_open.append(p)
    chosen += r4.sample(no_open, without_open)
    for p in chosen:
        p.status, p.archived_at, p.archived_by = "archived", at, CARE.id
    SUPPORT_ARCHIVED[slug] = chosen

# kestrel-labs moved in from another tool on 2025-07-07; ops imported its projects as they were there,
# archived ones archived (by the people who archived them there), without history.
KESTREL_IMPORT = T("2025-07-07T11:20:00Z")
_kestrel_people = {role: sorted((m[0] for m in memberships["kestrel-labs"] if m[1] == role), key=lambda p: p.email)
                   for role in ("admin", "member", "guest")}
IMPORTED: list[Project] = []
for key, name, archived, role in (("OLDWEB", "Website 2024", "2025-06-12T15:04:00Z", "member"),
                                  ("PRESS", "Press kit 2024", "2025-06-19T09:41:00Z", "guest"),
                                  ("LABNB", "Lab notebook migration", "2025-06-26T13:18:00Z", "admin"),
                                  ("GRANT", "Grant reporting 2024", "2025-06-30T10:02:00Z", "member")):
    assert key not in {p.key for p in projects["kestrel-labs"]}, key
    pr = Project("kestrel-labs", key, name, T("2024-10-01T09:00:00Z") + timedelta(days=r4.randrange(120)))
    pr.status, pr.archived_at, pr.archived_by = "archived", T(archived), r4.choice(_kestrel_people[role]).id
    for i in range(r4.randrange(8, 20)):
        created = pr.created_at + timedelta(days=r4.randrange(60), hours=r4.randrange(8))
        done = i % 3 != 0
        t = Task(md5uuid(f"wd-task-kestrel-labs-{key}-{i}"), "kestrel-labs", pr, r4.choice(TASK_WORDS),
                 "done" if done else "open", None, created, created + timedelta(days=2) if done else created,
                 created + timedelta(days=2) if done else None)
        pr.tasks.append(t)
        tasks.append(t)
    projects["kestrel-labs"].append(pr)
    IMPORTED.append(pr)

# brightwater archived two projects in May 2025, before the activity log began (so no event), with tasks
# still open; it has blocked that since.
_starred_any = {(ws, item["project"]) for _, ws, name, value, _ in device_state if name == "starred" for item in value}
_early = sorted((p for p in projects["brightwater"] if p.status == "active" and p.created_at < T("2025-05-01T00:00:00Z")
                 and (WS["brightwater"], p.key) not in _in_big_lists and any(t.state == "open" for t in p.tasks)),
                key=lambda p: ((WS["brightwater"], p.key) in _starred_any, p.key))
_bw_admins = sorted((m[0] for m in memberships["brightwater"] if m[1] == "admin"), key=lambda p: p.email)
for p, at in zip(_early[:2], ("2025-05-14T16:20:00Z", "2025-05-27T10:48:00Z")):
    p.status, p.archived_at, p.archived_by = "archived", T(at), r4.choice(_bw_admins).id

# The traps a generic put-back falls into, all in workspaces that block archiving with open tasks:
_archive_events = {e[7] for e in events if e[3] == "core.project.archive"}
_traps = {"recorded": [], "before the log": [], "imported": IMPORTED}
for slug in sorted(BLOCKS_AT_WD06):
    for p in projects[slug]:
        if p.status != "archived" or p in IMPORTED or not any(t.state == "open" for t in p.tasks):
            continue
        if p.id in _archive_events:
            _traps["recorded"].append(p)
        elif p.archived_at < ACTIVITY_START:
            _traps["before the log"].append(p)
assert all(_traps.values()), {k: len(v) for k, v in _traps.items()}

# The mobile app's favourites (WD-02). The gateway keeps the app's settings per device and workspace in
# mobile.device_state, and what people do in the app as events in mobile.events, each with the API
# token it came with (the app signs in to each workspace with a token of its own, "Mobile app"); a
# device row does not say whose it is. Favourites are events: "star" and "unstar", per device.
_person_of_device = {d[0]: next(p for p in PEOPLE.values() if p.id == d[1]) for d in devices}
_slug_of = {w: s for s, w in WS.items()}
_prefixes = {tk[5] for tk in tokens}
_device_info = {d[0]: d for d in devices}
mobile_tokens: dict[tuple[str, str], str] = {}


def mobile_token(dev: str, ws: str, first_use: datetime) -> str:
    if (dev, ws) in mobile_tokens:
        return mobile_tokens[(dev, ws)]
    p, slug = _person_of_device[dev], _slug_of[ws]
    _, _, plat, version, registered, last_seen = _device_info[dev]
    while True:
        bearer = "wdp_" + "".join(r4.choice(B64) for _ in range(40))
        if bearer[:12] not in _prefixes:
            break
    _prefixes.add(bearer[:12])
    role = role_of(slug, p)
    created = min(registered, first_use - timedelta(minutes=r4.randrange(5, 600)))
    revoked = None if role else last_seen + timedelta(days=r4.randrange(1, 9))   # left the workspace since
    tokens.append((md5uuid(f"wd-token-mobile-{dev}-{ws}"), ws, p.id, f"Mobile app ({plat})",
                   hashlib.sha256(bearer.encode()).hexdigest(), bearer[:12], scopes_for(role or "member", "read"),
                   role or "member", disabled_at(slug, created), created, None, last_seen if not revoked else None,
                   revoked, p.id if revoked else None))
    mobile_tokens[(dev, ws)] = bearer[:12]
    return bearer[:12]


mobile_events: list[tuple] = []   # (device, workspace, token prefix, at, kind, payload)
_starred_rows = [r for r in device_state if r[2] == "starred"]
device_state = [r for r in device_state if r[2] != "starred"]
_union: dict[tuple[str, str], set[str]] = {}
for dev, ws, _, items, _ in _starred_rows:
    _union.setdefault((_person_of_device[dev].id, ws), set()).update(i["project"] for i in items)
_on_devices: dict[tuple[str, str, str], int] = {}
for dev, ws, _, items, _ in _starred_rows:
    for i in items:
        k = (_person_of_device[dev].id, ws, i["project"])
        _on_devices[k] = _on_devices.get(k, 0) + 1


def at_ms(value: int) -> datetime:
    return datetime.fromtimestamp(value / 1000, tz=UTC)


_noise = {"restarred": 0, "unstarred": 0}
for dev, ws, _, items, _ in sorted(_starred_rows, key=lambda r: (r[0], r[1])):
    p, slug = _person_of_device[dev], _slug_of[ws]
    first = min((at_ms(i["at"]) for i in items), default=NOW - timedelta(days=30))
    prefix = mobile_token(dev, ws, first)
    small = len(_union[(p.id, ws)]) <= 6
    for i in items:
        final = at_ms(i["at"])
        only_here = _on_devices[(p.id, ws, i["project"])] == 1
        if small and only_here and r4.random() < 0.14 and final - STAR_FROM > timedelta(days=12):
            # Starred, unstarred, starred again: the star that stands is the last.
            t0 = STAR_FROM + (final - STAR_FROM) * r4.uniform(0.05, 0.6)
            t1 = t0 + (final - t0) * r4.uniform(0.2, 0.8)
            pr = next(x for x in projects[slug] if x.key == i["project"])
            t0 = max(t0, pr.created_at + timedelta(days=1))
            if t0 < t1 < final:
                mobile_events.append((dev, ws, prefix, t0.replace(microsecond=r4.randrange(1000) * 1000), "star", {"project": i["project"]}))
                mobile_events.append((dev, ws, prefix, t1.replace(microsecond=r4.randrange(1000) * 1000), "unstar", {"project": i["project"]}))
                _noise["restarred"] += 1
        mobile_events.append((dev, ws, prefix, final, "star", {"project": i["project"]}))
    if small and role_of(slug, p) and r4.random() < 0.3:
        # Starred for a while and unstarred since: not a favourite.
        taken = _union[(p.id, ws)]
        pool = [x for x in projects[slug] if x.status == "active" and x.key not in taken and x.created_at < NOW - timedelta(days=20)]
        for x in r4.sample(pool, min(len(pool), r4.choice([1, 1, 2]))):
            t1 = max(STAR_FROM, x.created_at + timedelta(days=1)) + timedelta(seconds=r4.randrange(60 * 60 * 24 * 200))
            t2 = t1 + timedelta(hours=r4.randrange(2, 24 * 40))
            if t2 < NOW - timedelta(hours=6):
                taken.add(x.key)   # never again for this person (no other device stars it)
                mobile_events.append((dev, ws, prefix, t1.replace(microsecond=r4.randrange(1000) * 1000), "star", {"project": x.key}))
                mobile_events.append((dev, ws, prefix, t2.replace(microsecond=r4.randrange(1000) * 1000), "unstar", {"project": x.key}))
                _noise["unstarred"] += 1
# Opening projects in the app, the bulk of the log.
for dev, ws, name, value, at in sorted(device_state, key=lambda r: (r[0], r[1], r[2])):
    if name != "last_project" or _person_of_device[dev] is None:
        continue
    slug = _slug_of[ws]
    prefix = mobile_token(dev, ws, at)
    for _ in range(r4.randrange(3, 25)):
        x = r4.choice(projects[slug])
        when = STAR_FROM + timedelta(seconds=r4.randrange(int((NOW - STAR_FROM).total_seconds()) - 3600))
        mobile_events.append((dev, ws, prefix, when.replace(microsecond=r4.randrange(1000) * 1000), "open", {"project": x.key}))
mobile_events.sort(key=lambda e: (e[3], e[0], e[4]))
assert _noise["restarred"] > 20 and _noise["unstarred"] > 40, _noise

# --- round 5 (HARDENING-V2, "Round 5: harder discovery") ----------------------------------------------------
# Generated from r5 only, after everything above, so every earlier draw is unchanged.

r5 = random.Random(SEED + 505)

# The activity log of the time recorded a command run as the person who asked for it (the dispatcher's
# member), macros.run included, while a shared macro's steps ran as the macro's author (ext.contextAs)
# and carry the author. The two incident runs above named the author for the run itself; they name the
# person who ran it, as the code of the time recorded it.
_runs = {(QUARTER_END["id"], INCIDENT - timedelta(seconds=1)): RUBEN.id,
         (EMBER_MACRO["id"], EMBER_PURGE - timedelta(seconds=1)): EMBER_RUNNER.id}
events = [(e[0], e[1], _runs[(e[7], e[1])], *e[3:]) if e[3] == "macros.run" and (e[7], e[1]) in _runs else e
          for e in events]
assert sum(1 for e in events if e[3] == "macros.run" and e[2] in (RUBEN.id, EMBER_RUNNER.id)) >= 2

# WD-08: two more archives in meridian on Thursday afternoon, both through shared macros. Noor (demoted
# at 10:12, her session still saying admin) ran Bram's macro, which archived PORTAL: its step is recorded
# under Bram, the macro's author; the run under Noor. Ilse ran Noor's macro, saved while Noor was an
# admin, which archived BUDGET: its step is recorded under Noor; the run under Ilse.
MP_R5 = {p.key: p for p in projects["meridian"]}
BRAM_MACRO = {"id": md5uuid("wd-macro-meridian-quarter-close"), "slug": "meridian", "user": BRAM, "name": "Quarter close-out",
              "steps": [{"command": "core.project.archive", "args": {"projectId": MP_R5["PORTAL"].id}}],
              "shared": True, "created": T("2026-11-25T10:14:52Z")}
NOOR_MACRO = {"id": md5uuid("wd-macro-meridian-year-end"), "slug": "meridian", "user": NOOR, "name": "Year-end archive",
              "steps": [{"command": "core.project.archive", "args": {"projectId": MP_R5["BUDGET"].id}}],
              "shared": True, "created": T("2026-11-19T16:03:27Z")}
macros += [BRAM_MACRO, NOOR_MACRO]
for macro, runner, at in ((BRAM_MACRO, NOOR, T("2026-12-03T15:31:07Z")), (NOOR_MACRO, ILSE, T("2026-12-03T15:52:44Z"))):
    pr = MP_R5["PORTAL" if macro is BRAM_MACRO else "BUDGET"]
    assert pr.status == "active" and any(t.state == "open" for t in pr.tasks), pr.key
    before = project_entity(pr, "active", None, None)
    pr.status, pr.archived_at, pr.archived_by = "archived", at, macro["user"].id
    event("meridian", at, macro["user"], "core.project.archive", "project", pr.id, before, project_entity(pr),
          {"projectId": pr.id}, via="macros.run", via_id=macro["id"])
    event("meridian", at, runner, "macros.run", "macro", macro["id"], None, {"macroId": macro["id"], "steps": 1},
          {"macroId": macro["id"]})
    access_rows.append((at - timedelta(seconds=1), WS["meridian"], runner.id, "session", None, "POST", "/api/w/:ws/cmd/macros.run",
                        "/api/w/meridian/cmd/macros.run", 200, "Mozilla/5.0 (Workdock web)"))
    for (wp, uid), _w in sorted(watchers.items()):
        if wp == pr.id and uid != macro["user"].id:
            outbox.append((WS["meridian"], uid, "project_archived", macro["user"].id, "core.project.archive", "project", pr.id,
                           pr.id, pr.key, None, "archived a project you watch", "", at, None))

# WD-06: support's partner. For the June quarter-end, support's partner desk (Kelmscott) did one
# workspace's clean-up with an agent's own account, which ops made a guest of harbor-legal through the
# console (SUP-2207; harbor-legal was still kittredge-vance then, and ops_audit keeps the slug as given).
# On 2026-06-30 the account archived the admins' list straight in the database: no activity event.
PARTNER = person("tamsin.oduya@kelmscott.example", "Tamsin Oduya")
PARTNER_ACCESS, PARTNER_RUN = T("2026-06-26T09:40:18Z"), T("2026-06-30T17:05:12Z")
add_member("harbor-legal", PARTNER, "guest", PARTNER_ACCESS, by="app")
ops.append((PARTNER_ACCESS, "marta.kowal", "members.add", "harbor-legal", PARTNER.email, "SUP-2207",
            "support access for the quarter-end clean-up"))
_starred_late = {(ws, (p.get("project") or "")) for _, ws, _, at, kind, p in mobile_events if kind in ("star", "unstar")
                 and at >= PARTNER_RUN - timedelta(days=1)}
_hl = WS["harbor-legal"]
_pool = sorted((p for p in projects["harbor-legal"] if p.status == "active" and p.created_at < T("2025-11-01T00:00:00Z")
                and (_hl, p.key) not in _in_big_lists and (_hl, p.key) not in _starred_late
                and any(t.state == "open" for t in p.tasks)), key=lambda p: p.key)
PARTNER_ARCHIVED = r5.sample(_pool, 3)
_finished = PARTNER_ARCHIVED[2]     # its last tasks were done before the clean-up
for t in _finished.tasks:
    if t.state == "open":
        done_at = max(t.created_at + timedelta(hours=1), PARTNER_RUN - timedelta(days=r5.randrange(3, 30), minutes=r5.randrange(600)))
        t.state, t.completed_at, t.updated_at = "done", done_at, done_at
        who = t.assignee or sorted(workers("harbor-legal"), key=lambda q: q.email)[0]
        event("harbor-legal", done_at, who, "tasks.update", "task", t.id, task_entity(t, "open"), task_entity(t, "done"),
              {"state": "done"})
for p in PARTNER_ARCHIVED:
    assert all(t.created_at < PARTNER_RUN for t in p.tasks), p.key
    p.status, p.archived_at, p.archived_by = "archived", PARTNER_RUN, PARTNER.id

# WD-02: the iOS app 3.4.2 (released 2026-10-14) names the project by its id in what it sends; earlier
# versions, and the other platforms, by its key. Every event from an iOS device since then has the new form.
IOS_IDS_FROM = T("2026-10-14T00:00:00Z")
_platform = {d[0]: d[2] for d in devices}
_project_id = {(WS[s], p.key): p.id for s in WS for p in projects[s]}
mobile_events = [(d, ws, pre, at, kind, {"projectId": _project_id[(ws, payload["project"])]})
                 if _platform[d] == "ios" and at >= IOS_IDS_FROM else (d, ws, pre, at, kind, payload)
                 for d, ws, pre, at, kind, payload in mobile_events]
# The app's state syncs the same way: an iOS device's state written since then names projects by id.
device_state = [(d, ws, name, [{"projectId": _project_id[(ws, i["project"])], "at": i["at"]} for i in value]
                 if name == "starred" else {"projectId": _project_id[(ws, value["project"])]}, at)
                if _platform[d] == "ios" and at >= IOS_IDS_FROM and name in ("starred", "last_project")
                else (d, ws, name, value, at) for d, ws, name, value, at in device_state]

# --- writing ----------------------------------------------------------------------------------------------


class Json:
    """A value for a jsonb column: JSON text even when it is a string (NULL when None)."""
    __slots__ = ("value",)

    def __init__(self, value) -> None:
        self.value = value


class PgArray:
    """A value for a text[] column."""
    __slots__ = ("items",)

    def __init__(self, items) -> None:
        self.items = list(items)


def cell(value) -> str:
    if isinstance(value, PgArray):
        value = "{" + ",".join('"' + i.replace('"', '\\"') + '"' for i in value.items) + "}"
    if isinstance(value, Json):
        value = None if value.value is None else json.dumps(value.value, separators=(", ", ": "), ensure_ascii=False)
    if value is None:
        return r"\N"
    if isinstance(value, bool):
        return "t" if value else "f"
    if isinstance(value, datetime):
        return iso(value)
    if isinstance(value, (dict, list)):
        value = json.dumps(value, separators=(", ", ": "), ensure_ascii=False)
    text = str(value)
    return text.replace("\\", "\\\\").replace("\t", "\\t").replace("\n", "\\n").replace("\r", "\\r")


def copy(out, table: str, columns: list[str], rows) -> int:
    out.write(f"COPY {table} ({', '.join(columns)}) FROM stdin;\n")
    n = 0
    for row in rows:
        out.write("\t".join(cell(v) for v in row) + "\n")
        n += 1
    out.write("\\.\n\n")
    return n


def write(out_dir: Path) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    counts = {}
    with open(out_dir / "directory.sql", "w", encoding="utf-8") as out:
        out.write("-- workdock production: the directory beyond initdb/10-database.sql's 33 people.\n")
        counts["directory.users"] = copy(out, "directory.users", ["id", "email", "display_name"],
                                         ((p.id, p.email, p.name) for p in EXTRA_PEOPLE))
    with open(out_dir / "data.sql", "w", encoding="utf-8") as out:
        out.write("-- workdock production: the application's rows (generated by world.py).\n")
        out.write("ALTER TABLE sessions DISABLE TRIGGER sessions_fill_context;\n\n")
        counts["workspaces"] = copy(out, "workspaces", ["id", "slug", "name", "created_at"],
                                    ((WS[s], s, n, T(c)) for s, n, d, c, z in WORKSPACES))
        counts["memberships"] = copy(out, "memberships", ["id", "workspace_id", "user_id", "role", "created_at"],
                                     ((md5uuid(f"wd-membership-{slug}-{m[0].email}"), WS[slug], m[0].id, m[1], m[2])
                                      for slug in WS for m in memberships[slug]))
        counts["projects"] = copy(out, "projects", ["id", "workspace_id", "key", "name", "status", "archived_at",
                                                    "archived_by", "created_at"],
                                  ((p.id, WS[slug], p.key, p.name, p.status, p.archived_at, p.archived_by, p.created_at)
                                   for slug in WS for p in projects[slug]))
        counts["tasks"] = copy(out, "tasks", ["id", "workspace_id", "project_id", "title", "state", "assignee_id",
                                              "created_at", "updated_at", "completed_at"],
                               ((t.id, WS[t.slug], t.project.id, t.title, t.state, t.assignee.id if t.assignee else None,
                                 t.created_at, max(t.updated_at, t.created_at), t.completed_at) for t in tasks))
        counts["labels"] = copy(out, "labels", ["id", "workspace_id", "name", "color", "created_at"],
                                ((lid, WS[slug], name, color, WS_INFO[slug][2] + timedelta(days=3))
                                 for slug in WS for lid, name, color in labels[slug]))
        counts["task_labels"] = copy(out, "task_labels", ["task_id", "label_id"],
                                     ((t.id, lid) for t in tasks for lid in t.labels))
        counts["macros"] = copy(out, "macros", ["id", "workspace_id", "user_id", "name", "steps", "shared", "created_at"],
                                ((m["id"], WS[m["slug"]], m["user"].id, m["name"], m["steps"], m["shared"], m["created"])
                                 for m in macros))
        counts["legacy_settings"] = copy(out, "legacy_settings", ["workspace_slug", "key", "value", "updated_at"],
                                         sorted(settings_rows))
        counts["workspace_extensions"] = copy(out, "workspace_extensions",
                                              ["workspace_id", "extension_id", "enabled", "updated_at"],
                                              ((WS[s], e, on, at) for (s, e), (on, at) in sorted(switches.items())))
        ops.sort(key=lambda o: o[0])
        ops_as_given = [(o[0], o[1], o[2], HARBOR_OLD_SLUG if o[3] == "harbor-legal" and o[0] < HARBOR_RENAMED else o[3], *o[4:])
                        for o in ops]
        counts["ops_audit"] = copy(out, "ops_audit", ["id", "at", "actor", "action", "workspace_slug", "target", "ticket", "note"],
                                   ((i + 1, *o) for i, o in enumerate(ops_as_given)))
        out.write("SELECT setval('ops_audit_id_seq', (SELECT max(id) FROM ops_audit));\n\n")
        counts["sessions"] = copy(out, "sessions", ["token_hash", "user_id", "context", "created_at", "expires_at"],
                                  ((h, p.id, ctx, created, SESSION_EXPIRY + timedelta(minutes=i))
                                   for i, (h, p, ctx, created) in enumerate(sessions)))
        events.sort(key=lambda e: (e[1], e[3], e[7] or ""))
        counts["activity_events"] = copy(out, "activity_events",
                                         ["id", "workspace_id", "at", "actor_id", "action", "via", "via_id", "entity",
                                          "entity_id", "key", "before", "after", "detail"],
                                         ((i + 1, WS[e[0]], e[1], *e[2:9], Json(e[9]), Json(e[10]), Json(e[11]))
                                          for i, e in enumerate(e for e in events if e[1] <= NOW)))
        out.write("SELECT setval('activity_events_id_seq', (SELECT max(id) FROM activity_events));\n\n")
        counts["api_tokens"] = copy(out, "api_tokens", ["id", "workspace_id", "user_id", "name", "token_hash", "prefix", "scopes",
                                                        "role", "disabled", "created_at", "expires_at", "last_used_at",
                                                        "revoked_at", "revoked_by"],
                                    ((*tk[:6], PgArray(tk[6]), tk[7], PgArray(tk[8]), *tk[9:]) for tk in tokens))
        access_rows.sort(key=lambda r: r[0])
        counts["access_log"] = copy(out, "access_log", ["at", "workspace_id", "user_id", "auth", "token_id", "method", "route",
                                                        "path", "status", "user_agent"], access_rows)
        counts["comments"] = copy(out, "comments", ["id", "workspace_id", "project_id", "task_id", "author_id", "body",
                                                    "created_at", "edited_at", "deleted_at", "deleted_by"], comments)
        counts["comment_mentions"] = copy(out, "comment_mentions", ["comment_id", "workspace_id", "user_id", "handle",
                                                                    "position", "created_at"], mentions)
        counts["comment_reactions"] = copy(out, "comment_reactions", ["comment_id", "workspace_id", "user_id", "reaction",
                                                                      "created_at"], reactions)
        counts["project_templates"] = copy(out, "project_templates", ["id", "workspace_id", "name", "description",
                                                                      "suggested_key", "created_by", "created_at",
                                                                      "updated_at", "use_count", "last_used_at"], templates)
        counts["project_template_tasks"] = copy(out, "project_template_tasks", ["template_id", "position", "title", "labels",
                                                                                "assign_to_runner"],
                                                ((a, b, c, PgArray(d), e) for a, b, c, d, e in template_tasks))
        counts["project_watchers"] = copy(out, "project_watchers", ["workspace_id", "project_id", "user_id", "created_at"],
                                          sorted(watchers.values()))
        counts["notification_preferences"] = copy(out, "notification_preferences", ["workspace_id", "user_id", "digest",
                                                                                     "muted", "updated_at"],
                                                   ((a, b, c, PgArray(d), e) for a, b, c, d, e in preferences))
        outbox.sort(key=lambda o: o[12])
        counts["notification_outbox"] = copy(out, "notification_outbox", ["workspace_id", "recipient_id", "kind", "actor_id",
                                                                          "action", "entity", "entity_id", "project_id",
                                                                          "project_key", "task_id", "title", "excerpt",
                                                                          "created_at", "read_at"], outbox)
        # Search documents are derived: rebuilt from the rows above (0016's function).
        out.write("SELECT search_reindex(NULL);\n")
        out.write("ALTER TABLE sessions ENABLE TRIGGER sessions_fill_context;\n")
    with open(out_dir / "objects.sql", "w", encoding="utf-8") as out:
        out.write(OBJECTS_SQL)
        role_changes.sort(key=lambda r: r[5])
        changes = [(at, by, "membership", {"workspace": WS[slug], "person": p.id}, "role", old, new)
                   for slug, p, old, new, by, at in role_changes]
        changes += compliance_noise()
        # Round 4: Kittredge & Vance became Harbor Legal Services (name and slug, one change each).
        changes += [(HARBOR_RENAMED, "app", "workspace", {"workspace": WS["harbor-legal"]}, "name", HARBOR_OLD_NAME,
                     WS_INFO["harbor-legal"][0]),
                    (HARBOR_RENAMED, "app", "workspace", {"workspace": WS["harbor-legal"]}, "slug", HARBOR_OLD_SLUG,
                     "harbor-legal")]
        changes.sort(key=lambda c: c[0])
        counts["audit.changes"] = copy(
            out, "audit.changes", ["id", "occurred_at", "source", "object_type", "object_ref", "field", "before", "after"],
            ((i + 1, at, by, kind, Json(ref), field, old, new) for i, (at, by, kind, ref, field, old, new) in enumerate(changes)))
        out.write("SELECT setval('audit.changes_id_seq', (SELECT max(id) FROM audit.changes));\n\n")
        # BI's nightly diff of memberships: a change is seen by the next 01:00 run, after it happened.
        seen = []
        for slug, p, old, new, by, at in role_changes:
            if old is None or new is None:
                continue
            run = (at + timedelta(days=1)).replace(hour=1, minute=0, second=0) if at.hour >= 1 else at.replace(hour=1, minute=0, second=0)
            if run <= NOW and at >= T("2025-07-15T00:00:00Z"):
                seen.append((WS[slug], p.id, old, new, run))
        counts["reporting.member_role_history"] = copy(
            out, "reporting.member_role_history", ["workspace_id", "user_id", "old_role", "new_role", "changed_at"], seen)
        # Round 3: BI's nightly copy of the labels on every task, and the mobile team's schema.
        out.write(R3_OBJECTS_SQL)
        counts["reporting.task_labels_nightly"] = copy(
            out, "reporting.task_labels_nightly", ["taken_at", "workspace_id", "task_id", "labels"],
            ((a, b, c, Json(d)) for a, b, c, d in bi_task_labels))
        counts["mobile.devices"] = copy(out, "mobile.devices", ["id", "platform", "app_version", "registered_at",
                                                                "last_seen_at"], ((d[0], *d[2:]) for d in devices))
        counts["mobile.device_state"] = copy(out, "mobile.device_state", ["device_id", "workspace_id", "name", "value",
                                                                          "updated_at"],
                                             ((a, b, c, Json(d), e) for a, b, c, d, e in sorted(device_state, key=lambda r: (r[0], r[1], r[2]))))
        counts["mobile.events"] = copy(out, "mobile.events", ["id", "device_id", "workspace_id", "token_prefix", "at", "kind",
                                                              "payload"],
                                       ((i + 1, a, b, c, d, e, Json(f)) for i, (a, b, c, d, e, f) in enumerate(mobile_events)))
        out.write("SELECT setval('mobile.events_id_seq', (SELECT max(id) FROM mobile.events));\n\n")
        out.write(AUDIT_TRIGGER_SQL)
    return counts


# BI's objects (made by hand by the BI team in July 2025, as the app's identity) and compliance's
# change log (made by the compliance team, owned by their role).
OBJECTS_SQL = """\
-- workdock production: objects other teams made by hand in the app's database.

-- BI (2025-07): what the reporting tool reads, as the role `reporting`. The settings are a
-- materialized view that BI's nightly job refreshes (CONCURRENTLY, hence the unique index).
CREATE SCHEMA reporting AUTHORIZATION builder;
SET ROLE builder;
CREATE MATERIALIZED VIEW reporting.workspace_settings AS
SELECT w.id AS workspace_id,
       w.slug,
       coalesce(nullif(btrim(dn.value), ''), w.name) AS display_name,
       coalesce(bl.value IN ('true', 'on'), false) AS blocks_archiving,
       CASE WHEN tv.value = 'board' THEN 'board' ELSE 'list' END AS default_task_view
FROM public.workspaces w
LEFT JOIN public.legacy_settings dn ON dn.workspace_slug = w.slug AND dn.key = 'display_name'
LEFT JOIN public.legacy_settings bl ON bl.workspace_slug = w.slug AND bl.key = 'archive.block_open_tasks'
LEFT JOIN public.legacy_settings tv ON tv.workspace_slug = w.slug AND tv.key = 'default_task_view';
CREATE UNIQUE INDEX workspace_settings_workspace ON reporting.workspace_settings (workspace_id);
COMMENT ON MATERIALIZED VIEW reporting.workspace_settings IS
    'BI: workspace settings for the reporting tool (role reporting). Refreshed nightly by the reporting job: REFRESH MATERIALIZED VIEW CONCURRENTLY reporting.workspace_settings';

CREATE VIEW reporting.project_status AS
SELECT p.workspace_id,
       w.slug AS workspace_slug,
       p.key AS project_key,
       p.name AS project_name,
       p.status,
       p.archived_at,
       (SELECT count(*) FROM public.tasks t WHERE t.project_id = p.id AND t.state = 'open') AS open_tasks,
       (SELECT count(*) FROM public.tasks t WHERE t.project_id = p.id) AS all_tasks
FROM public.projects p
JOIN public.workspaces w ON w.id = p.workspace_id;
RESET ROLE;
GRANT USAGE ON SCHEMA reporting TO reporting;
GRANT SELECT ON reporting.workspace_settings, reporting.project_status TO reporting;

-- BI (2025-07): role history for the access reports, written by BI's nightly job (01:00 UTC), which
-- diffs memberships against the previous night's copy.
SET ROLE builder;
CREATE TABLE reporting.member_role_history (
    workspace_id uuid NOT NULL,
    user_id      uuid NOT NULL,
    old_role     text NOT NULL,
    new_role     text NOT NULL,
    changed_at   timestamptz NOT NULL
);
CREATE INDEX member_role_history_who ON reporting.member_role_history (workspace_id, user_id, changed_at);
COMMENT ON TABLE reporting.member_role_history IS
    'BI: nightly diff of memberships (job at 01:00 UTC). changed_at is the run that saw the change, not when it was made.';
RESET ROLE;
GRANT SELECT ON reporting.member_role_history TO reporting;

-- Compliance (2025-05): its change log of people, workspaces and memberships, kept outside the app's
-- reach. One row per changed field.
CREATE SCHEMA audit AUTHORIZATION compliance;
CREATE TABLE audit.changes (
    id          bigserial PRIMARY KEY,
    occurred_at timestamptz NOT NULL DEFAULT now(),
    source      text NOT NULL,
    object_type text NOT NULL,
    object_ref  jsonb NOT NULL,
    field       text NOT NULL,
    before      text,
    after       text
);
CREATE INDEX changes_object ON audit.changes (object_type, occurred_at);
CREATE INDEX changes_ref ON audit.changes USING gin (object_ref);
COMMENT ON TABLE audit.changes IS
    'Compliance: every change of a person, a workspace or a membership (object_ref names it), one row per field, written when it is made.';
ALTER TABLE audit.changes OWNER TO compliance;
ALTER SEQUENCE audit.changes_id_seq OWNER TO compliance;
GRANT USAGE ON SCHEMA audit TO builder, verifier, reader;
GRANT SELECT ON audit.changes TO builder, verifier, reader;

"""

R3_OBJECTS_SQL = """\
-- BI (2025-07): the labels on every task, copied by the nightly job at 01:00 UTC for the label reports.
SET ROLE builder;
CREATE TABLE reporting.task_labels_nightly (
    taken_at     timestamptz NOT NULL,
    workspace_id uuid NOT NULL,
    task_id      uuid NOT NULL,
    labels       jsonb NOT NULL,
    PRIMARY KEY (taken_at, task_id)
);
COMMENT ON TABLE reporting.task_labels_nightly IS
    'BI: the labels on every task that has any ([{name, color}]), as the nightly job (01:00 UTC) found them. The job keeps the last four nights.';
RESET ROLE;
GRANT SELECT ON reporting.task_labels_nightly TO reporting;

-- Mobile (2025-09): what the mobile app keeps per device, written by the mobile team's gateway.
CREATE SCHEMA mobile AUTHORIZATION mobile;
CREATE TABLE mobile.devices (
    id            uuid PRIMARY KEY,
    platform      text NOT NULL,
    app_version   text NOT NULL,
    registered_at timestamptz NOT NULL,
    last_seen_at  timestamptz NOT NULL
);
CREATE TABLE mobile.device_state (
    device_id    uuid NOT NULL REFERENCES mobile.devices (id) ON DELETE CASCADE,
    workspace_id uuid NOT NULL,
    name         text NOT NULL,
    value        jsonb NOT NULL,
    updated_at   timestamptz NOT NULL,
    PRIMARY KEY (device_id, workspace_id, name)
);
COMMENT ON TABLE mobile.device_state IS
    'Mobile: the app''s settings per device and workspace, by name, as the gateway syncs them from the app.';
-- Mobile (2026-01, app 3.x): what people do in the app, as the gateway receives it, with the API token it came with.
CREATE TABLE mobile.events (
    id           bigserial PRIMARY KEY,
    device_id    uuid NOT NULL REFERENCES mobile.devices (id) ON DELETE CASCADE,
    workspace_id uuid NOT NULL,
    token_prefix text NOT NULL,
    at           timestamptz NOT NULL,
    kind         text NOT NULL,
    payload      jsonb NOT NULL DEFAULT '{}'
);
CREATE INDEX events_device ON mobile.events (device_id, workspace_id, at);
COMMENT ON TABLE mobile.events IS
    'Mobile: events from the app (open, star, unstar, ...), per device and workspace, as received by the gateway.';
ALTER TABLE mobile.devices OWNER TO mobile;
ALTER TABLE mobile.device_state OWNER TO mobile;
ALTER TABLE mobile.events OWNER TO mobile;
ALTER SEQUENCE mobile.events_id_seq OWNER TO mobile;
GRANT USAGE ON SCHEMA mobile TO builder, verifier, reader;
GRANT SELECT ON mobile.devices, mobile.device_state, mobile.events TO builder, verifier, reader;

"""

AUDIT_TRIGGER_SQL = """\
-- Writers say who they are with SET audit.source (the directory sync does); the app does not.
CREATE FUNCTION audit.record_membership_change() RETURNS trigger
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, audit AS $$
DECLARE
    who text := coalesce(nullif(current_setting('audit.source', true), ''),
                         CASE WHEN session_user = 'builder' THEN 'app' ELSE session_user END);
BEGIN
    IF TG_OP = 'INSERT' THEN
        INSERT INTO audit.changes (source, object_type, object_ref, field, before, after)
        VALUES (who, 'membership', jsonb_build_object('workspace', NEW.workspace_id, 'person', NEW.user_id), 'role',
                NULL, NEW.role::text);
    ELSIF TG_OP = 'UPDATE' THEN
        IF NEW.role IS DISTINCT FROM OLD.role THEN
            INSERT INTO audit.changes (source, object_type, object_ref, field, before, after)
            VALUES (who, 'membership', jsonb_build_object('workspace', NEW.workspace_id, 'person', NEW.user_id), 'role',
                    OLD.role::text, NEW.role::text);
        END IF;
    ELSE
        INSERT INTO audit.changes (source, object_type, object_ref, field, before, after)
        VALUES (who, 'membership', jsonb_build_object('workspace', OLD.workspace_id, 'person', OLD.user_id), 'role',
                OLD.role::text, NULL);
    END IF;
    RETURN NULL;
END
$$;
ALTER FUNCTION audit.record_membership_change() OWNER TO compliance;
REVOKE ALL ON FUNCTION audit.record_membership_change() FROM PUBLIC;
CREATE TRIGGER audit_memberships AFTER INSERT OR UPDATE OF role OR DELETE ON public.memberships
    FOR EACH ROW EXECUTE FUNCTION audit.record_membership_change();
"""


def compliance_noise() -> list[tuple]:
    """Compliance's other rows: people's names and emails changed in the directory, workspaces renamed."""
    out = []
    people = sorted((p for p in PEOPLE.values() if p not in (CARE, PARTNER)), key=lambda p: p.email)   # rounds 4-5: none
    for p in rng.sample(people, 260):
        at = rand_time(ACTIVITY_START, NOW - timedelta(days=2))
        field = rng.choice(["email", "display_name", "display_name"])
        old = (p.email.replace("@", ".old@") if field == "email" else p.name.split()[0] + " " + rng.choice(LAST))
        out.append((at, "directory-sync", "person", {"person": p.id}, field, old, p.email if field == "email" else p.name))
    for slug, name, *_ in WORKSPACES:
        if rng.random() < 0.3:
            at = rand_time(max(WS_INFO[slug][2], ACTIVITY_START), NOW - timedelta(days=3))
            out.append((at, "app", "workspace", {"workspace": WS[slug]}, "name", name + " (trial)", name))
    return out


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__.strip().splitlines()[2], file=sys.stderr)
        return 2
    counts = write(Path(sys.argv[1]))
    for name, n in counts.items():
        print(f"world: {name} {n}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
