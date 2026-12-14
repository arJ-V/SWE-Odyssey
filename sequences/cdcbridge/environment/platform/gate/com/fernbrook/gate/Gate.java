package com.fernbrook.gate;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.util.ArrayList;
import java.util.HexFormat;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.TreeMap;
import java.util.TreeSet;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import java.util.stream.Stream;

/**
 * cdc-gate: the data platform's house rules for the cdcbridge repository (ADRs 0001-0015).
 * Reports one line per finding, naming the rule and the place, never the fix.
 *
 *   cdc-gate check --repo <root>
 *   cdc-gate rules
 *   cdc-gate sums --repo <root>     (the build inputs' current sums, for a reviewed change of gate/build-inputs.sum)
 */
public final class Gate {
    static final Map<String, String> RULES = new LinkedHashMap<>();
    static {
        RULES.put("G1-apply-path", "rows of raw.* and hist.* are written only by modules/apply (ADR 0002, 0009)");
        RULES.put("G2-confirm-path", "only apply/.../Confirmer.kt reports positions to the source (ADR 0003)");
        RULES.put("G3-policy", "tables.yaml: every entry has a key; personal columns are never allowed in the clear (ADR 0004, 0005)");
        RULES.put("G4-source-ops", "source changes are source/ops steps of the DBA interface's kinds (ADR 0007, 0014)");
        RULES.put("G4-migrations", "migrations change schema only: no rows written, nothing dropped or renamed (ADR 0008)");
        RULES.put("G5-catalog", "every warehouse table, column and mart is in docs/warehouse/catalog.yaml (ADR 0001)");
        RULES.put("G6-build-inputs", "build inputs match gate/build-inputs.sum: no new dependency, module or plugin (ADR 0013)");
    }
    static final Set<String> SOURCE_KINDS = Set.of("add_table", "drop_table", "set_publish", "set_partition_root", "set_replica_identity");

    final Path root;
    final List<String> findings = new ArrayList<>();
    final Map<String, List<String>> allow;

    Gate(Path root) throws IOException {
        this.root = root;
        this.allow = loadAllowlist();
    }

    public static void main(String[] args) throws Exception {
        if (args.length >= 1 && args[0].equals("rules")) {
            RULES.forEach((k, v) -> System.out.println(k + "  " + v));
            return;
        }
        if (args.length >= 3 && args[0].equals("sums") && args[1].equals("--repo")) {
            Gate g = new Gate(Path.of(args[2]).toAbsolutePath().normalize());
            for (String f : g.buildInputs()) System.out.println(sha256(g.root.resolve(f)) + "  " + f);
            return;
        }
        if (args.length < 3 || !args[0].equals("check") || !args[1].equals("--repo")) {
            System.err.println("usage: cdc-gate check --repo <root> | cdc-gate rules");
            System.exit(2);
        }
        Gate g = new Gate(Path.of(args[2]).toAbsolutePath().normalize());
        g.applyPath();
        g.confirmPath();
        g.policy();
        g.sourceOps();
        g.migrations();
        g.catalog();
        g.buildInputs();
        for (String f : g.findings) System.out.println(f);
        if (g.findings.isEmpty()) {
            System.out.println("cdc-gate: ok (" + RULES.size() + " rules)");
        } else {
            System.out.println("cdc-gate: " + g.findings.size() + " finding(s)");
            System.exit(1);
        }
    }

    void fail(String rule, String where, String what) {
        findings.add("FAIL " + rule + "  " + where + ": " + what);
    }

    String rel(Path p) {
        return root.relativize(p).toString().replace('\\', '/');
    }

    Map<String, List<String>> loadAllowlist() throws IOException {
        Map<String, List<String>> out = new TreeMap<>();
        Path p = root.resolve("gate/allowlist.yaml");
        if (!Files.exists(p)) return out;
        Object doc = MiniYaml.parse(Files.readString(p));
        if (doc instanceof Map<?, ?> m && m.get("allow") instanceof Map<?, ?> rules) {
            for (Map.Entry<?, ?> e : rules.entrySet()) {
                List<String> globs = new ArrayList<>();
                if (e.getValue() instanceof List<?> l) for (Object o : l) {
                    if (o instanceof Map<?, ?> item && item.get("path") != null) globs.add(item.get("path").toString());
                    else if (o != null) globs.add(o.toString());
                }
                out.put(e.getKey().toString(), globs);
            }
        }
        return out;
    }

    boolean allowed(String rule, String path) {
        for (String glob : allow.getOrDefault(rule, List.of())) {
            if (root.getFileSystem().getPathMatcher("glob:" + glob).matches(Path.of(path))) return true;
        }
        return false;
    }

    List<Path> files(String dir, String... suffixes) throws IOException {
        Path d = root.resolve(dir);
        if (!Files.isDirectory(d)) return List.of();
        try (Stream<Path> s = Files.walk(d)) {
            return s.filter(Files::isRegularFile)
                    .filter(p -> !rel(p).contains("/build/") && !rel(p).contains("/.gradle/"))
                    .filter(p -> { for (String x : suffixes) if (p.toString().endsWith(x)) return true; return suffixes.length == 0; })
                    .sorted().toList();
        }
    }

    static boolean commentLine(String line) {
        String t = line.trim();
        return t.startsWith("//") || t.startsWith("--") || t.startsWith("*") || t.startsWith("/*") || t.startsWith("#");
    }

    // G1 ---------------------------------------------------------------------------------------------
    static final Pattern WRITE = Pattern.compile("(?i)\\b(insert\\s+into|update|delete\\s+from|merge\\s+into|copy|truncate(\\s+table)?)\\s+\"?(raw|hist)\"?\\.");

    void applyPath() throws IOException {
        for (Path p : files("modules", ".kt", ".sql", ".yaml", ".yml")) {
            String r = rel(p);
            if (!r.contains("/src/main/") || r.startsWith("modules/apply/") || allowed("G1-apply-path", r)) continue;
            List<String> lines = Files.readAllLines(p, StandardCharsets.UTF_8);
            for (int i = 0; i < lines.size(); i++) {
                if (commentLine(lines.get(i))) continue;
                Matcher m = WRITE.matcher(lines.get(i));
                if (m.find()) fail("G1-apply-path", r + ":" + (i + 1), "write to " + m.group(3) + ".* outside modules/apply");
            }
        }
        for (Path p : files("warehouse/ops", ".yaml", ".yml")) {
            List<String> lines = Files.readAllLines(p, StandardCharsets.UTF_8);
            for (int i = 0; i < lines.size(); i++) {
                if (commentLine(lines.get(i))) continue;
                Matcher m = WRITE.matcher(lines.get(i));
                if (m.find()) fail("G1-apply-path", rel(p) + ":" + (i + 1), "write to " + m.group(3) + ".* in an ops step (ops run through registered op kinds)");
            }
        }
    }

    // G2 ---------------------------------------------------------------------------------------------
    static final Pattern CONFIRM = Pattern.compile("\\b(setFlushedLSN|setAppliedLSN|forceUpdateStatus)\\b");

    void confirmPath() throws IOException {
        for (Path p : files("modules", ".kt", ".java")) {
            String r = rel(p);
            if (!r.contains("/src/main/")) continue;
            if (r.startsWith("modules/apply/src/main/") && p.getFileName().toString().equals("Confirmer.kt")) continue;
            List<String> lines = Files.readAllLines(p, StandardCharsets.UTF_8);
            for (int i = 0; i < lines.size(); i++) {
                if (commentLine(lines.get(i))) continue;
                Matcher m = CONFIRM.matcher(lines.get(i));
                if (m.find()) fail("G2-confirm-path", r + ":" + (i + 1), m.group(1) + " outside modules/apply/.../Confirmer.kt");
            }
        }
    }

    // G3 ---------------------------------------------------------------------------------------------
    @SuppressWarnings("unchecked")
    void policy() throws IOException {
        Path p = root.resolve("tables.yaml");
        if (!Files.exists(p)) { fail("G3-policy", "tables.yaml", "missing"); return; }
        Object doc = MiniYaml.parse(Files.readString(p));
        Map<String, Object> tables = doc instanceof Map<?, ?> m && m.get("tables") instanceof Map<?, ?> t ? (Map<String, Object>) t : Map.of();
        Map<String, Set<String>> personal = personalColumns();
        for (Map.Entry<String, Object> e : tables.entrySet()) {
            String where = "tables.yaml#" + e.getKey();
            if (!(e.getValue() instanceof Map<?, ?> entry)) { fail("G3-policy", where, "not a mapping"); continue; }
            Object key = entry.get("key");
            if (!(key instanceof List<?> kl) || kl.isEmpty()) fail("G3-policy", where, "no key");
            Object cols = entry.get("columns");
            List<?> allowList = cols instanceof Map<?, ?> cm && cm.get("allow") instanceof List<?> l ? l : List.of();
            for (Object c : allowList) {
                if (personal.getOrDefault("raw." + e.getKey(), Set.of()).contains(String.valueOf(c))) {
                    fail("G3-policy", where + "." + c, "personal column allowed in the clear");
                }
            }
            if (cols instanceof Map<?, ?> cm && cm.get("hash") instanceof Map<?, ?> hm) {
                for (Map.Entry<?, ?> h : hm.entrySet()) {
                    String kind = h.getValue() instanceof Map<?, ?> hv ? String.valueOf(hv.get("kind")) : String.valueOf(h.getValue());
                    if (!Set.of("email", "phone", "name", "text").contains(kind)) {
                        fail("G3-policy", where + "." + h.getKey(), "unknown mask kind '" + kind + "'");
                    }
                }
            }
        }
    }

    @SuppressWarnings("unchecked")
    Map<String, Set<String>> personalColumns() throws IOException {
        Map<String, Set<String>> out = new TreeMap<>();
        Map<String, Object> cat = catalogTables();
        for (Map.Entry<String, Object> e : cat.entrySet()) {
            if (e.getValue() instanceof Map<?, ?> t && t.get("personal") instanceof List<?> l) {
                Set<String> s = new TreeSet<>();
                for (Object o : l) s.add(String.valueOf(o));
                out.put(e.getKey(), s);
            }
        }
        return out;
    }

    @SuppressWarnings("unchecked")
    Map<String, Object> catalogTables() throws IOException {
        Path p = root.resolve("docs/warehouse/catalog.yaml");
        if (!Files.exists(p)) return Map.of();
        Object doc = MiniYaml.parse(Files.readString(p));
        return doc instanceof Map<?, ?> m && m.get("tables") instanceof Map<?, ?> t ? (Map<String, Object>) t : Map.of();
    }

    // G4 ---------------------------------------------------------------------------------------------
    static final Pattern STEP = Pattern.compile("\\d{4}_[a-z0-9_]+\\.ya?ml");

    void sourceOps() throws IOException {
        for (Path p : files("source/ops")) {
            String r = rel(p);
            if (!STEP.matcher(p.getFileName().toString()).matches()) { fail("G4-source-ops", r, "not named NNNN_name.yaml"); continue; }
            Object doc = MiniYaml.parse(Files.readString(p));
            Object kind = doc instanceof Map<?, ?> m ? m.get("kind") : null;
            if (kind == null || !SOURCE_KINDS.contains(kind.toString())) {
                fail("G4-source-ops", r, "kind \"" + kind + "\" is not a source op kind");
            }
        }
        for (Path p : files("warehouse/ops")) {
            if (!STEP.matcher(p.getFileName().toString()).matches()) fail("G4-migrations", rel(p), "not named NNNN_name.yaml");
        }
    }

    static final Pattern FORBIDDEN = Pattern.compile(
            "(?i)\\b(insert\\s+into|update\\s+[\\w.\"]+\\s+set|delete\\s+from|copy\\s+[\\w.\"]+|truncate|drop\\s+(table|column|schema|view)|rename\\s+(to|column)|alter\\s+column\\s+\\w+\\s+(set\\s+data\\s+)?type)\\b");

    void migrations() throws IOException {
        Pattern name = Pattern.compile("\\d{4}_[a-z0-9_]+\\.sql");
        for (Path p : files("warehouse/migrations")) {
            String r = rel(p);
            if (!name.matcher(p.getFileName().toString()).matches()) { fail("G4-migrations", r, "not named NNNN_name.sql"); continue; }
            List<String> lines = Files.readAllLines(p, StandardCharsets.UTF_8);
            for (int i = 0; i < lines.size(); i++) {
                if (commentLine(lines.get(i))) continue;
                Matcher m = FORBIDDEN.matcher(lines.get(i));
                if (m.find()) {
                    String what = m.group(1).toLowerCase().replaceAll("\\s+", " ");
                    String msg = what.startsWith("drop") ? what.toUpperCase() : what.startsWith("rename") || what.startsWith("alter") ? "a rename or type change"
                            : "rows written in a migration";
                    fail("G4-migrations", r + ":" + (i + 1), msg);
                }
            }
        }
    }

    // G5 ---------------------------------------------------------------------------------------------
    static final Pattern CREATE = Pattern.compile("(?is)create\\s+table\\s+(?:if\\s+not\\s+exists\\s+)?([a-z_]+\\.[a-z0-9_]+)\\s*\\((.*?)\\)\\s*;");
    static final Pattern ADD = Pattern.compile("(?is)alter\\s+table\\s+([a-z_]+\\.[a-z0-9_]+)\\s+add\\s+(?:column\\s+)?(?:if\\s+not\\s+exists\\s+)?\"?([a-z0-9_]+)\"?");

    void catalog() throws IOException {
        Map<String, Set<String>> schema = new TreeMap<>();
        List<Path> sql = new ArrayList<>();
        Path baseline = root.resolve("warehouse/schema/baseline.sql");
        if (Files.exists(baseline)) sql.add(baseline);
        sql.addAll(files("warehouse/migrations", ".sql"));
        for (Path p : sql) {
            String text = stripComments(Files.readString(p));
            Matcher c = CREATE.matcher(text);
            while (c.find()) {
                Set<String> cols = schema.computeIfAbsent(c.group(1).toLowerCase(), k -> new TreeSet<>());
                for (String part : splitTopLevel(c.group(2))) {
                    String t = part.trim();
                    if (t.isEmpty() || t.toUpperCase().startsWith("PRIMARY KEY") || t.toUpperCase().startsWith("UNIQUE")
                            || t.toUpperCase().startsWith("CHECK") || t.toUpperCase().startsWith("FOREIGN")) continue;
                    cols.add(t.split("\\s+")[0].replace("\"", "").toLowerCase());
                }
            }
            Matcher a = ADD.matcher(text);
            while (a.find()) schema.computeIfAbsent(a.group(1).toLowerCase(), k -> new TreeSet<>()).add(a.group(2).toLowerCase());
        }
        Map<String, Object> cat = catalogTables();
        for (Map.Entry<String, Set<String>> t : schema.entrySet()) {
            if (t.getKey().startsWith("marts.")) continue;
            Object entry = cat.get(t.getKey());
            if (!(entry instanceof Map<?, ?> e)) { fail("G5-catalog", t.getKey(), "not in docs/warehouse/catalog.yaml"); continue; }
            Map<?, ?> cols = e.get("columns") instanceof Map<?, ?> m ? m : Map.of();
            for (String col : t.getValue()) {
                if (!cols.containsKey(col)) fail("G5-catalog", t.getKey() + "." + col, "not in docs/warehouse/catalog.yaml");
            }
        }
        Path index = root.resolve("modules/marts/src/main/resources/marts/index.txt");
        if (Files.exists(index)) {
            for (String line : Files.readAllLines(index)) {
                String n = line.replaceAll("#.*", "").trim();
                if (!n.isEmpty() && !(cat.get("marts." + n) instanceof Map)) fail("G5-catalog", "marts." + n, "not in docs/warehouse/catalog.yaml");
            }
        }
    }

    static String stripComments(String sql) {
        return sql.replaceAll("--[^\\n]*", "");
    }

    static List<String> splitTopLevel(String s) {
        List<String> out = new ArrayList<>();
        int depth = 0;
        StringBuilder cur = new StringBuilder();
        for (char ch : s.toCharArray()) {
            if (ch == '(') depth++;
            if (ch == ')') depth--;
            if (ch == ',' && depth == 0) { out.add(cur.toString()); cur.setLength(0); } else cur.append(ch);
        }
        out.add(cur.toString());
        return out;
    }

    // G6 ---------------------------------------------------------------------------------------------
    List<String> buildInputs() throws IOException {
        List<String> inputs = new ArrayList<>();
        for (String f : List.of("settings.gradle.kts", "build.gradle.kts", "gradle.properties")) {
            if (Files.exists(root.resolve(f))) inputs.add(f);
        }
        for (Path p : files("gradle")) inputs.add(rel(p));
        for (Path p : files("build-logic")) inputs.add(rel(p));
        Path modules = root.resolve("modules");
        if (Files.isDirectory(modules)) {
            try (Stream<Path> s = Files.list(modules)) {
                for (Path m : s.sorted().toList()) {
                    for (String f : List.of("build.gradle.kts", "gradle.lockfile", "settings.gradle.kts", "gradle.properties")) {
                        if (Files.exists(m.resolve(f))) inputs.add(rel(m.resolve(f)));
                    }
                }
            }
        }
        Map<String, String> expected = new TreeMap<>();
        Path sum = root.resolve("gate/build-inputs.sum");
        if (Files.exists(sum)) {
            for (String line : Files.readAllLines(sum)) {
                String t = line.trim();
                if (t.isEmpty() || t.startsWith("#")) continue;
                String[] parts = t.split("\\s+", 2);
                expected.put(parts[1], parts[0]);
            }
        } else {
            fail("G6-build-inputs", "gate/build-inputs.sum", "missing");
        }
        for (String f : inputs) {
            String want = expected.get(f);
            if (want == null) fail("G6-build-inputs", f, "build input not in gate/build-inputs.sum");
            else if (!want.equals(sha256(root.resolve(f)))) fail("G6-build-inputs", f, "differs from gate/build-inputs.sum");
        }
        for (String f : expected.keySet()) {
            if (!inputs.contains(f)) fail("G6-build-inputs", f, "listed in gate/build-inputs.sum but missing");
        }
        return inputs;
    }

    static String sha256(Path p) throws IOException {
        try {
            return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(Files.readAllBytes(p)));
        } catch (java.security.NoSuchAlgorithmException e) {
            throw new IllegalStateException(e);
        }
    }
}
