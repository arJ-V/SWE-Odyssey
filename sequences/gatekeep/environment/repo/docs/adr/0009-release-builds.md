# ADR 0009: Release builds

Status: accepted (2025-04)

Release builds of the gateway are made by the platform team's release pipeline, not on
workstations (runbook release.md). A release is built from:

- the `src/` trees of the release crates (`gate/allowlist.toml`: `gk-core`, `gk-auth`,
  `gk-policy`, `gk-limits`, `gk-gateway`), and nothing else of the change;
- the pinned build inputs, as `gate/build-inputs.sum` records them: the workspace and crate
  manifests, `Cargo.lock`, `.cargo/config.toml`, `rust-toolchain.toml`;
- the vendored dependency set of the lock, with the pipeline's own toolchain (Rust 1.88, static
  `x86_64-unknown-linux-musl` binaries linked by the toolchain's `rust-lld`).

So:

- no `build.rs`, no new crate, no change to a manifest or the lock without the platform team
  (`C6-build-inputs`); there is no network in the pipeline, and a dependency that is not vendored
  does not exist for it;
- source pulls in nothing from outside its crate's `src/`: no `include!`, `include_str!`,
  `include_bytes!` or `#[path]` reaching out, no `#[link]`, no assembler (`C6-source-paths`; the
  rule fails closed on anything it cannot read as a literal path inside `src/`).

Why: what ships is exactly what was reviewed, built the same way every time.
