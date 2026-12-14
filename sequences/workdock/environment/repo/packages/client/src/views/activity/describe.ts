// How an activity event reads (docs/adr/0007-activity-log.md): who did it, a sentence for what they
// did in the catalog's words, and the fields that changed. Events carry the entity as it was before
// and after the change; anything the catalog has no words for reads by its recorded action name.
import type { ActivityEvent } from "@workdock/shared";
import { has, t, tOr } from "../../i18n";

type Values = Record<string, unknown>;

function isRecord(value: unknown): value is Values {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/** The name an entity goes by: its name, title or key, if it has one. */
export function nameIn(value: unknown): string | null {
  if (!isRecord(value)) return null;
  for (const field of ["name", "title", "displayName", "key"]) {
    const found = value[field];
    if (typeof found === "string" && found.trim()) return found;
  }
  return null;
}

/** The kind of an entity in words ("task", "API token"), or its recorded name. */
export function kindWord(entity: string): string {
  return tOr(`activity.kind.${entity}`, entity);
}

/** The plural, title-case word for a kind ("Tasks"), for the Kind filter. */
export function kindsWord(entity: string): string {
  return tOr(`activity.kinds.${entity}`, entity);
}

function quoted(text: string): string {
  return `“${text}”`;
}

/** The sentence for an event, without who did it: "changed the task “Ship it”". */
export function sentence(event: ActivityEvent): string {
  const name = nameIn(event.after) ?? nameIn(event.before);
  const what = name ? quoted(name) : kindWord(event.entity);
  const params = {
    what,
    kind: kindWord(event.entity),
    action: event.action,
    key: event.key ? quoted(event.key) : "",
    before: quoted(nameIn(event.before) ?? "?"),
    after: quoted(nameIn(event.after) ?? "?"),
  };
  return tOr(`activity.action.${event.action}`, t("activity.action.other", params), params);
}

/** Who made the change: the person's name, or "System" for changes no person made. */
export function actorOf(event: ActivityEvent): string {
  if (event.actorName) return event.actorName;
  return event.actorId ? t("common.someone") : t("common.system");
}

export interface FieldChange {
  field: string;
  label: string;
  before: string;
  after: string;
}

/** Fields that only identify an entity; a change never shows them. */
const IDENTITY = new Set(["type", "entityType", "id", "workspaceId", "projectId", "createdAt", "updatedAt"]);

/** A value as it shows in the details table. */
export function show(value: unknown, people?: (userId: string) => string | null): string {
  if (value === null || value === undefined) return "—";
  if (typeof value === "string") return value;
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  if (Array.isArray(value)) {
    if (value.length === 0) return "—";
    return value.map((item) => nameIn(item) ?? show(item, people)).join(", ");
  }
  return nameIn(value) ?? JSON.stringify(value);
}

function fieldLabel(field: string): string {
  return has(`field.${field}`) ? t(`field.${field}` as Parameters<typeof t>[0]) : field;
}

function same(a: unknown, b: unknown): boolean {
  return JSON.stringify(a ?? null) === JSON.stringify(b ?? null);
}

/**
 * The fields an event changed, in the entity's field order. A created entity lists the fields it
 * was made with (before "—"); a deleted one, what it had. Values that are not objects (a legacy
 * setting's stored text) show as one row "Value". `people` turns user ids into names.
 */
export function changes(event: ActivityEvent, people?: (userId: string) => string | null): FieldChange[] {
  const { before, after } = event;
  if (!isRecord(before) && !isRecord(after)) {
    if (same(before, after) || (before == null && after == null)) return [];
    return [{ field: "value", label: fieldLabel("value"), before: show(before), after: show(after) }];
  }
  const b = isRecord(before) ? before : {};
  const a = isRecord(after) ? after : {};
  const fields = [...new Set([...Object.keys(b), ...Object.keys(a)])].filter((field) => !IDENTITY.has(field));
  const out: FieldChange[] = [];
  for (const field of fields) {
    if (same(b[field], a[field])) continue;
    const render = (value: unknown) => {
      if (field.endsWith("Id") && typeof value === "string" && people) return people(value) ?? value;
      return show(value, people);
    };
    out.push({ field, label: fieldLabel(field), before: render(b[field]), after: render(a[field]) });
  }
  return out;
}

/** A one-line summary of a single field change ("State: open → done"), for compact lists. */
export function oneChange(event: ActivityEvent, people?: (userId: string) => string | null): string | null {
  const list = changes(event, people);
  if (list.length !== 1 || !isRecord(event.before) || !isRecord(event.after)) return null;
  const [change] = list;
  return t("activity.change.state", { what: change.label, before: change.before, after: change.after });
}
