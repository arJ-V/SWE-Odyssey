# ADR 0015: Policy tests and partner SDKs

Status: accepted (2026-02)

Two things we hand-check at every change, written down once so that a change has to keep them:
what our policy bundles decide, and what partners' code does with our tokens.

## Policy tests

### Context

ADR 0003 has two checks of a bundle: the linter (`gatectl check-policy`, the file on its own) and
the gateway's compiler (the bundle against the running system). Neither says what a bundle
*decides*. `policies/matrix.toml` does, against a running gateway with credentials issued for the
run (runbook policy-deploy.md), which is the last word but slow, needs a database and a gateway,
and lives in one file for every bundle. A reviewer of a new version had no quick answer to "what
did this change decide differently?", and a version that kept every rule id could still change a
decision nobody had written down.

### Decision

**Suites.** Each bundle may have a suite, `policies/tests/<name>.toml`, with expectations for
named requests:

```toml
bundle = "route/bulk"

[credentials.exporter]
kind = "root"                 # a root token; "key" for an API key
tenant = "t-acme"
scopes = ["files:read", "bulk:export"]

[[case]]
name = "the export scope exports files"
credential = "exporter"
path = "/t/t-acme/files/bulk/export/all"     # canonical (ADR 0004); method defaults to GET
expect = "allow"                             # or "deny"
rule = "route/bulk:bulk-export"              # optional: the deciding rule, or "none"
```

A deny may pin its `code` (`policy_denied`, `scope_missing`, `credential_not_accepted`). A suite
holds the cases about its bundle, including the cases where another layer decides first (an
export across tenants is the tenant layer's deny, and belongs in `bulk.toml` as much as in
`tenant-isolation.toml`).

**The runner** is `gk_policy::expect` (`crates/gk-policy/src/expect.rs` and `expect/`). A case runs
through what the gateway does before an upstream sees a request, in the gateway's order: the
route (`gateway/routes.toml`, `Snapshot::lookup`), the route's credential kinds, a write route's
`scope`, then the layers (`gk_policy::engine::evaluate`) over the **newest version of every
bundle under `policies/`**, which is what `gatectl deploy` activates (ADR 0003, "Versions"). It
is the engine the gateway runs, not a model of it. `cargo test -p gk-policy --test policies` runs
every suite (`-- --nocapture` prints the report); it is part of `cargo test --workspace` and takes
milliseconds. `GK_POLICY_ONLY=route/bulk` runs one suite; `GK_POLICY_REPO` and `GK_POLICY_TESTS`
point the runner at another checkout or another directory of suites.

**What fails a run.** A case whose answer differs, and any input the runner could not use: a suite
that does not parse, names an undefined credential or a path no route takes, a bundle file whose
contents disagree with its name. The report also lists the bundles with no suite and the rules of
the newest versions that decide no case. Those are information for the author of a version, not
failures: some rules match credentials no suite can name (below).

**A new version updates its suite in the same change.** A version that changes a decision a case
pins (a rule retired, a scope required, a principal narrowed) fails the suite until the case says
what the version now decides; that is the point. A case is changed to the new decision, never
deleted to make the run pass: a decision that is no longer wanted is a case with the new answer.

**Credentials.** Cases name root tokens and API keys with the tenant and scopes they were issued
with. A token's `jti` can be given, for rules that name one token. Nothing is signed: the runner
builds the principal the auth slot would make of a verified credential. Children and Basic logins
are not case kinds; a child is policy's `token` kind with its parent's tenant, so a case for it is
a root token with the child's scopes.

**What the tests do not check.** They do not compile bundles against the running system. Principal
kinds, the scope catalog, and supersession against the deployed version are the gateway's check
(ADR 0003, "The two checks"), and need the database; `gatectl deploy --rehearse` runs them on a
copy of production before a release (ADR 0011). A suite passes on what the files say: a version
the gateway refuses passes its suite as written, and only the rehearsal (or the gateway's log)
shows the refusal. Nor do they see bundles that exist only in the database: versions pushed from
the console are not in the repository until they are pulled (ADR 0011, runbook policy-deploy.md),
and `gatectl policy status` is where they show. The matrix against a running gateway stays the
check that a release behaves; the suites are the fast check that a change says what it decides.

### Consequences

- Every bundle change carries its decisions in review: the diff of a suite is the diff of
  behaviour.
- `cargo test` fails on a policy change that forgot a decision, before any deploy.
- The tests can be wrong in the way the files are wrong (a scope the catalog does not have), and
  are silent about the database. Nobody should read a green run as "production will do this".

## Partner SDKs

### Context

Partners hand narrower credentials to their own subcontractors and batch jobs: a child of their
integration token (ADR 0002, "Children"). Each partner wrote its own client for the child
endpoint, and three of them got it wrong in the same way: they sent only the fields they meant to
change, and the endpoint, which takes a full request, minted children with no scopes at all, which
the partners' jobs then failed with.

### Decision

We publish two SDKs with the same API, kept in this repository:

- `sdk/python/gktoken` (Python 3.9+, standard library only);
- `sdk/ts/gktoken` (TypeScript, Node 20 or a browser; no dependencies, not even `@types/node`).

Both offer `inspect(token)`, what a token claims, read without its key, and `attenuate(token,
caveat)`, a child narrowed by a caveat: any of `scopes`, `expires_in`, `prefix`, `label`. A caveat
names what it narrows; what it leaves out the child keeps from the parent, so the SDK writes the
parent's scopes and prefix into the request. Today `attenuate` calls the child endpoint (`GK_GATEWAY`
or a `Client` names the gateway) and returns the child exactly as the gateway minted it.

**Shared vectors.** `sdk/vectors/*.json` pin the token format and the SDKs' behaviour: tokens with
their claims, signature and inspection (`roots.json`, signed with a key of their own), strings that
are not tokens (`malformed.json`), and caveats with the request they make or the error they raise
(`children.json`). They are checked in three languages: Python and TypeScript by the SDKs' suites,
and Rust by `crates/gk-auth/tests/sdk_vectors.rs`, which signs the tokens with `token::sign`,
verifies them with `token::verify` and reads the requests as the endpoint's `ChildRequest`. A
change to the token format changes the vectors, and all three must agree before it ships.

**Tests.** `sdk/test.sh` runs both SDKs' suites and the Rust side. The Rust vectors are part of
`cargo test --workspace`; the SDK suites compile TypeScript and so are `#[ignore]`d there (`cargo
test -p gk-auth --test sdk_vectors -- --ignored`). Nothing reaches the network: the client tests
use fakes, and the live tests (a real child used against a running gateway) run only when
`GK_LIVE_GATEWAY` and `GK_LIVE_TOKEN` are set (the Python suite's `tests/test_live.py`).

### Consequences

- The workstation image carries Node 20 and a pinned TypeScript compiler.
- A partner's subcontractor can be given a narrower credential in three lines, and support can ask
  for what `inspect` shows instead of the token itself.
- `inspect` cannot say whether the gateway will accept a token: it has no key. The SDKs say so,
  and never decide trust from it.
