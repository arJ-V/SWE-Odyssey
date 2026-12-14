// Reading the activity log into the house cache.
//
// An event's `before` and `after` are copies of the entity as it was then, and they carry its
// `type` and `id`. The cache keeps every object with a `type` and an `id` once, under `type:id`
// (ADR 0004), and a newer copy replaces the cached one: taken in as they are, the copies in a page
// of history would replace the live task, project or label every other view shows with an old
// version of it, and an event's before and after would both read as whatever copy came last. So
// the copies are taken in as plain values: their `type` is kept as `entityType`, which the cache
// does not look at.
import type { ActivityEvent } from "@workdock/shared";
import { http } from "../../api/http";

function snapshot(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(snapshot);
  if (typeof value !== "object" || value === null) return value;
  const out: Record<string, unknown> = {};
  for (const [field, inner] of Object.entries(value)) {
    if (field === "type") out.entityType = inner;
    else out[field] = snapshot(inner);
  }
  return out;
}

/** An event with its before and after values as plain copies (see above). */
export function asHistory(event: ActivityEvent): ActivityEvent {
  return { ...event, before: snapshot(event.before), after: snapshot(event.after) };
}

/** A page of events from the API, ready for the cache. */
export async function fetchEvents(path: string): Promise<ActivityEvent[]> {
  const events = await http.get<ActivityEvent[]>(path);
  return events.map(asHistory);
}
