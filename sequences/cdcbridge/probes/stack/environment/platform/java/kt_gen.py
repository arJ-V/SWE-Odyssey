#!/usr/bin/env python3
"""P11-P14 (cdcbridge): a synthetic Gradle 8.12.1 / Kotlin 2.1.20 multi-module project at the
design's base size and module graph (SEQUENCE.md 2.6 and 5.2: about 0.9 M characters of Kotlin in
15 modules plus about 230k of tests), on the design's dependencies (PgJDBC 42.7.4, duckdb_jdbc
1.1.3, kotlinx-serialization, Clikt). Only for timing builds; nothing here is meant to be read.

    kt_gen.py <out_dir> [--scale 1.0]
"""
import random
import sys
from pathlib import Path

# module -> (dependencies, chars of main code)
MODULES = {
    "core": ([], 110_000), "policy": (["core"], 70_000), "source": (["core", "policy"], 85_000),
    "warehouse": (["core", "policy"], 90_000), "apply": (["core", "policy", "warehouse", "source"], 105_000),
    "bootstrap": (["core", "source", "warehouse"], 40_000), "parity": (["core", "policy", "warehouse", "apply"], 55_000),
    "dump": (["core", "warehouse"], 32_000), "marts": (["core", "warehouse"], 95_000),
    "exports": (["core", "marts", "warehouse"], 55_000), "dq": (["core", "warehouse"], 40_000),
    "observe": (["core", "source", "warehouse"], 35_000),
    "app": (["core", "policy", "source", "warehouse", "apply", "observe"], 50_000),
    "cli": (["core", "policy", "source", "warehouse", "apply", "bootstrap", "parity", "dump", "marts", "exports", "dq",
             "observe"], 70_000),
    "testkit": (["core", "warehouse"], 20_000),
}
TEST_CHARS = 230_000
rng = random.Random(13)


def word() -> str:
    return "".join(rng.choice("abcdefghijklmnopqrstuvwxyz") for _ in range(7))


def kfile(module: str, deps: list[str], idx: int, target: int) -> str:
    pkg = f"com.fernbrook.cdc.{module}"
    imports = [f"import com.fernbrook.cdc.{d}.Api as {d.capitalize()}Api" for d in deps]
    extra = []
    if module == "source" and idx == 0:
        extra.append("import org.postgresql.replication.LogSequenceNumber")
    if module == "warehouse" and idx == 0:
        extra.append("import org.duckdb.DuckDBConnection")
    if module == "core" and idx == 0:
        extra.append("import kotlinx.serialization.Serializable")
    out = [f"package {pkg}", "", *imports, *extra, ""]
    if module == "core" and idx == 0:
        out.append("@Serializable\ndata class WireRecord(val lsn: Long, val table: String, val values: Map<String, String?>)\n")
    if module == "source" and idx == 0:
        out.append("fun lsnOf(text: String): Long = LogSequenceNumber.valueOf(text).asLong()\n")
    if module == "warehouse" and idx == 0:
        out.append("fun isDuck(c: java.sql.Connection): Boolean = c is DuckDBConnection\n")
    n = 0
    size = sum(len(x) for x in out)
    while size < target:
        cls = word().capitalize() + str(n)
        fields = [(word(), rng.choice(["String", "Long", "Int", "Boolean", "String?"])) for _ in range(rng.randint(3, 7))]
        props = ",\n    ".join(f"val {f}: {t}" for f, t in fields)
        calls = "\n".join(f"        total += {d.capitalize()}Api.weigh(rows.take({k + 1}))" for k, d in enumerate(deps[:3]))
        text = f'''/** {cls} keeps one row's worth of {module} bookkeeping. */
data class {cls}(
    {props}
)

/** Folds rows into per-key amounts for {cls}, capped at [limit]. */
fun fold{cls}(rows: List<Row>, limit: Long): Map<String, Long> {{
    val out = LinkedHashMap<String, Long>(rows.size)
    var total = 0L
    for ((i, r) in rows.withIndex()) {{
        val key = r.name.trim().lowercase() + "/" + i
        val v = when {{
            r.amount < 0 -> throw IllegalArgumentException("{module}: negative amount for ${{r.name}}")
            r.amount > limit -> limit
            else -> r.amount
        }}
        out[key] = v
        total += v
    }}
    if (rows.isNotEmpty()) {{
{calls if calls else "        total += 0"}
    }}
    check(total >= 0) {{ "{module}: overflow in {cls}" }}
    return out
}}

'''
        out.append(text)
        size += len(text)
        n += 1
    return "\n".join(out)


def gen(root: Path, scale: float) -> None:
    root.mkdir(parents=True, exist_ok=True)
    (root / "gradle").mkdir(exist_ok=True)
    (root / "gradle" / "libs.versions.toml").write_text('''[versions]
kotlin = "2.1.20"
serialization = "1.7.3"
postgresql = "42.7.4"
duckdb = "1.1.3"
clikt = "5.0.1"
junit = "5.11.3"

[libraries]
serialization-json = { module = "org.jetbrains.kotlinx:kotlinx-serialization-json", version.ref = "serialization" }
postgresql = { module = "org.postgresql:postgresql", version.ref = "postgresql" }
duckdb = { module = "org.duckdb:duckdb_jdbc", version.ref = "duckdb" }
clikt = { module = "com.github.ajalt.clikt:clikt", version.ref = "clikt" }
junit-bom = { module = "org.junit:junit-bom", version.ref = "junit" }

[plugins]
kotlin-jvm = { id = "org.jetbrains.kotlin.jvm", version.ref = "kotlin" }
kotlin-serialization = { id = "org.jetbrains.kotlin.plugin.serialization", version.ref = "kotlin" }
''')
    (root / "settings.gradle.kts").write_text('rootProject.name = "cdcbridge"\n' +
                                             'pluginManagement { repositories { gradlePluginPortal(); mavenCentral() } }\n' +
                                             'dependencyResolutionManagement { repositories { mavenCentral() } }\n' +
                                             "".join(f'include(":{m}")\nproject(":{m}").projectDir = file("modules/{m}")\n' for m in MODULES))
    (root / "gradle.properties").write_text("""org.gradle.caching=true
org.gradle.configuration-cache=true
org.gradle.parallel=true
org.gradle.jvmargs=-Xmx1g -XX:+UseSerialGC
kotlin.compiler.execution.strategy=in-process
kotlin.incremental=true
org.gradle.java.installations.auto-download=false
org.gradle.java.installations.auto-detect=false
""")
    (root / "build.gradle.kts").write_text('''plugins {
    alias(libs.plugins.kotlin.jvm) apply false
    alias(libs.plugins.kotlin.serialization) apply false
}
subprojects {
    apply(plugin = "org.jetbrains.kotlin.jvm")
    dependencyLocking { lockAllConfigurations(); lockMode.set(LockMode.STRICT) }
    extensions.configure<org.jetbrains.kotlin.gradle.dsl.KotlinJvmProjectExtension> { jvmToolchain(21) }
    tasks.withType<Test>().configureEach { useJUnitPlatform(); maxHeapSize = "512m" }
}
''')
    total = 0
    for m, (deps, chars) in MODULES.items():
        d = root / "modules" / m
        src = d / "src/main/kotlin/com/fernbrook/cdc" / m
        src.mkdir(parents=True, exist_ok=True)
        lib = {"core": ["libs.serialization.json"], "source": ["libs.postgresql"], "warehouse": ["libs.duckdb"],
               "cli": ["libs.clikt"]}.get(m, [])
        plugins = ['    id("org.jetbrains.kotlin.jvm")'] + (['    alias(libs.plugins.kotlin.serialization)'] if m == "core" else []) + \
                  (["    application"] if m in ("app", "cli") else [])
        app = f'\napplication {{ mainClass.set("com.fernbrook.cdc.{m}.MainKt") }}\n' if m in ("app", "cli") else ""
        deplines = "\n".join([f'    implementation(project(":{x}"))' for x in deps] + [f"    implementation({x})" for x in lib] +
                             ['    testImplementation(platform(libs.junit.bom))', '    testImplementation(kotlin("test"))',
                              '    testRuntimeOnly("org.junit.platform:junit-platform-launcher")'])
        (d / "build.gradle.kts").write_text("plugins {\n" + "\n".join(plugins) + "\n}\n" + app + "dependencies {\n" + deplines + "\n}\n")
        (src / "Api.kt").write_text(f'''package com.fernbrook.cdc.{m}

data class Row(val name: String, val amount: Long)

/** The module's surface for its consumers. */
object Api {{
    fun weigh(rows: List<Any>): Long = rows.size.toLong()
    const val NAME = "{m}"
}}
''')
        if m in ("app", "cli"):
            (src / "Main.kt").write_text(f'''package com.fernbrook.cdc.{m}

fun main(args: Array<String>) {{
    val rows = listOf(Row("a", 1), Row("b", 2))
    println("{m} ok " + rows.size + " " + com.fernbrook.cdc.core.Api.NAME + " " + Probe.VALUE)
}}
''')
            (src / "Probe.kt").write_text(f'package com.fernbrook.cdc.{m}\n\nobject Probe {{ const val VALUE = "AAAA" }}\n')
        budget, idx = int(chars * scale), 0
        while budget > 0:
            text = kfile(m, deps, idx, min(6000, budget))
            (src / f"Part{idx}.kt").write_text(text)
            budget -= len(text)
            total += len(text)
            idx += 1
    tests = 0
    mods = list(MODULES)
    i = 0
    while tests < TEST_CHARS * scale:
        m = mods[i % len(mods)]
        t = root / "modules" / m / "src/test/kotlin/com/fernbrook/cdc" / m
        t.mkdir(parents=True, exist_ok=True)
        cases = "\n".join(f'        assertEquals({k}L, Api.weigh(List({k}) {{ Row("r$it", it.toLong()) }}))' for k in range(60))
        text = f'''package com.fernbrook.cdc.{m}

import kotlin.test.Test
import kotlin.test.assertEquals

class Weigh{i}Test {{
    @Test
    fun weighsEveryRow() {{
{cases}
    }}
}}
'''
        (t / f"Weigh{i}Test.kt").write_text(text)
        tests += len(text)
        i += 1
    files = len(list(root.rglob("*.kt")))
    print(f"kt: {files} Kotlin files, {total} chars of code, {tests} chars of tests")


if __name__ == "__main__":
    scale = float(sys.argv[3]) if len(sys.argv) > 3 and sys.argv[2] == "--scale" else 1.0
    gen(Path(sys.argv[1]), scale)
