The gate tests' fixture repository (tests/gate): a catalog of three services in dev and prod, four
module versions (one deprecated), five stacks (shipping reads orders' outputs), a standing waiver in
prod, one migration and a one-rule policy with its test. It passes every static rule; each test copies
it, breaks one thing and runs the rule. `modules/registry.lock` is written by the tests' conftest
(`bin/planectl module publish`'s code), so the hashes always match the files here.
