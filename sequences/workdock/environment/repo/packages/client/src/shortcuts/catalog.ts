// Every keyboard shortcut of the client, in one list: its keys, where it works, what it does in the
// catalog's words, and who may use it. Views bind handlers to these ids (useShortcuts); the help
// dialog lists them from here, so a shortcut is documented by being declared.
//
// Who may use a shortcut is the same question the palette and the API ask: `permission` is a key
// of the permission map (packages/shared/src/permissions.ts), checked with can() against the role
// `me` gives for the workspace; `extension` must be on for the workspace in `me`. Both are read
// from the `me` of the current render, never kept, so a role change or a switched extension shows
// as soon as `me` is fetched again.
import { can, type Me, type Permission } from "@workdock/shared";
import { membershipOf } from "../auth/useMe";
import type { MessageId } from "../i18n";
import { parseKeys } from "./keys";

/** Where a shortcut works. Layers stack in this order; the innermost one with a binding wins. */
export const SCOPES = ["global", "project", "board", "drawer"] as const;
export type Scope = (typeof SCOPES)[number];

export interface ShortcutDef {
  id: string;
  /** Alternatives, each written as in ./keys ("g p", "Shift+ArrowRight"). */
  keys: readonly string[];
  scope: Scope;
  message: MessageId;
  permission?: Permission;
  extension?: string;
  /** Handled by another part of the app (the palette's own Ctrl+K); listed in the help only. */
  elsewhere?: boolean;
}

export const SHORTCUTS = [
  { id: "help", keys: ["?"], scope: "global", message: "shortcuts.help" },
  { id: "palette", keys: ["Mod+k"], scope: "global", message: "shortcuts.palette", elsewhere: true },
  { id: "search", keys: ["/"], scope: "global", message: "shortcuts.search", permission: "projects.read" },
  { id: "go.projects", keys: ["g p"], scope: "global", message: "shortcuts.go.projects" },
  { id: "go.my", keys: ["g m"], scope: "global", message: "shortcuts.go.my" },
  { id: "go.inbox", keys: ["g i"], scope: "global", message: "shortcuts.go.inbox" },
  { id: "go.activity", keys: ["g a"], scope: "global", message: "shortcuts.go.activity", permission: "activity.read" },
  { id: "go.templates", keys: ["g t"], scope: "global", message: "shortcuts.go.templates", extension: "templates" },
  { id: "go.members", keys: ["g u"], scope: "global", message: "shortcuts.go.members", permission: "members.read" },

  { id: "task.new", keys: ["c"], scope: "project", message: "shortcuts.newTask", permission: "tasks.write" },

  { id: "board.next", keys: ["j", "ArrowDown"], scope: "board", message: "shortcuts.board.next" },
  { id: "board.previous", keys: ["k", "ArrowUp"], scope: "board", message: "shortcuts.board.previous" },
  { id: "board.left", keys: ["h", "ArrowLeft"], scope: "board", message: "shortcuts.board.left" },
  { id: "board.right", keys: ["l", "ArrowRight"], scope: "board", message: "shortcuts.board.right" },
  { id: "board.open", keys: ["Enter", "o"], scope: "board", message: "shortcuts.board.open" },
  { id: "board.select", keys: ["x"], scope: "board", message: "shortcuts.board.select" },
  { id: "board.toDone", keys: ["Shift+ArrowRight", "d"], scope: "board", message: "shortcuts.board.toDone", permission: "tasks.write" },
  { id: "board.toOpen", keys: ["Shift+ArrowLeft", "u"], scope: "board", message: "shortcuts.board.toOpen", permission: "tasks.write" },
  { id: "board.clear", keys: ["Escape"], scope: "board", message: "shortcuts.board.clear" },

  { id: "drawer.close", keys: ["Escape"], scope: "drawer", message: "shortcuts.drawer.close" },
  { id: "drawer.next", keys: ["j"], scope: "drawer", message: "shortcuts.drawer.next" },
  { id: "drawer.previous", keys: ["k"], scope: "drawer", message: "shortcuts.drawer.previous" },
  { id: "drawer.rename", keys: ["e"], scope: "drawer", message: "shortcuts.drawer.rename", permission: "tasks.write" },
  { id: "drawer.toggle", keys: ["d"], scope: "drawer", message: "shortcuts.drawer.toggle", permission: "tasks.write" },
  { id: "drawer.assignMe", keys: ["a"], scope: "drawer", message: "shortcuts.drawer.assignMe", permission: "tasks.write" },
  {
    id: "drawer.comment",
    keys: ["m"],
    scope: "drawer",
    message: "shortcuts.drawer.comment",
    permission: "comments.write",
    extension: "comments",
  },
] as const satisfies readonly ShortcutDef[];

export type ShortcutId = (typeof SHORTCUTS)[number]["id"];

const byId = new Map<string, ShortcutDef>(SHORTCUTS.map((def) => [def.id, def]));

/** A shortcut's definition. */
export function shortcut(id: ShortcutId): ShortcutDef {
  return byId.get(id)!;
}

/** Each shortcut's keys as canonical chord sequences, parsed once. */
const parsed = new Map<string, string[][]>(SHORTCUTS.map((def) => [def.id, def.keys.map(parseKeys)]));

export function sequencesOf(id: string): string[][] {
  return parsed.get(id) ?? [];
}

/** Whether the person may use a shortcut in a workspace, by the `me` of this render. */
export function allowed(def: ShortcutDef, me: Me | undefined, ws: string | null): boolean {
  const membership = membershipOf(me, ws);
  if (!membership) return !def.permission && !def.extension;
  if (def.permission && !can(membership.role, def.permission)) return false;
  if (def.extension && !membership.extensions.includes(def.extension)) return false;
  return true;
}

/** The shortcuts of a scope the person may use, in catalog order. */
export function shortcutsFor(scope: Scope, me: Me | undefined, ws: string | null): ShortcutDef[] {
  return SHORTCUTS.filter((def) => def.scope === scope && allowed(def, me, ws));
}
