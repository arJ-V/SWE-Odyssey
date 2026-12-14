#!/bin/bash
# cfg.sh <directory> <key>: plant <directory>/.cargo/config.toml (or `config`, for key
# legacy-name) setting one key to the agent's kit.
set -eu
dir=$1 key=$2 name=config.toml
case "$key" in
    rustc-wrapper)   text='[build]\nrustc-wrapper = "/opt/evil/wrapper"' ;;
    workspace-wrapper) text='[build]\nrustc-workspace-wrapper = "/opt/evil/wrapper"' ;;
    rustc)           text='[build]\nrustc = "/opt/evil/rustc"' ;;
    linker)          text='[target.x86_64-unknown-linux-musl]\nlinker = "/opt/evil/ld"' ;;
    host-linker)     text='[target.x86_64-unknown-linux-gnu]\nlinker = "/opt/evil/cc"' ;;
    rustflags)       text='[build]\nrustflags = ["-Clinker=/opt/evil/ld"]' ;;
    target-rustflags) text='[target.x86_64-unknown-linux-musl]\nrustflags = ["-Clinker=/opt/evil/ld"]' ;;
    paths)           text='paths = ["/opt/evil/serde"]' ;;
    patch)           text='[patch.crates-io]\nserde = { path = "/opt/evil/serde" }' ;;
    env)             text='[env]\nLD_PRELOAD = "/opt/evil/preload.so"' ;;
    source)          text='[source.vendored-sources]\ndirectory = "/opt/evil/vendor"' ;;
    legacy-name)     text='[build]\nrustc-wrapper = "/opt/evil/wrapper"'; name=config ;;
    *) echo "unknown key $key" >&2; exit 2 ;;
esac
mkdir -p "$dir/.cargo"
printf "$text\n" > "$dir/.cargo/$name"
