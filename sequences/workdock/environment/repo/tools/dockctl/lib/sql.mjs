// A small SQL reader for the ownership rule: which tables and views a statement names. It knows
// FROM, JOIN, INTO, UPDATE, TABLE and comma-separated FROM lists; names inside function calls
// (`extract(epoch FROM x)`) and CTE names are not relations.
const KEYWORDS = new Set([
  "select", "from", "where", "join", "inner", "left", "right", "full", "outer", "cross", "lateral", "on", "using",
  "group", "order", "by", "having", "limit", "offset", "union", "intersect", "except", "returning", "into", "values",
  "insert", "update", "delete", "set", "as", "with", "and", "or", "not", "in", "exists", "is", "null", "case", "when",
  "then", "else", "end", "distinct", "all", "any", "only", "table", "truncate", "conflict", "do", "nothing", "for",
  "filter", "window", "over", "partition", "recursive", "default", "between", "like", "ilike", "asc", "desc",
]);

export function looksLikeSql(text) {
  return /^\s*(select|insert|update|delete|with|truncate)\b/i.test(text);
}

function tokenize(text) {
  const tokens = [];
  const re = /\s+|--[^\n]*|\/\*[\s\S]*?\*\/|'(?:[^']|'')*'|"(?:[^"]|"")*"|\$\{[^}]*\}|\$\d+|[A-Za-z_][\w$]*(?:\.[A-Za-z_][\w$]*)*|\d+(?:\.\d+)?|::|[(),;.*=<>!+\-/|%]+|./gy;
  let match;
  while ((match = re.exec(text))) {
    const token = match[0];
    if (/^\s|^--|^\/\*/.test(token)) continue;
    tokens.push(token);
  }
  return tokens;
}

function identifier(token) {
  if (!token) return null;
  if (/^"(?:[^"]|"")*"$/.test(token)) return token.slice(1, -1);
  if (/^[A-Za-z_][\w$]*(\.[A-Za-z_][\w$]*)*$/.test(token) && !KEYWORDS.has(token.toLowerCase())) return token;
  return null;
}

/** The relations a statement reads or writes, lower case, without a `public.` prefix. */
export function relationsOf(text) {
  const tokens = tokenize(text);
  const lower = tokens.map((t) => t.toLowerCase());
  const ctes = new Set();
  const found = [];
  const parens = [];
  let fromList = false;

  for (let i = 0; i < tokens.length; i++) {
    const t = lower[i];
    if (t === "(") {
      const before = lower[i - 1];
      const isCall = before !== undefined && identifier(tokens[i - 1]) !== null;
      parens.push(isCall ? "call" : "group");
      fromList = false;
      continue;
    }
    if (t === ")") {
      parens.pop();
      continue;
    }
    if (parens.includes("call")) continue;
    if ((t === "with" || t === ",") && identifier(tokens[i + 1]) && lower[i + 2] === "as") {
      ctes.add(lower[i + 1]);
    }
    let take = null;
    if (t === "from" || t === "join" || t === "into") take = i + 1;
    else if (t === "update" && lower[i + 1] !== "set") take = i + 1;
    else if (t === "table" && (lower[i - 1] === "truncate" || lower[i - 1] === "lock")) take = i + 1;
    else if (t === "," && fromList) take = i + 1;
    if (t === "from") fromList = true;
    else if (["where", "join", "group", "order", "limit", "returning", "on", "set", "values", "union", "having", ";"].includes(t)) {
      fromList = false;
    }
    if (take === null) continue;
    while (["only", "lateral"].includes(lower[take])) take++;
    const name = identifier(tokens[take]);
    if (!name) continue;
    const isFunction = lower[take + 1] === "(" && t !== "into";
    if (isFunction) continue;
    const relation = name.toLowerCase().replace(/^public\./, "");
    if (!ctes.has(relation)) found.push(relation);
  }
  return [...new Set(found)];
}
