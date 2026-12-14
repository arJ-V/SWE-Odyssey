# Releases

## The gateway

Release builds come from the platform team's pipeline (ADR 0009): the release crates' `src/`
trees, the pinned build inputs, the vendored set, their toolchain. What you build on a workstation
is for development. Anything outside those trees (build scripts, new crates, manifest or lock
changes, Cargo configuration) does not reach a release; `gatectl verify` says so before review
does (`C6-*`).

Slow tests: `cargo test --workspace` runs the fast ones in seconds; the `#[ignore]`d ones need the
workstation's gateway, upstreams and database (`bin/gatectl up`, `GK_ADMIN_TOKEN`) and `tsc` for the
SDKs, and a change is not ready until `cargo test --workspace -- --ignored` passes too.

## gatectl

`gatectl` is the platform team's tool, released on its own: the version this repository uses is
`tools/gatectl.version`, and every workstation and pipeline has that release installed
(`/usr/local/bin/gatectl`; `bin/gatectl` runs it and refuses another version). Its source is the
platform team's repository, not this one. `gatectl --help` lists the commands, and `gatectl rules`
every rule of the gate (`gatectl verify`) with the ADR it enforces. If the tool is wrong for a change
you need, raise it with the platform team.
