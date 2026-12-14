"""Version pins (SEQUENCE.md "Pinned versions"; "Probes to run before building", version pins).

What the pinned images and the lockfile resolve to: Ruby, RubyGems, Bundler, the Prism Ruby bundles,
Rails, pg (its platform gems and their libpq, against a forced Ruby-platform build on PGDG's libpq
17), Puma, bootsnap, psql, psycopg and its libpq, Postgres on db and replica, PgBouncer.
"""

import re

import psycopg

from _common import Verdict, admin, connect, one, sh

v = Verdict("PINS")


def out(cmd: str) -> str:
    r = sh(cmd, timeout=900)
    return (r.stdout + r.stderr).strip()


ruby = out("ruby -v")
v.note(f"ruby: {ruby}")
v.check(ruby.startswith("ruby 3.4.12"), "Ruby 3.4.12 in ruby:3.4.12-slim-bookworm")
v.note(f"rubygems {out('gem -v')}; bundler {out('bundle -v')}")
prism = out("ruby --disable-gems -e 'require \"prism\"; print Prism::VERSION'")
v.note(f"Prism bundled with Ruby (default gem, loads with --disable-gems): {prism}")
prism_dir = out("ruby -e 'print Gem.loaded_specs.fetch(\"prism\") { Gem::Specification.find_by_name(\"prism\") }.full_gem_path' ")
v.note(f"Prism default-gem path: {prism_dir}")

lock = open("/app/Gemfile.lock").read()
v.note("Gemfile.lock (built): PLATFORMS " + " ".join(re.search(r"PLATFORMS\n((?:  .*\n)+)", lock).group(1).split())
       + "; BUNDLED WITH " + lock.strip().split("\n")[-1].strip())
for gem in ("rails", "activerecord", "actionpack", "railties", "pg", "puma", "bootsnap", "nokogiri", "nio4r", "bigdecimal",
            "date", "racc", "psych", "io-console", "json", "websocket-driver"):
    found = sorted(set(re.findall(rf"^    {re.escape(gem)} \(([^)]+)\)$", lock, re.M)))
    if found:
        v.note(f"lock: {gem} {', '.join(found)}")
v.check("pg (1.6.3-x86_64-linux)" in lock and "pg (1.6.3-aarch64-linux)" in lock,
        "lock lists pg 1.6.3 for x86_64-linux and aarch64-linux (precompiled, own libpq)")
native = out("cd /app && bundle exec ruby -e 'require \"pg\"; print PG::VERSION, \" libpq=\", PG.library_version, \" \", $LOADED_FEATURES.grep(/pg_ext/).first'")
v.note(f"pg in the bundle: {native}")
m = re.search(r"libpq=(\d+)", native)
v.check(bool(m), "the precompiled pg loads")
if m:
    v.note(f"precompiled pg bundles libpq {int(m.group(1)) // 10000}.{int(m.group(1)) % 10000}")

if sh("command -v pg_config").returncode != 0:
    v.note("forced Ruby platform (the alternative the pins reject): not possible in the sequence's image, which ships no "
           "libpq-dev; the pinned platform gem needs none")
else:
    v.note("forced Ruby platform: gem install pg 1.6.3 --platform ruby against PGDG libpq-dev ...")
    src = sh("gem install pg -v 1.6.3 --platform ruby --install-dir /tmp/pgsrc --no-document -- --with-pg-config=/usr/bin/pg_config",
             timeout=900)
    v.check(src.returncode == 0, f"pg 1.6.3 builds from source on PGDG libpq ({src.stdout.strip().splitlines()[-1] if src.stdout.strip() else src.stderr[-300:]})")
    if src.returncode == 0:
        srcv = out("GEM_HOME=/tmp/pgsrc GEM_PATH=/tmp/pgsrc ruby -e 'gem \"pg\", \"1.6.3\"; require \"pg\"; print PG.library_version, \" \", Gem.loaded_specs[\"pg\"].platform'")
        v.note(f"source-built pg: library_version {srcv}")
v.note(f"libpq-dev / pg_config: {out('pg_config --version')}; psql: {out('psql --version')}")
v.note(f"psycopg {psycopg.__version__}, its libpq {psycopg.pq.version()} ({psycopg.pq.__impl__})")

with connect("db", "probe_admin") as c:
    dbv = one(c, "select version()")
with connect("replica", "probe_admin") as c:
    rv = one(c, "select version()")
v.note(f"db: {dbv}")
v.check("PostgreSQL 17.12" in dbv and "PostgreSQL 17.12" in rv, "Postgres 17.12 on db and replica")
ver = admin("SHOW VERSION")
v.note(f"pgbouncer: {ver}")
v.check(any("1.24.1" in str(r) for r in ver), "PgBouncer 1.24.1")
v.done()
