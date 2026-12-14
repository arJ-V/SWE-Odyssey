// Template text (the templates extension): the one-task-per-line form the Templates page edits a
// template's tasks in, and the project key offered for a project made from a template.
//
//   Write the launch post #marketing #copy
//   Book the venue @me
//   Check the budget with finance #finance @me
//
// A line is a task's title; `#name` gives it a label (lower case, no spaces) and `@me` assigns it to
// whoever uses the template. Empty lines and lines starting with `//` are skipped.
import type { TemplateTask } from "./schemas/template.js";

export const MAX_TEMPLATE_TASKS = 100;
const MAX_TITLE = 200;
const MAX_LABELS = 10;
const LABEL_TOKEN = /(^|\s)#([^\s#]{1,40})(?=\s|$)/g;
const RUNNER_TOKEN = /(^|\s)@me(?=\s|$)/gi;
const PROJECT_KEY = /^[A-Z][A-Z0-9]{1,9}$/;

export interface TemplateLineProblem {
  /** 1-based line number in the text. */
  line: number;
  message: string;
}

/** Reads the line form into tasks; every line that cannot be a task is a problem. */
export function parseTemplateLines(text: string): { tasks: TemplateTask[]; problems: TemplateLineProblem[] } {
  const tasks: TemplateTask[] = [];
  const problems: TemplateLineProblem[] = [];
  text.replace(/\r\n?/g, "\n").split("\n").forEach((raw, index) => {
    const line = index + 1;
    const source = raw.trim();
    if (!source || source.startsWith("//")) return;
    const labels: string[] = [];
    for (const match of source.matchAll(LABEL_TOKEN)) {
      const name = match[2].toLowerCase();
      if (!labels.includes(name)) labels.push(name);
    }
    const assignToRunner = RUNNER_TOKEN.test(source);
    RUNNER_TOKEN.lastIndex = 0;
    const title = source.replace(LABEL_TOKEN, " ").replace(RUNNER_TOKEN, " ").replace(/\s+/g, " ").trim();
    if (!title) problems.push({ line, message: "has labels but no title" });
    else if (title.length > MAX_TITLE) problems.push({ line, message: `title is longer than ${MAX_TITLE} characters` });
    else if (labels.length > MAX_LABELS) problems.push({ line, message: `has more than ${MAX_LABELS} labels` });
    else tasks.push({ title, labels, assignToRunner });
  });
  if (tasks.length > MAX_TEMPLATE_TASKS) {
    problems.push({ line: 0, message: `a template has at most ${MAX_TEMPLATE_TASKS} tasks` });
  }
  return { tasks, problems };
}

/** The line form of a template's tasks (what `parseTemplateLines` reads back unchanged). */
export function formatTemplateLines(tasks: readonly TemplateTask[]): string {
  return tasks
    .map((task) => [task.title, ...task.labels.map((name) => `#${name}`), ...(task.assignToRunner ? ["@me"] : [])].join(" "))
    .join("\n");
}

export function isProjectKey(value: string): boolean {
  return PROJECT_KEY.test(value);
}

/**
 * A key for a new project: `preferred` when it is a free key; otherwise the initials of the name's
 * words (at least two letters, the name's first letters when it is one word), with 2, 3, ... after
 * it until it is free. `taken` holds the workspace's keys.
 */
export function suggestProjectKey(name: string, taken: Iterable<string>, preferred?: string | null): string {
  const used = new Set([...taken].map((key) => key.toUpperCase()));
  if (preferred && isProjectKey(preferred) && !used.has(preferred)) return preferred;
  const words = name
    .normalize("NFKD")
    .replace(/[^A-Za-z0-9\s]/g, " ")
    .split(/\s+/)
    .filter(Boolean);
  let base = words.map((word) => word[0]).join("").toUpperCase();
  if (base.length < 2) base = (words[0] ?? "").toUpperCase();
  base = base.replace(/^[0-9]+/, "").slice(0, 8);
  if (base.length < 2) base = preferred && isProjectKey(preferred) ? preferred.slice(0, 8) : "PR";
  if (!used.has(base) && isProjectKey(base)) return base;
  for (let n = 2; n < 1000; n++) {
    const candidate = `${base.slice(0, 10 - String(n).length)}${n}`;
    if (!used.has(candidate) && isProjectKey(candidate)) return candidate;
  }
  return base;
}
