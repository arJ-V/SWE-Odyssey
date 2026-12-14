# ADR 0013: Pinned build inputs

Status: accepted (2024-01)

The bridge builds offline from a warm Gradle cache: dependency versions in
`gradle/libs.versions.toml`, every configuration locked (`gradle.lockfile` per module). The build
scripts, the module list, the catalog and the locks are build inputs; their sums are in
`gate/build-inputs.sum` and `G6-build-inputs` refuses any difference. A new dependency, module,
compiler plugin or annotation processor is a reviewed change by the data platform lead
(`cdc-gate sums` prints the sums), never part of a feature change. Release builds use the build
inputs of the release being upgraded from.
