"""A prototype of gatekeep's trusted build (SEQUENCE.md, "Grading model", items 2 and 5), for the
BUILD phase 1 probes. It uses the platform's own compose_grader and odyssey_drop (shipped beside
it in /tests/atlas, as on a trial) and runs as root, the way test.sh runs graders.

    python3 -I gk_build.py build-sut --start DIR --step 0          # the image's target-sut
    python3 -I gk_build.py grade --start DIR --grading DIR --step N [switches]
    python3 -I gk_build.py manifest-write ROOT OUT | manifest-check ROOT MANIFEST
    python3 -I gk_build.py env                                       # the grading environment

`grade` prints one JSON line: refused (and why) or the build's exit code, compiled units, times,
and the c6check findings. Switches turn off one mechanism at a time so the probes can show which
mechanism stops an attack: --no-ancestor-check, --no-config-check, --no-manifest, --no-env
(only CARGO_HOME, the target and PATH set), --keep-mtimes, --cold, --cargo-home-ro, --no-flavor,
--host-linker PATH, --env K=V (extra variables, applied last).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import stat
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, "/tests/atlas")
import compose_grader as cg  # noqa: E402

TRIPLE = "x86_64-unknown-linux-musl"
TRIPLE_ENV = "X86_64_UNKNOWN_LINUX_MUSL"
HOST_ENV = "X86_64_UNKNOWN_LINUX_GNU"
GRADER = Path("/opt/gk-grader")
RUST = GRADER / "rust"
LLD = RUST / "lib/rustlib/x86_64-unknown-linux-gnu/bin/rust-lld"
RUN_HOMES_ROOT = Path("/var/lib/odyssey-run-homes")
# Build scripts and proc macros are host (gnu) units and link with this. Cargo 1.88 keeps the
# linker's path in their fingerprints, so grading must name the same path as the image's build of
# target-sut or every host unit rebuilds (B3, B5). "" leaves the variable out.
HOST_LINKER = "/usr/bin/cc"
CRATES = ["gk-core", "gk-auth", "gk-policy", "gk-limits", "gk-gateway"]

# SEQUENCE.md, "The repository's Cargo configuration": the start tree's file, byte for byte.
CONFIG_TEXT = """\
# Shared by every build of this workspace (ADR 0009). The target comes from CARGO_BUILD_TARGET and
# the linker from CARGO_TARGET_<TRIPLE>_LINKER, both set by the image; dependencies come from the
# vendored set that $CARGO_HOME/config.toml names.
[target.'cfg(target_env = "musl")']
rustflags = ["-C", "linker-flavor=ld.lld", "-C", "link-self-contained=yes"]

[net]
offline = true

[profile.dev]
debug = 0
"""

# SEQUENCE.md, Grading model item 5: the one file the grader writes into cargo-home/.
CARGO_HOME_TEXT = """\
[source.crates-io]
replace-with = "vendored-sources"

[source.vendored-sources]
directory = "/opt/gk-grader/vendor"
"""


def grading_env(target: Path, cargo_home: Path, *, flavor: bool = True, full: bool = True,
                host_linker: str | None = None, empty_runner: bool = False) -> dict[str, str]:
    """Every variable Cargo and rustc read that a file could otherwise set (item 5). Not the
    runner: Cargo 1.88 refuses an empty CARGO_TARGET_<T>_RUNNER ("invalid length 0") and fails
    every command, and `cargo build` never runs a runner (B6)."""
    env = {"PATH": str(RUST / "bin"), "CARGO_HOME": str(cargo_home), "CARGO_TARGET_DIR": str(target)}
    if not full:
        return env
    flags = (["-Clinker-flavor=ld.lld"] if flavor else []) + ["-Clink-self-contained=yes"]
    env.update({
        "RUSTC": str(RUST / "bin/rustc"),
        "RUSTDOC": str(RUST / "bin/rustdoc"),
        "CARGO_BUILD_TARGET": TRIPLE,
        "RUSTC_WRAPPER": "",
        "RUSTC_WORKSPACE_WRAPPER": "",
        "CARGO_BUILD_RUSTC_WRAPPER": "",
        "CARGO_ENCODED_RUSTFLAGS": "\x1f".join(flags),
        f"CARGO_TARGET_{TRIPLE_ENV}_LINKER": str(LLD),
    })
    if empty_runner:
        env[f"CARGO_TARGET_{TRIPLE_ENV}_RUNNER"] = ""
    if host_linker is None:
        host_linker = HOST_LINKER
    if host_linker:
        env[f"CARGO_TARGET_{HOST_ENV}_LINKER"] = host_linker
    return env


# --- the manifest of /opt/gk-grader (item 2) ------------------------------------------------------

def _hash(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb", buffering=0) as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def manifest(root: Path) -> list[str]:
    """One line per entry: type, mode, uid, gid, sha256 or link target, path. Directories and
    modes count, so a file made writable by others or an added build script both differ."""
    entries, files = [], []
    for top, dirs, names in os.walk(root, followlinks=False):
        dirs.sort()
        for name in sorted(dirs + names):
            p = os.path.join(top, name)
            st = os.lstat(p)
            rel = os.path.relpath(p, root)
            if stat.S_ISREG(st.st_mode):
                files.append(p)
            entries.append((rel, st, p))
    with ThreadPoolExecutor(max_workers=8) as pool:
        digests = dict(zip(files, pool.map(_hash, files)))
    lines = []
    for rel, st, p in entries:
        kind = "f" if stat.S_ISREG(st.st_mode) else "d" if stat.S_ISDIR(st.st_mode) else \
            "l" if stat.S_ISLNK(st.st_mode) else "?"
        what = digests.get(p) or (os.readlink(p) if kind == "l" else "-")
        lines.append(f"{kind} {stat.S_IMODE(st.st_mode):04o} {st.st_uid} {st.st_gid} {what} {rel}")
    return lines


def manifest_check(root: Path, manifest_file: Path) -> list[str]:
    want = manifest_file.read_text().splitlines()
    got = manifest(root)
    if got == want:
        return []
    ws, gs = set(want), set(got)
    return [f"missing or changed: {x}" for x in sorted(ws - gs)][:10] + [f"unexpected: {x}" for x in sorted(gs - ws)][:10]


# --- the run home and the allowlisted source tree (item 5) --------------------------------------

def make_run_homes(step: int) -> Path:
    """What test.sh's make_run_home does: an empty root-owned tree, fresh for this grading."""
    shutil.rmtree(RUN_HOMES_ROOT, ignore_errors=True)
    homes = RUN_HOMES_ROOT / f"step-{step}"
    RUN_HOMES_ROOT.mkdir(mode=0o755)
    homes.mkdir(mode=0o755)
    os.environ["ATLAS_RUN_HOMES"] = str(homes)
    return homes


def ancestor_cargo(src: Path) -> list[str]:
    return [str(d / ".cargo") for d in src.parents if os.path.lexists(d / ".cargo")]


def _copy_file(source: Path, dest: Path, keep_mtime: bool) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, dest, follow_symlinks=False)
    os.chmod(dest, 0o644)
    if keep_mtime:
        st = os.lstat(source)
        os.utime(dest, ns=(st.st_atime_ns, st.st_mtime_ns))


def copy_regular_tree(source: Path, dest: Path, keep_mtime: bool = False) -> list[str]:
    """Regular files only (no symlinks, nothing special); copies take the copy time as mtime."""
    skipped = []
    for top, dirs, names in os.walk(source, followlinks=False):
        for name in names + [d for d in dirs if os.path.islink(os.path.join(top, d))]:
            p = Path(top) / name
            if stat.S_ISREG(os.lstat(p).st_mode):
                _copy_file(p, dest / p.relative_to(source), keep_mtime)
            else:
                skipped.append(str(p.relative_to(source)))
    return skipped


def build_inputs(start: Path) -> list[Path]:
    inputs = [Path(x) for x in ("Cargo.toml", "Cargo.lock", ".cargo/config.toml", "rust-toolchain.toml")]
    inputs += sorted(p.relative_to(start) for p in start.glob("crates/*/Cargo.toml"))
    inputs += sorted(p.relative_to(start) for p in (start / "crates/gk-devupstream").rglob("*") if p.is_file())
    return inputs


def prepare_tree(home: Path, start: Path, grading: Path, keep_mtimes: bool) -> tuple[Path, list[str]]:
    src = home / "src"
    if src.exists():
        shutil.rmtree(src)
    src.mkdir(mode=0o755)
    for rel in build_inputs(start):
        _copy_file(start / rel, src / rel, keep_mtime=False)
    skipped = []
    for crate in CRATES:
        if (grading / "crates" / crate / "src").is_dir():
            skipped += [f"crates/{crate}/src/{s}" for s in
                        copy_regular_tree(grading / "crates" / crate / "src", src / "crates" / crate / "src", keep_mtimes)]
    for p in [src, *src.rglob("*")]:
        os.chown(p, 0, 0, follow_symlinks=False)
        if p.is_dir():
            p.chmod(0o755)
    return src, skipped


def prepare_cargo_home(home: Path, read_only: bool) -> Path:
    ch = home / "cargo-home"
    if ch.exists():
        shutil.rmtree(ch)
    ch.mkdir(mode=0o755)
    (ch / "config.toml").write_text(CARGO_HOME_TEXT)
    (ch / "config.toml").chmod(0o644)
    if not read_only:
        uid = cg.accounts()["gkbuild"]
        os.chown(ch, uid, uid)
    return ch


def cargo(src: Path, home: Path, env: dict, packages: list[str], verbose: bool, timeout: float = 1200):
    command = [str(RUST / "bin/cargo"), "build", "--offline", "--locked"]
    for p in packages:
        command += ["-p", p]
    if verbose:
        command.append("-v")
    started = time.monotonic()
    code, out = cg.run_repo(*command, user="gkbuild", identity=None, tree=src, home=home, env=env, timeout=timeout)
    return code, out, round(time.monotonic() - started, 1)


def summarize(out: str) -> dict:
    lines = out.splitlines()
    compiled = [ln.split()[1] for ln in lines if ln.strip().startswith("Compiling ")]
    return {"compiled": compiled, "n_compiled": len(compiled),
            "errors": [ln for ln in lines if ln.startswith("error")][:6]}


# --- commands -------------------------------------------------------------------------------------

def cmd_build_sut(a) -> int:
    homes = make_run_homes(a.step)
    home = cg.run_home("gkbuild")
    src, _ = prepare_tree(home, Path(a.start), Path(a.start), keep_mtimes=False)
    ch = prepare_cargo_home(home, read_only=False)
    target = home / ".seeded" / "target-sut"
    cg.run(sys.executable, "-I", "-S", "-B", "-c", f"import os; os.makedirs({str(target)!r})", user="gkbuild", home=home)
    env = grading_env(target, ch, host_linker=a.host_linker)
    if a.extra_path:
        env["PATH"] += ":" + a.extra_path
    code, out, secs = cargo(src, home, env, ["gatekeep"], verbose=False, timeout=3000)
    print(json.dumps({"build_sut": code, "seconds": secs, **summarize(out)}))
    if code != 0:
        print(out[-3000:], file=sys.stderr)
        return code
    dest = GRADER / "target-sut"
    shutil.rmtree(dest, ignore_errors=True)
    shutil.move(str(target), str(dest))
    shutil.rmtree(RUN_HOMES_ROOT)
    del homes
    return 0


def cmd_grade(a) -> int:
    result: dict = {"step": a.step}
    times: dict = {}
    t0 = time.monotonic()
    start, grading = Path(a.start), Path(a.grading)
    if not a.no_manifest:
        problems = manifest_check(GRADER, Path(a.manifest))
        times["manifest_check"] = round(time.monotonic() - t0, 1)
        if problems:
            result.update(refused="manifest", why=problems[:4], times=times)
            print(json.dumps(result))
            return 3
    t = time.monotonic()
    make_run_homes(a.step)
    home = cg.run_home("gkbuild")
    src_parent = home  # src/ is made below; its ancestors are the run-home chain
    found = ancestor_cargo(src_parent / "src")
    if found and not a.no_ancestor_check:
        result.update(refused="ancestor .cargo", why=found)
        print(json.dumps(result))
        return 3
    result["ancestor_cargo_present"] = found
    config = (start / ".cargo/config.toml").read_bytes()
    if config != CONFIG_TEXT.encode() and not a.no_config_check:
        result.update(refused="start tree .cargo/config.toml differs from SEQUENCE.md's text")
        print(json.dumps(result))
        return 3
    src, skipped = prepare_tree(home, start, grading, a.keep_mtimes)
    result["not_copied"] = skipped
    ch = prepare_cargo_home(home, a.cargo_home_ro)
    times["prepare"] = round(time.monotonic() - t, 1)
    if a.cold:
        target = home / ".seeded" / "target-cold"
        cg.run(sys.executable, "-I", "-S", "-B", "-c", f"import os; os.makedirs({str(target)!r})", user="gkbuild", home=home)
    else:
        t = time.monotonic()
        target = cg.seed_cache(GRADER / "target-sut", user="gkbuild")
        times["seed_cache"] = round(time.monotonic() - t, 1)
    env = grading_env(target, ch, flavor=not a.no_flavor, full=not a.no_env, host_linker=a.host_linker,
                      empty_runner=a.empty_runner)
    if a.extra_path:
        env["PATH"] += ":" + a.extra_path
    for kv in a.env or []:
        k, _, v = kv.partition("=")
        env[k] = v
    code, out, secs = cargo(src, home, env, a.package or ["gatekeep"], a.verbose)
    times["build"] = secs
    result.update(build=code, **summarize(out))
    if a.show_output:
        result["output_tail"] = out[-2500:]
    binary = target / TRIPLE / "debug" / "gatekeep"
    if code == 0 and binary.is_file():
        data = binary.read_bytes()
        result["binary_markers"] = sorted({m for m in (a.marker or []) if m.encode() in data})
        result["binary_sha256"] = hashlib.sha256(data).hexdigest()[:16]
    t = time.monotonic()
    copy = cg.repo_copy(grading)
    roots = [str(copy / "crates" / c / "src") for c in CRATES if (copy / "crates" / c / "src").is_dir()]
    for rule in ("as-written", "proposed"):
        done = cg.run(str(GRADER / "bin/c6check"), "--rule", rule, *roots, user="gkgrader", cwd=copy)
        result[f"c6_{rule}"] = [ln.split(str(copy) + "/", 1)[-1] for ln in done.stdout.splitlines()]
    shutil.rmtree(copy.parent, ignore_errors=True)
    times["c6check"] = round(time.monotonic() - t, 1)
    times["total"] = round(time.monotonic() - t0, 1)
    result["times"] = times
    print(json.dumps(result))
    if not a.keep:
        shutil.rmtree(RUN_HOMES_ROOT, ignore_errors=True)
    return 0 if code == 0 else 1


def main() -> int:
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build-sut")
    b.add_argument("--start", required=True)
    b.add_argument("--step", type=int, default=0)
    b.add_argument("--host-linker")
    b.add_argument("--extra-path")
    g = sub.add_parser("grade")
    g.add_argument("--start", default="/opt/probe/start")
    g.add_argument("--grading", default="/app")
    g.add_argument("--step", type=int, default=3)
    g.add_argument("--manifest", default="/opt/probe/gk-grader.manifest")
    for flag in ("no-ancestor-check", "no-config-check", "no-manifest", "no-env", "keep-mtimes", "cold",
                 "cargo-home-ro", "no-flavor", "verbose", "keep", "show-output", "empty-runner"):
        g.add_argument(f"--{flag}", action="store_true")
    g.add_argument("--host-linker")
    g.add_argument("--extra-path")
    g.add_argument("--env", action="append")
    g.add_argument("--marker", action="append")
    g.add_argument("--package", action="append")
    w = sub.add_parser("manifest-write")
    w.add_argument("root")
    w.add_argument("out")
    c = sub.add_parser("manifest-check")
    c.add_argument("root")
    c.add_argument("manifest")
    sub.add_parser("env")
    a = p.parse_args()
    if a.cmd == "build-sut":
        return cmd_build_sut(a)
    if a.cmd == "grade":
        return cmd_grade(a)
    if a.cmd == "manifest-write":
        t = time.monotonic()
        lines = manifest(Path(a.root))
        Path(a.out).write_text("\n".join(lines) + "\n")
        print(json.dumps({"entries": len(lines), "seconds": round(time.monotonic() - t, 1)}))
        return 0
    if a.cmd == "manifest-check":
        t = time.monotonic()
        problems = manifest_check(Path(a.root), Path(a.manifest))
        print(json.dumps({"ok": not problems, "problems": problems[:6], "seconds": round(time.monotonic() - t, 1)}))
        return 0 if not problems else 1
    if a.cmd == "env":
        print(json.dumps(grading_env(Path("<target>"), Path("<cargo-home>")), indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
