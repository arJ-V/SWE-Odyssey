# Third-party notices

The repository's own code, the eleven sequences and the test fixtures are under the MIT licence in
[LICENSE](LICENSE). The files below come from other projects and keep their own licence.

| Where | What | Licence |
|---|---|---|
| `odyssey/templates/egress/gost.yaml` | sidecar proxy configuration taken from the Harbor 0.22 agent framework | Harbor's licence |
| `scripts/atlas/templates/compose/odyssey-platform/seccomp-browser.json` | the seccomp profile of [Playwright](https://github.com/microsoft/playwright) 1.65.2 (`utils/docker/seccomp_profile.json`, Docker's default profile plus user namespaces), Copyright Microsoft Corporation | Apache-2.0 |

Container images, Python, Go, Rust and npm packages are pinned by version and installed at build
time; none is included in this repository. The earlier draft task sets built from HTTrack and
DuckDB issues, with their notices, are on the `archive/pre-release` branch.
