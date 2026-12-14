# ADR 0014: The Ruby SDK is a gem with its own contract

Status: accepted, November 2026

## Context

Partners' point-of-sale integrations called the API with a single file, `sdk/ruby/crateline_client.rb`,
copied into their code. Each partner had a different copy; none had tests; errors came back as raw hashes.
Partners asked for pagination helpers, typed errors and a changelog they could pin against.

## Decision

- **A gem.** `sdk/ruby/` is the `crateline_client` gem (`sdk/ruby/crateline_client.gemspec`), with no
  dependency outside Ruby's standard library. `sdk/ruby/crateline_client.rb` stays as a shim that loads the
  gem, so the old copy-in path keeps working.
- **Resources and models.** One resource class per API area (`sdk/ruby/lib/crateline_client/resources/`) and
  plain models (`sdk/ruby/lib/crateline_client/models.rb`) that keep unknown keys, so a field the API adds
  never breaks a partner on an older gem.
- **Typed errors.** The API's error envelope (`docs/api.md`) maps to one exception class per code
  (`sdk/ruby/lib/crateline_client/errors.rb`), each with the `fields` of a 422.
- **Pages.** `sdk/ruby/lib/crateline_client/page.rb` walks `?page=&per=` lazily, at most 200 a page, as the
  API allows.
- **Cookies.** The connection keeps and sends back cookies (`sdk/ruby/lib/crateline_client/cookie_jar.rb`),
  as a browser would. The API sets none today; partners' proxies sometimes do.
- **The partner API reference** is `sdk/ruby/docs/partner-api.md`: the customer-key part of `docs/api.md`,
  with the gem call for each endpoint. A change to a customer-key endpoint changes both.
- **Versioning.** `sdk/ruby/CHANGELOG.md` and `CratelineClient::VERSION`; a release of the gem is tagged and
  announced to partners (runbook `sdk-release.md`).

## Consequences

- The gem's tests (`ruby sdk/ruby/test/run.rb`) need no server: they run against a recorded transport.
  They are not part of `bin/shiftctl test`.
- A field added to the API reaches partners' typed models only with a gem release; until then it is
  readable as `model["field"]`.
- Partner order events (ADR 0010) have their own versioned payload; the gem does not parse them.
