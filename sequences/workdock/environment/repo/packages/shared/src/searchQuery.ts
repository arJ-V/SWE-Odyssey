// Reading a search query (docs/adr/0013-search.md). The API and the app read a query the same way:
// the API to build the full-text query, the app to show what a query will look for (its filters as
// chips) and to mark the matches in a hit. Words are what the database's `simple` text search
// configuration makes of them; nothing here decides what matches, only what was asked.
//
//   release notes          both words, the last one as the start of a word ("notes", "notebook")
//   "release notes"        the two words next to each other, in that order
//   -draft                 nothing with "draft"
//   in:WEB                 only in project WEB (by key)
//   is:archived            archived projects (and what is in them) too
//   kind:task              only tasks (project, task, comment, template)
import { SEARCH_KINDS, SNIPPET_CLOSE, SNIPPET_OPEN, type SearchKind } from "./schemas/search.js";

export interface ParsedSearch {
  /** Words every hit must contain. */
  words: string[];
  /** The word typed last, matched as the start of a word; null when the query ends with a space,
   * a phrase or a filter. */
  prefix: string | null;
  /** Quoted phrases, each a list of words. */
  phrases: string[][];
  /** Words no hit may contain. */
  excluded: string[];
  /** A project key (`in:KEY`), upper case; null for every project. */
  project: string | null;
  /** `is:archived`. */
  archived: boolean;
  /** `kind:` filters; empty for every kind. */
  kinds: SearchKind[];
  /** Filters the query named that mean nothing here (`is:pinned`, `kind:label`), to tell the person. */
  unknown: string[];
}

/** What `kind:` accepts, beside the kinds' own names. */
const KIND_ALIASES: Record<string, SearchKind> = {
  project: "project",
  projects: "project",
  task: "task",
  tasks: "task",
  comment: "comment",
  comments: "comment",
  template: "project_template",
  templates: "project_template",
  project_template: "project_template",
};

const WORD = /[\p{L}\p{N}]+(?:[._'-][\p{L}\p{N}]+)*/gu;
const KEY = /^[A-Za-z][A-Za-z0-9]{1,9}$/;

/** The words of a piece of text, lower case, as a search reads them. */
export function searchWords(text: string): string[] {
  return (text.normalize("NFKC").toLowerCase().match(WORD) ?? []).filter((word) => word.length <= 64);
}

/** Splits a query into its parts: quoted phrases, -exclusions, filters and words. */
function tokens(input: string): { text: string; quoted: boolean; negated: boolean }[] {
  const out: { text: string; quoted: boolean; negated: boolean }[] = [];
  const re = /(-?)"([^"]*)"?|(\S+)/g;
  let match: RegExpExecArray | null;
  while ((match = re.exec(input))) {
    if (match[2] !== undefined) out.push({ text: match[2], quoted: true, negated: match[1] === "-" });
    else out.push({ text: match[3], quoted: false, negated: false });
  }
  return out;
}

export function parseSearch(input: string): ParsedSearch {
  const parsed: ParsedSearch = { words: [], prefix: null, phrases: [], excluded: [], project: null, archived: false, kinds: [], unknown: [] };
  const list = tokens(input);
  const endsOpen = /\S$/.test(input) && !/"$/.test(input.trimEnd());
  list.forEach((token, index) => {
    const last = index === list.length - 1;
    if (token.quoted) {
      const words = searchWords(token.text);
      if (token.negated) parsed.excluded.push(...words);
      else if (words.length === 1) parsed.words.push(words[0]);
      else if (words.length > 1) parsed.phrases.push(words);
      return;
    }
    const filter = /^(in|is|kind):(.*)$/i.exec(token.text);
    if (filter) {
      const [, name, value] = filter;
      const lower = name.toLowerCase();
      if (lower === "in" && KEY.test(value)) parsed.project = value.toUpperCase();
      else if (lower === "is" && value.toLowerCase() === "archived") parsed.archived = true;
      else if (lower === "kind" && KIND_ALIASES[value.toLowerCase()]) {
        const kind = KIND_ALIASES[value.toLowerCase()];
        if (!parsed.kinds.includes(kind)) parsed.kinds.push(kind);
      } else parsed.unknown.push(token.text);
      return;
    }
    if (token.text.startsWith("-") && token.text.length > 1) {
      parsed.excluded.push(...searchWords(token.text.slice(1)));
      return;
    }
    const words = searchWords(token.text);
    if (words.length === 0) return;
    // Only a plain word is matched as a start: "v2.1" or "o'brien" are matched whole.
    if (last && endsOpen && words.length === 1 && /^[\p{L}\p{N}]+$/u.test(words[0])) parsed.prefix = words[0];
    else parsed.words.push(...words);
  });
  parsed.words = [...new Set(parsed.words)];
  parsed.excluded = [...new Set(parsed.excluded)].filter((word) => !parsed.words.includes(word));
  parsed.kinds = SEARCH_KINDS.filter((kind) => parsed.kinds.includes(kind));
  return parsed;
}

/** Whether the query asks for something: a word, a phrase or a prefix (filters alone find nothing). */
export function hasSearchWords(parsed: ParsedSearch): boolean {
  return parsed.words.length > 0 || parsed.phrases.length > 0 || parsed.prefix !== null;
}

/** The query's words as one line, without its filters: what the results page says it looked for. */
export function searchText(parsed: ParsedSearch): string {
  return [
    ...parsed.words,
    ...parsed.phrases.map((phrase) => `"${phrase.join(" ")}"`),
    ...(parsed.prefix ? [parsed.prefix] : []),
    ...parsed.excluded.map((word) => `-${word}`),
  ].join(" ");
}

/** The query again from its parts, filters included (the search page's address). */
export function formatSearch(parsed: ParsedSearch): string {
  return [
    searchText(parsed),
    parsed.project ? `in:${parsed.project}` : "",
    parsed.archived ? "is:archived" : "",
    ...parsed.kinds.map((kind) => `kind:${kind === "project_template" ? "template" : kind}`),
  ]
    .filter(Boolean)
    .join(" ");
}

/** A hit's snippet as pieces of text, each a match or not, for showing the matches marked. */
export function snippetParts(snippet: string): { text: string; match: boolean }[] {
  const parts: { text: string; match: boolean }[] = [];
  let match = false;
  let text = "";
  for (const char of snippet) {
    if (char === SNIPPET_OPEN || char === SNIPPET_CLOSE) {
      if (text) parts.push({ text, match });
      text = "";
      match = char === SNIPPET_OPEN;
    } else {
      text += char;
    }
  }
  if (text) parts.push({ text, match });
  return parts;
}

/** The label of a kind, for filters and hit lists. */
export function searchKindLabel(kind: SearchKind, plural = false): string {
  switch (kind) {
    case "project":
      return plural ? "Projects" : "Project";
    case "task":
      return plural ? "Tasks" : "Task";
    case "comment":
      return plural ? "Comments" : "Comment";
    default:
      return plural ? "Templates" : "Template";
  }
}
