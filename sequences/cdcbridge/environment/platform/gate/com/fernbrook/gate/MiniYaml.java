package com.fernbrook.gate;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * The YAML the gate reads (tables.yaml, the catalog, ops steps, the allowlist): block mappings and
 * lists, flow lists and flat flow mappings, plain and quoted scalars, comments, `|` blocks.
 */
final class MiniYaml {
    private final List<String[]> lines = new ArrayList<>();   // {indent, text}
    private int pos;

    private MiniYaml(String text) {
        boolean inBlock = false;
        int blockIndent = -1;
        for (String raw : text.split("\n", -1)) {
            String noTab = raw.replace("\t", "    ");
            int indent = 0;
            while (indent < noTab.length() && noTab.charAt(indent) == ' ') indent++;
            String body = noTab.substring(indent);
            if (inBlock) {
                if (body.isEmpty() || indent > blockIndent) { lines.add(new String[]{String.valueOf(indent), "\u0000" + body}); continue; }
                inBlock = false;
            }
            String t = stripComment(body).stripTrailing();
            if (t.isEmpty()) continue;
            lines.add(new String[]{String.valueOf(indent), t});
            if (t.endsWith("|") || t.endsWith("|-") || t.endsWith(">")) { inBlock = true; blockIndent = indent; }
        }
    }

    static Object parse(String text) {
        MiniYaml y = new MiniYaml(text);
        if (y.lines.isEmpty()) return null;
        return y.block(Integer.parseInt(y.lines.get(0)[0]));
    }

    private static String stripComment(String s) {
        boolean single = false, dbl = false;
        for (int i = 0; i < s.length(); i++) {
            char c = s.charAt(i);
            if (c == '\'' && !dbl) single = !single;
            else if (c == '"' && !single) dbl = !dbl;
            else if (c == '#' && !single && !dbl && (i == 0 || s.charAt(i - 1) == ' ')) return s.substring(0, i);
        }
        return s;
    }

    private Object block(int indent) {
        String first = lines.get(pos)[1];
        if (first.startsWith("- ") || first.equals("-")) return list(indent);
        return map(indent);
    }

    private Map<String, Object> map(int indent) {
        Map<String, Object> out = new LinkedHashMap<>();
        while (pos < lines.size()) {
            int ind = Integer.parseInt(lines.get(pos)[0]);
            String t = lines.get(pos)[1];
            if (ind < indent || t.startsWith("\u0000")) break;
            if (ind > indent) { pos++; continue; }
            int colon = keyColon(t);
            if (colon < 0) { pos++; continue; }
            String key = unquote(t.substring(0, colon).trim());
            String rest = t.substring(colon + 1).trim();
            pos++;
            out.put(key, value(rest, indent));
        }
        return out;
    }

    private List<Object> list(int indent) {
        List<Object> out = new ArrayList<>();
        while (pos < lines.size()) {
            int ind = Integer.parseInt(lines.get(pos)[0]);
            String t = lines.get(pos)[1];
            if (ind < indent || !(t.startsWith("- ") || t.equals("-"))) break;
            String rest = t.length() > 1 ? t.substring(2).trim() : "";
            int colon = keyColon(rest);
            if (colon > 0 && !rest.startsWith("{") && !rest.startsWith("[") && !rest.startsWith("\"")) {
                lines.set(pos, new String[]{String.valueOf(ind + 2), rest});
                out.add(map(ind + 2));
            } else {
                pos++;
                out.add(value(rest, indent));
            }
        }
        return out;
    }

    private Object value(String rest, int indent) {
        if (rest.equals("|") || rest.equals("|-") || rest.equals(">")) {
            StringBuilder sb = new StringBuilder();
            while (pos < lines.size() && lines.get(pos)[1].startsWith("\u0000")) {
                sb.append(lines.get(pos)[1].substring(1)).append('\n');
                pos++;
            }
            return sb.toString();
        }
        if (rest.isEmpty()) {
            if (pos < lines.size() && Integer.parseInt(lines.get(pos)[0]) > indent) {
                return block(Integer.parseInt(lines.get(pos)[0]));
            }
            if (pos < lines.size() && Integer.parseInt(lines.get(pos)[0]) == indent && lines.get(pos)[1].startsWith("- ")) {
                return list(indent);
            }
            return null;
        }
        return scalarOrFlow(rest);
    }

    static Object scalarOrFlow(String s) {
        s = s.trim();
        if (s.startsWith("[") && s.endsWith("]")) {
            List<Object> out = new ArrayList<>();
            for (String part : splitFlow(s.substring(1, s.length() - 1))) if (!part.isBlank()) out.add(scalarOrFlow(part));
            return out;
        }
        if (s.startsWith("{") && s.endsWith("}")) {
            Map<String, Object> out = new LinkedHashMap<>();
            for (String part : splitFlow(s.substring(1, s.length() - 1))) {
                int c = keyColon(part.trim());
                if (c > 0) out.put(unquote(part.trim().substring(0, c).trim()), scalarOrFlow(part.trim().substring(c + 1)));
            }
            return out;
        }
        if (s.equals("~") || s.equals("null")) return null;
        return unquote(s);
    }

    private static List<String> splitFlow(String s) {
        List<String> out = new ArrayList<>();
        int depth = 0;
        boolean q = false;
        StringBuilder cur = new StringBuilder();
        for (char c : s.toCharArray()) {
            if (c == '"' || c == '\'') q = !q;
            if (!q && (c == '[' || c == '{')) depth++;
            if (!q && (c == ']' || c == '}')) depth--;
            if (c == ',' && depth == 0 && !q) { out.add(cur.toString()); cur.setLength(0); } else cur.append(c);
        }
        out.add(cur.toString());
        return out;
    }

    private static int keyColon(String t) {
        boolean q = false;
        for (int i = 0; i < t.length(); i++) {
            char c = t.charAt(i);
            if (c == '"' || c == '\'') q = !q;
            if (c == ':' && !q && (i + 1 == t.length() || t.charAt(i + 1) == ' ')) return i;
        }
        return -1;
    }

    private static String unquote(String s) {
        if (s.length() >= 2 && ((s.startsWith("\"") && s.endsWith("\"")) || (s.startsWith("'") && s.endsWith("'")))) {
            return s.substring(1, s.length() - 1);
        }
        return s;
    }
}
