// Context keys a command's `when` may use (ADR 0002). Views set them; the palette evaluates each
// command's `when` against them when it opens.
import type { Project } from "@workdock/shared";

export const CONTEXT_KEYS = {
  "project.open": "a project page is open",
  "project.archived": "the open project is archived",
  "workspace.slug": "the current workspace",
} as const;

export type ContextKey = keyof typeof CONTEXT_KEYS;

interface PaletteContext {
  values: Partial<Record<ContextKey, string | number | boolean>>;
  project: Project | null;
}

let context: PaletteContext = { values: {}, project: null };

export function setPaletteContext(next: { ws: string | null; project: Project | null }): void {
  context = {
    project: next.project,
    values: {
      "workspace.slug": next.ws ?? "",
      "project.open": next.project !== null,
      "project.archived": next.project?.status === "archived",
    },
  };
}

export function paletteContext(): PaletteContext {
  return context;
}
