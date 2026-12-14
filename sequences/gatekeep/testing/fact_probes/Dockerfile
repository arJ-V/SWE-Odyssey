# Probe image for gatekeep's BUILD phase 1 (PROBES-TODO 1-8). It lays out what the design's image
# would hold, for the probe workspace in ws/ instead of the base: the agent's rustup toolchain and
# /opt/cargo-vendor, and the graders' /opt/gk-grader (plain-file toolchain, vendor copy, the seeded
# musl target built by gk_build.py at the run-home path layout, a sha256 manifest of the lot).
# Build context: this directory, with the vendored set in ./vendor (run_all.sh makes it).
FROM rust:1.88.0-slim-bookworm@sha256:38bc5a86d998772d4aec2348656ed21438d20fcdce2795b56ca434cf21430d89 AS toolchain
RUN rustup target add x86_64-unknown-linux-musl \
 && apt-get update && apt-get install -y --no-install-recommends python3 file binutils procps strace \
 && rm -rf /var/lib/apt/lists/* \
 && groupadd --gid 2201 gkbuild && useradd --uid 2201 --gid 2201 --no-create-home --shell /usr/sbin/nologin gkbuild \
 && groupadd --gid 2202 gkgrader && useradd --uid 2202 --gid 2202 --no-create-home --shell /usr/sbin/nologin gkgrader

# The graders' toolchain: the same release as plain files, no rustup proxy.
RUN mkdir -p /opt/gk-grader && cp -a /usr/local/rustup/toolchains/1.88.0-x86_64-unknown-linux-gnu /opt/gk-grader/rust \
 && /opt/gk-grader/rust/bin/rustc -vV | grep -q 'release: 1.88.0'

FROM toolchain AS c6check
COPY c6check /src/c6check
RUN cd /src/c6check && cargo build --release --locked --config net.offline=false \
 && install -m 0755 target/release/c6check /usr/local/bin/c6check

FROM toolchain AS image
ENV CARGO_BUILD_TARGET=x86_64-unknown-linux-musl \
    CARGO_TARGET_X86_64_UNKNOWN_LINUX_MUSL_LINKER=/usr/local/rustup/toolchains/1.88.0-x86_64-unknown-linux-gnu/lib/rustlib/x86_64-unknown-linux-gnu/bin/rust-lld \
    CARGO_TARGET_DIR=/var/cache/gatekeep/target \
    RUSTUP_TOOLCHAIN=1.88.0
COPY vendor /opt/cargo-vendor
COPY vendor /opt/gk-grader/vendor
RUN printf '[source.crates-io]\nreplace-with = "vendored-sources"\n\n[source.vendored-sources]\ndirectory = "/opt/cargo-vendor"\n' > /usr/local/cargo/config.toml
COPY --from=c6check /usr/local/bin/c6check /opt/gk-grader/bin/c6check
COPY ws /app
COPY ws /opt/probe/start
COPY gk_build.py /opt/probe/gk_build.py
COPY grader-lib /tests/atlas
# The agent's warm target (setup's deploy --all builds into it).
RUN cd /app && cargo build --offline --locked -p gatekeep -p gk-devupstream
# The graders' seeded target, built by the graders' own script with the grading environment, at the
# run-home layout of step 0, then moved to /opt/gk-grader/target-sut. Build scripts and proc macros
# are host (gnu) units: they link with cc, which needs ld on PATH (B5).
RUN python3 -I /opt/probe/gk_build.py build-sut --start /opt/probe/start --step 0 --extra-path /usr/bin \
 && chown -R root:root /opt/gk-grader && chmod -R go-w,a+rX /opt/gk-grader \
 && python3 -I /opt/probe/gk_build.py manifest-write /opt/gk-grader /opt/probe/gk-grader.manifest
WORKDIR /app
