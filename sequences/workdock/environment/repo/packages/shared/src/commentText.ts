// Comment text (the comments extension): how a comment's body is cleaned when it is saved, which
// people it mentions, and how it is shown. The server and the client read a body with the same
// functions, so a mention the server stored is the mention the reader sees highlighted.
//
// A body is plain text. Blank lines separate paragraphs; single line breaks are kept. Inside a
// paragraph:
//   `code`                 a code span: shown as written, nothing in it is a mention or a link
//   @handle                a mention: the local part of a member's email (`@dev.ana`), any case
//   http(s)://...          a link; trailing punctuation is not part of it
// Anything else is text. Nothing is HTML: the client renders tokens, never markup from a body.
import type { CommentReaction } from "./schemas/comment.js";

export type CommentToken =
  | { kind: "text"; text: string }
  | { kind: "mention"; handle: string; text: string }
  | { kind: "code"; text: string }
  | { kind: "link"; href: string; text: string }
  | { kind: "break" };

export interface CommentParagraph {
  tokens: CommentToken[];
}

/** The most mentions one comment may make; more is refused, so a comment cannot page a crowd. */
export const MAX_MENTIONS = 20;

// A handle starts and ends with a letter or digit; dots, dashes and underscores may join parts.
const HANDLE_BODY = "[a-z0-9](?:[a-z0-9._-]{0,62}[a-z0-9])?";
// A mention is an @ that does not follow a word character (so `ana@example.com` is not one).
const MENTION = new RegExp(`(^|[^A-Za-z0-9_.@])@(${HANDLE_BODY})(?![A-Za-z0-9_@-])`, "gi");
const LINK = /\bhttps?:\/\/[^\s<>"'`]+/gi;
const TRAILING = ".,;:!?'\")]";

/** A person's handle: the local part of their email, lower case (`Dev.Ana@workdock.test` -> `dev.ana`). */
export function handleOf(email: string): string {
  const at = email.lastIndexOf("@");
  return (at < 0 ? email : email.slice(0, at)).toLowerCase();
}

/** Whether `value` could be a handle (what may follow an @ in a mention). */
export function isHandle(value: string): boolean {
  return new RegExp(`^${HANDLE_BODY}$`, "i").test(value);
}

/**
 * The body as it is stored: line endings as \n, no trailing spaces on a line, at most one blank
 * line in a row, and no blank lines at either end.
 */
export function normalizeCommentBody(body: string): string {
  return body
    .replace(/\r\n?/g, "\n")
    .split("\n")
    .map((line) => line.replace(/[ \t]+$/, ""))
    .join("\n")
    .replace(/\n{3,}/g, "\n\n")
    .replace(/^\n+|\n+$/g, "")
    .trim();
}

/** A link without the punctuation that ends the sentence around it: "https://a.b/c)." is
 * "https://a.b/c", but a closing parenthesis opened inside the link is kept (wiki links). */
function trimLink(match: string): string {
  let href = match;
  while (href.length > 0) {
    const last = href[href.length - 1];
    if (!TRAILING.includes(last)) break;
    if (last === ")" && (href.match(/\)/g)?.length ?? 0) <= (href.match(/\(/g)?.length ?? 0)) break;
    href = href.slice(0, -1);
  }
  return href;
}

/** The mentions and links in a stretch of text that holds no code span. */
function inlineTokens(text: string): CommentToken[] {
  const found: { start: number; end: number; token: CommentToken }[] = [];
  for (const match of text.matchAll(LINK)) {
    const href = trimLink(match[0]);
    const start = match.index ?? 0;
    found.push({ start, end: start + href.length, token: { kind: "link", href, text: href } });
  }
  for (const match of text.matchAll(MENTION)) {
    const start = (match.index ?? 0) + match[1].length;
    const end = start + 1 + match[2].length;
    if (found.some((other) => start < other.end && end > other.start)) continue;
    found.push({ start, end, token: { kind: "mention", handle: match[2].toLowerCase(), text: `@${match[2]}` } });
  }
  found.sort((a, b) => a.start - b.start);

  const tokens: CommentToken[] = [];
  let at = 0;
  for (const { start, end, token } of found) {
    if (start < at) continue;
    if (start > at) tokens.push({ kind: "text", text: text.slice(at, start) });
    tokens.push(token);
    at = end;
  }
  if (at < text.length) tokens.push({ kind: "text", text: text.slice(at) });
  return tokens;
}

/** One paragraph's tokens: code spans first (nothing inside them is read), then the rest. */
function paragraphTokens(paragraph: string): CommentToken[] {
  const tokens: CommentToken[] = [];
  const lines = paragraph.split("\n");
  lines.forEach((line, index) => {
    if (index > 0) tokens.push({ kind: "break" });
    let rest = line;
    for (;;) {
      const open = rest.indexOf("`");
      const close = open < 0 ? -1 : rest.indexOf("`", open + 1);
      if (open < 0 || close < 0) {
        tokens.push(...inlineTokens(rest));
        break;
      }
      if (open > 0) tokens.push(...inlineTokens(rest.slice(0, open)));
      const code = rest.slice(open + 1, close);
      if (code) tokens.push({ kind: "code", text: code });
      else tokens.push({ kind: "text", text: "``" });
      rest = rest.slice(close + 1);
    }
  });
  // Neighbouring text tokens are joined, so a renderer gets the fewest pieces.
  const joined: CommentToken[] = [];
  for (const token of tokens) {
    const last = joined[joined.length - 1];
    if (token.kind === "text" && last?.kind === "text") last.text += token.text;
    else if (token.kind !== "text" || token.text) joined.push(token);
  }
  return joined;
}

/** A body read into paragraphs of tokens, for showing it. */
export function commentParagraphs(body: string): CommentParagraph[] {
  const normalized = normalizeCommentBody(body);
  if (!normalized) return [];
  return normalized.split(/\n{2,}/).map((paragraph) => ({ tokens: paragraphTokens(paragraph) }));
}

/** The handles a body mentions, lower case, each once, in the order they first appear. */
export function mentionHandles(body: string): string[] {
  const seen = new Set<string>();
  for (const paragraph of commentParagraphs(body)) {
    for (const token of paragraph.tokens) {
      if (token.kind === "mention") seen.add(token.handle);
    }
  }
  return [...seen];
}

/** The body as one line of plain text, cut to `max` characters with an ellipsis (toasts, lists). */
export function commentExcerpt(body: string, max = 140): string {
  const flat = commentParagraphs(body)
    .map((paragraph) =>
      paragraph.tokens
        .map((token) => (token.kind === "break" ? " " : token.kind === "code" ? `\`${token.text}\`` : token.text))
        .join(""),
    )
    .join(" ")
    .replace(/\s+/g, " ")
    .trim();
  return flat.length <= max ? flat : `${flat.slice(0, Math.max(0, max - 1)).trimEnd()}…`;
}

/**
 * The handle being typed at `caret`, for suggestions: the text after the last @ before the caret,
 * when that @ starts a mention and nothing but handle characters follow it. Null otherwise.
 */
export function handleAt(body: string, caret: number): { start: number; prefix: string } | null {
  const before = body.slice(0, caret);
  const at = before.lastIndexOf("@");
  if (at < 0) return null;
  if (at > 0 && /[A-Za-z0-9_.@]/.test(before[at - 1])) return null;
  const prefix = before.slice(at + 1);
  if (!/^[A-Za-z0-9._-]*$/.test(prefix) || prefix.length > 64) return null;
  // Inside a code span (an odd number of backticks on the line before the @) nothing is a mention.
  const line = before.slice(before.lastIndexOf("\n") + 1, at);
  if ((line.match(/`/g)?.length ?? 0) % 2 === 1) return null;
  return { start: at, prefix: prefix.toLowerCase() };
}

/** How each reaction is shown: its symbol, and its name for screen readers and menus. */
export const REACTION_LABELS: Record<CommentReaction, { symbol: string; name: string }> = {
  thumbsup: { symbol: "👍", name: "thumbs up" },
  thumbsdown: { symbol: "👎", name: "thumbs down" },
  eyes: { symbol: "👀", name: "looking" },
  check: { symbol: "✅", name: "done" },
  heart: { symbol: "❤️", name: "heart" },
  question: { symbol: "❓", name: "question" },
};
