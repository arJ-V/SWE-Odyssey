# Runbook: releasing the Ruby SDK

The `crateline_client` gem (`sdk/ruby/`, ADR 0014).

1. Tests: `ruby sdk/ruby/test/run.rb` (no server, no bundle).
2. Version: bump `CratelineClient::VERSION` (`sdk/ruby/lib/crateline_client/version.rb`) following semantic
   versioning: a new resource or model field is a minor release; a removed or renamed method a major one.
3. `sdk/ruby/CHANGELOG.md`: one section for the version, with what partners must do, if anything.
4. `sdk/ruby/docs/partner-api.md`: every customer-key endpoint the release covers, with its gem call. It must
   agree with `docs/api.md`.
5. Build: `cd sdk/ruby && gem build crateline_client.gemspec`.
6. Tag `sdk-ruby-v<version>` and attach the built gem to the release; partners install from it.
7. Announce to partners through their account managers, with the changelog section.

## Compatibility

- Models keep keys they do not know, so an API field added after a gem release is readable as
  `model["field"]` until the next release adds an accessor.
- The gem never removes a method in a minor release; deprecated methods warn for one minor release first.
- Partner order events (ADR 0010) are not parsed by the gem; their payload has its own version.
