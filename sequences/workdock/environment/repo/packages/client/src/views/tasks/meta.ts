// What the board and the drawer show beside a task's own fields: who people are (the workspace's
// members, for assignees), and how many comments each task has while the comments extension is on.
import type { CommentCount, Me, Membership } from "@workdock/shared";
import { http } from "../../api/http";
import { keys } from "../../cache/keys";
import { useQuery } from "../../cache/useQuery";
import { extensionOn } from "../../extensions/enabled";

export interface Person {
  userId: string;
  name: string;
  role: Membership["role"];
}

/** The workspace's members by user id, and in name order (for pickers). */
export function usePeople(ws: string) {
  const members = useQuery(keys.membersList(ws), () => http.get<Membership[]>(`/api/w/${ws}/members`));
  const list: Person[] = (members.data ?? [])
    .filter(Boolean)
    .map((member) => ({ userId: member.userId, name: member.displayName, role: member.role }))
    .sort((a, b) => a.name.localeCompare(b.name));
  const byId = new Map(list.map((person) => [person.userId, person]));
  return { status: members.status, error: members.error, list, byId };
}

/** A person's name, or null when they are not a member (any more). */
export function nameOf(people: { byId: Map<string, Person> }, userId: string | null | undefined): string | null {
  if (!userId) return null;
  return people.byId.get(userId)?.name ?? null;
}

/** Up to two initials of a name, for the card's assignee chip. */
export function initials(name: string): string {
  const words = name.trim().split(/\s+/).filter(Boolean);
  if (words.length === 0) return "?";
  const first = words[0][0] ?? "";
  const last = words.length > 1 ? (words[words.length - 1][0] ?? "") : "";
  return (first + last).toUpperCase();
}

/** Comment counts of a project's tasks (task id to count), while the comments extension is on in
 * the workspace for the person; empty while it is off, and nothing is fetched. */
export function useCommentCounts(ws: string, projectId: string, me: Me | undefined): Map<string, number> {
  const on = extensionOn(me, ws, "comments");
  const counts = useQuery(keys.commentCounts(ws, on ? projectId : "-"), () =>
    on ? http.get<CommentCount[]>(`/api/w/${ws}/ext/comments/projects/${projectId}/counts`) : Promise.resolve([]),
  );
  return new Map((on ? (counts.data ?? []) : []).filter(Boolean).map((count) => [count.id, count.count]));
}
