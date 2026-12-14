// Reading the catalog (./messages): `t(id, params)` fills `{name}` placeholders and picks plural
// forms by `count`; the formatters below put numbers, dates, times and lists in the locale's words.
// Everything here is pure and synchronous; the locale is fixed for the life of the page.
import { catalogs, type Locale, type Message, type MessageId, type PluralForms } from "./messages";

export type Params = Record<string, string | number | null | undefined>;

const LOCALE: Locale = "en";
const catalog: Record<string, Message> = catalogs[LOCALE];

const plurals = new Intl.PluralRules(LOCALE);
const numbers = new Intl.NumberFormat(LOCALE);
const lists = new Intl.ListFormat(LOCALE, { style: "long", type: "conjunction" });
const relative = new Intl.RelativeTimeFormat(LOCALE, { numeric: "auto" });
const dates = new Intl.DateTimeFormat(LOCALE, { dateStyle: "medium" });
const dateTimes = new Intl.DateTimeFormat(LOCALE, { dateStyle: "medium", timeStyle: "short" });
const times = new Intl.DateTimeFormat(LOCALE, { timeStyle: "short" });
const weekdays = new Intl.DateTimeFormat(LOCALE, { weekday: "long" });

/** The locale the client speaks (the `lang` of what it renders). */
export function locale(): Locale {
  return LOCALE;
}

function isPlural(message: Message): message is PluralForms {
  return typeof message === "object" && message !== null && "other" in message;
}

function pick(message: Message, params: Params): string {
  if (!isPlural(message)) return message;
  const count = Number(params.count ?? 0);
  if (count === 0 && message.zero !== undefined) return message.zero;
  const category = plurals.select(count) as keyof PluralForms;
  return message[category] ?? message.other;
}

const PLACEHOLDER = /\{([A-Za-z][\w.]*)\}/g;

/** Fills `{name}` placeholders. Numbers are formatted for the locale; a missing value stays as
 * `{name}`, so a wrong call is visible on the page instead of reading "undefined". */
export function fill(template: string, params: Params = {}): string {
  return template.replace(PLACEHOLDER, (whole, name: string) => {
    const value = params[name];
    if (value === undefined || value === null) return whole;
    return typeof value === "number" ? numbers.format(value) : value;
  });
}

/** The message `id`, with its placeholders filled and its plural form chosen by `params.count`. */
export function t(id: MessageId, params: Params = {}): string {
  const message = catalog[id];
  if (message === undefined) return id;
  return fill(pick(message, params), params);
}

/** A message whose id is computed (an action or a kind read from data): the id when the catalog
 * has it, otherwise `fallback`. */
export function tOr(id: string, fallback: string, params: Params = {}): string {
  const message = catalog[id];
  if (message === undefined) return fill(fallback, params);
  return fill(pick(message, params), params);
}

/** Whether the catalog has a message with this id. */
export function has(id: string): id is MessageId {
  return Object.prototype.hasOwnProperty.call(catalog, id);
}

/** Every message id that starts with `prefix`, in catalog order. */
export function idsWithPrefix(prefix: string): MessageId[] {
  return Object.keys(catalog).filter((id) => id.startsWith(prefix)) as MessageId[];
}

export function formatNumber(value: number): string {
  return numbers.format(value);
}

/** "a, b and c" (and "a" or "a and b" for shorter lists). */
export function formatList(items: readonly string[]): string {
  return lists.format(items);
}

const MINUTE = 60_000;
const HOUR = 60 * MINUTE;
const DAY = 24 * HOUR;

function startOfDay(at: Date): number {
  return new Date(at.getFullYear(), at.getMonth(), at.getDate()).getTime();
}

/** How long ago, in words ("2 minutes ago", "yesterday"), for times within the last week; the date
 * for older ones. `now` is for callers that render many times against one clock. */
export function formatAgo(at: string | Date, now: number = Date.now()): string {
  const then = typeof at === "string" ? new Date(at) : at;
  const elapsed = now - then.getTime();
  if (Number.isNaN(elapsed)) return "";
  if (elapsed < 45_000) return relative.format(0, "second");
  if (elapsed < HOUR) return relative.format(-Math.round(elapsed / MINUTE), "minute");
  if (elapsed < DAY && startOfDay(then) === startOfDay(new Date(now))) {
    return relative.format(-Math.round(elapsed / HOUR), "hour");
  }
  const days = Math.round((startOfDay(new Date(now)) - startOfDay(then)) / DAY);
  if (days < 7) return relative.format(-days, "day");
  return dates.format(then);
}

/** The date and time, for titles and tables ("6 Dec 2026, 14:05" in the locale's form). */
export function formatDateTime(at: string | Date): string {
  const value = typeof at === "string" ? new Date(at) : at;
  return Number.isNaN(value.getTime()) ? "" : dateTimes.format(value);
}

/** The time of day when `at` is today, the weekday within the last week, the date before that. */
export function formatWhen(at: string | Date, now: number = Date.now()): string {
  const value = typeof at === "string" ? new Date(at) : at;
  if (Number.isNaN(value.getTime())) return "";
  const days = Math.round((startOfDay(new Date(now)) - startOfDay(value)) / DAY);
  if (days === 0) return times.format(value);
  if (days > 0 && days < 7) return `${weekdays.format(value)} ${times.format(value)}`;
  return dateTimes.format(value);
}

/** An ISO 8601 time `ms` milliseconds before `now`, for `since` filters. */
export function isoBefore(ms: number, now: number = Date.now()): string {
  return new Date(now - ms).toISOString();
}

export const DURATION = { minute: MINUTE, hour: HOUR, day: DAY } as const;
