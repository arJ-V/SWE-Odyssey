// `when` expressions: context keys, string and number literals, ! && || == != < <= > >= and
// parentheses. An unknown key is undefined.
type Values = Record<string, string | number | boolean | undefined>;

const TOKEN = /\s*(\d+(?:\.\d+)?|"[^"]*"|'[^']*'|[A-Za-z_][\w.]*|&&|\|\||==|!=|<=|>=|[!<>()])/y;

function tokenize(source: string): string[] {
  const tokens: string[] = [];
  TOKEN.lastIndex = 0;
  while (TOKEN.lastIndex < source.length) {
    const start = TOKEN.lastIndex;
    const match = TOKEN.exec(source);
    if (!match) {
      if (source.slice(start).trim() === "") break;
      throw new Error(`when: cannot read "${source.slice(start)}"`);
    }
    tokens.push(match[1]);
  }
  return tokens;
}

export function evaluate(source: string | undefined, values: Values): boolean {
  if (!source) return true;
  const tokens = tokenize(source);
  let i = 0;
  const peek = () => tokens[i];
  const next = () => tokens[i++];

  function primary(): unknown {
    const token = next();
    if (token === "(") {
      const value = or();
      next();
      return value;
    }
    if (token === "!") return !primary();
    if (/^\d/.test(token)) return Number(token);
    if (/^["']/.test(token)) return token.slice(1, -1);
    if (token === "true" || token === "false") return token === "true";
    return values[token];
  }
  function compare(): unknown {
    const left = primary();
    const op = peek();
    if (op && ["==", "!=", "<", "<=", ">", ">="].includes(op)) {
      next();
      const right = primary() as never;
      const l = left as never;
      switch (op) {
        case "==": return l === right;
        case "!=": return l !== right;
        case "<": return l < right;
        case "<=": return l <= right;
        case ">": return l > right;
        default: return l >= right;
      }
    }
    return left;
  }
  function and(): unknown {
    let value = compare();
    while (peek() === "&&") {
      next();
      const right = compare();
      value = Boolean(value) && Boolean(right);
    }
    return value;
  }
  function or(): unknown {
    let value = and();
    while (peek() === "||") {
      next();
      const right = and();
      value = Boolean(value) || Boolean(right);
    }
    return value;
  }
  return Boolean(or());
}
