#!/usr/bin/env python3
"""P14: a synthetic Go module at streamyard's base size (SEQUENCE.md 5.2: about 840k characters of
Go in pkg/, internal/ and cmd/, plus about 200k of tests), with the design's dependency shape
(core pkg/ packages imported by every internal/ sink and by cmd/), on franz-go, pgx and hamba/avro.
Only for timing builds and tests; nothing here is meant to be read.

    p14_gen.py <out_dir> [--scale 1.0]
"""
import random
import sys
from pathlib import Path

CORE = ["consume", "codec", "registry", "dlq", "topics", "eventtime", "stores", "kafkax", "pg", "ledger",
        "money", "metrics"]
INTERNAL = ["orders", "kiosk", "daily", "refunds", "payments", "audit", "api", "finance", "verifysink", "ops",
            "sandbox", "deploy", "streamctl"]
CMDS = ["sy-orders", "sy-kiosk-json", "sy-daily", "sy-refunds", "sy-payments", "sy-audit", "sy-api",
        "sy-finance-export", "sy-ops", "streamctl"]
# characters of non-test Go per package group (5.2)
BUDGET = {"core": 245_000, "internal": 545_000, "cmd": 50_000}
TEST_BUDGET = 200_000

rng = random.Random(14)


def ident(prefix: str) -> str:
    return prefix + "".join(rng.choice("abcdefghijklmnopqrstuvwxyz") for _ in range(6)).capitalize()


def func_body(pkg: str, deps: list[str], n: int) -> str:
    """A function that does ordinary work and calls into its dependencies."""
    lines = [f"\tout := make(map[string]int64, len(in))", "\tvar total int64"]
    lines.append("\tfor i, v := range in {")
    lines.append(f"\t\tkey := strings.ToLower(strings.TrimSpace(v.Name)) + \"/\" + strconv.Itoa(i)")
    lines.append("\t\tswitch {")
    lines.append("\t\tcase v.Amount < 0:")
    lines.append(f"\t\t\treturn nil, fmt.Errorf(\"{pkg}: negative amount for %s: %w\", v.Name, ErrInvalid)")
    lines.append("\t\tcase v.Amount > limit:")
    lines.append("\t\t\tout[key] = limit")
    lines.append("\t\tdefault:")
    lines.append("\t\t\tout[key] = v.Amount")
    lines.append("\t\t}")
    lines.append("\t\ttotal += out[key]")
    lines.append("\t}")
    for d in deps[:2]:
        lines.append(f"\tif _, err := {d}.Summarize{n % 7}(in2{d}(in), limit); err != nil {{")
        lines.append(f"\t\treturn nil, fmt.Errorf(\"{pkg} via {d}: %w\", err)")
        lines.append("\t}")
    lines.append("\tif total == 0 && len(in) > 0 {")
    lines.append("\t\treturn out, errors.New(\"" + pkg + ": nothing counted\")")
    lines.append("\t}")
    lines.append("\treturn out, nil")
    return "\n".join(lines)


def package_file(pkg: str, path: str, deps: list[str], idx: int, kind: str) -> str:
    imports = ["errors", "fmt", "strconv", "strings", "time", "context"]
    extra = []
    if pkg in ("consume", "kafkax", "dlq", "topics") or (kind == "internal" and idx == 0):
        extra.append('"github.com/twmb/franz-go/pkg/kgo"')
    if pkg in ("pg", "ledger") or (kind == "internal" and idx == 1):
        extra.append('"github.com/jackc/pgx/v5"')
    if pkg in ("codec", "registry"):
        extra.append('"github.com/hamba/avro/v2"')
    dep_imports = [f'"synthy/{"pkg/" + d}"' for d in deps]
    out = [f"// Code for {path}: synthetic (P14 timing only).", f"package {pkg}", "", "import ("]
    out += [f'\t"{i}"' for i in imports] + [f"\t{e}" for e in extra] + [f"\t{d}" for d in dep_imports] + [")", ""]
    out.append("var _ = time.Second")
    out.append("var _ = context.Background")
    if any("kgo" in e for e in extra):
        out.append(f"func record{idx}(t string, v []byte) *kgo.Record {{ return &kgo.Record{{Topic: t, Value: v}} }}")
        out.append(f"var _ = record{idx}")
    if any("pgx" in e for e in extra):
        out.append(f"func conn{idx}(ctx context.Context, url string) (*pgx.Conn, error) {{ return pgx.Connect(ctx, url) }}")
        out.append(f"var _ = conn{idx}")
    if any("avro" in e for e in extra):
        out.append(f"func schema{idx}(s string) (avro.Schema, error) {{ return avro.Parse(s) }}")
        out.append(f"var _ = schema{idx}")
    for d in deps:
        out.append(f"func in2{d}{idx}(in []Item) []{d}.Item {{ r := make([]{d}.Item, len(in)); for i, v := range in "
                   f"{{ r[i] = {d}.Item{{Name: v.Name, Amount: v.Amount}} }}; return r }}")
    return "\n".join(out) + "\n", deps


def gen_package(root: Path, rel: str, pkg: str, deps: list[str], budget: int, kind: str) -> int:
    d = root / rel
    d.mkdir(parents=True, exist_ok=True)
    common = [f"// Package {pkg}: synthetic (P14).", f"package {pkg}", "", 'import "errors"', "",
              "// Item is the unit every function works on.", "type Item struct {", "\tName   string", "\tAmount int64", "}",
              "", f"var ErrInvalid = errors.New(\"{pkg}: invalid\")", ""]
    # every package exports Summarize0..6 for its importers
    for k in range(7):
        common.append(f"func Summarize{k}(in []Item, limit int64) (int64, error) {{\n\tvar t int64\n\tfor _, v := range in {{\n"
                      f"\t\tif v.Amount > limit {{\n\t\t\treturn 0, ErrInvalid\n\t\t}}\n\t\tt += v.Amount*{k + 1}\n\t}}\n\treturn t, nil\n}}\n")
    (d / "doc.go").write_text("\n".join(common))
    written, idx = 0, 0
    while written < budget:
        header, ds = package_file(pkg, f"{rel}/f{idx}.go", deps, idx, kind)
        parts = [header]
        size = len(header)
        n = 0
        while size < 3500:
            name = ident("Compute") + str(n)
            stype = ident("Spec") + str(n)
            fields = "\n".join(f"\t{ident('F')} {rng.choice(['string', 'int64', 'bool', '[]string', 'time.Duration'])} "
                               f"`yaml:\"f{j}\" json:\"f{j}\"`" for j in range(rng.randint(3, 8)))
            body = func_body(pkg, [f"{x}" for x in ds], n)
            for x in ds:
                body = body.replace(f"in2{x}(in)", f"in2{x}{idx}(in)")
            fn = (f"// {stype} configures {name}.\ntype {stype} struct {{\n{fields}\n}}\n\n"
                  f"// {name} folds the items into per-key amounts, capped at limit.\n"
                  f"func {name}(in []Item, limit int64) (map[string]int64, error) {{\n{body}\n}}\n")
            parts.append(fn)
            size += len(fn)
            n += 1
        text = "\n".join(parts)
        (d / f"f{idx}.go").write_text(text)
        written += len(text)
        idx += 1
    return written


def gen_tests(root: Path, rels: list[tuple[str, str]], budget: int) -> int:
    written = 0
    i = 0
    while written < budget:
        rel, pkg = rels[i % len(rels)]
        cases = "\n".join(f'\t\t{{"case{j}", []Item{{{{Name: "a{j}", Amount: {j}}}, {{Name: "b{j}", Amount: {j * 3}}}}}, {j * 4}}},'
                          for j in range(40))
        text = (f"package {pkg}\n\nimport \"testing\"\n\nfunc TestSummarize{i}(t *testing.T) {{\n\tcases := []struct {{\n"
                f"\t\tname string\n\t\tin   []Item\n\t\twant int64\n\t}}{{\n{cases}\n\t}}\n\tfor _, c := range cases {{\n"
                f"\t\tt.Run(c.name, func(t *testing.T) {{\n\t\t\tgot, err := Summarize0(c.in, 1<<40)\n"
                f"\t\t\tif err != nil || got != c.want {{\n\t\t\t\tt.Fatalf(\"%s: got %d, %v\", c.name, got, err)\n\t\t\t}}\n"
                f"\t\t}})\n\t}}\n}}\n")
        (root / rel / f"z{i}_test.go").write_text(text)
        written += len(text)
        i += 1
    return written


def main() -> None:
    out = Path(sys.argv[1])
    scale = float(sys.argv[3]) if len(sys.argv) > 3 and sys.argv[2] == "--scale" else 1.0
    out.mkdir(parents=True, exist_ok=True)
    src_mod = Path("/opt/sy-probe-src/go.mod").read_text().replace("module syprobe", "module synthy")
    (out / "go.mod").write_text(src_mod)
    (out / "go.sum").write_text(Path("/opt/sy-probe-src/go.sum").read_text())
    total = 0
    rels = []
    for i, pkg in enumerate(CORE):
        deps = CORE[max(0, i - 2):i]          # a layered core
        total += gen_package(out, f"pkg/{pkg}", pkg, deps, int(BUDGET["core"] * scale / len(CORE)), "core")
        rels.append((f"pkg/{pkg}", pkg))
    for pkg in INTERNAL:
        deps = rng.sample(CORE, 4)
        total += gen_package(out, f"internal/{pkg}", pkg, deps, int(BUDGET["internal"] * scale / len(INTERNAL)), "internal")
        rels.append((f"internal/{pkg}", pkg))
    for cmd in CMDS:
        d = out / "cmd" / cmd
        d.mkdir(parents=True, exist_ok=True)
        imps = rng.sample(INTERNAL, 3) + rng.sample(CORE, 2)
        imports = "\n".join(f'\t"synthy/{"internal" if x in INTERNAL else "pkg"}/{x}"' for x in imps)
        calls = "\n".join(f"\t_, _ = {x}.Summarize1(nil, 1)" for x in imps)
        filler = "\n".join(f"// {ident('note')} {ident('x')} {ident('y')}" for _ in range(int(BUDGET['cmd'] * scale / len(CMDS) / 40)))
        text = f"package main\n\nimport (\n\t\"fmt\"\n{imports}\n)\n\n{filler}\nfunc main() {{\n{calls}\n\tfmt.Println(\"{cmd}\")\n}}\n"
        (d / "main.go").write_text(text)
        total += len(text)
    tests = gen_tests(out, rels, int(TEST_BUDGET * scale))
    files = len(list(out.rglob("*.go")))
    print(f"p14: {files} Go files, {total} chars of code, {tests} chars of tests")


if __name__ == "__main__":
    main()
