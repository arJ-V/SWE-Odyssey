// Whether an extension is on for the person in a workspace, as `me` says (the list the API answers
// with each membership). Views that belong to an extension (the Discussion panel, the Templates page)
// ask this before they show anything or fetch its routes, as the palette does for commands.
import type { Me } from "@workdock/shared";

export function extensionOn(me: Me | undefined, ws: string, extensionId: string): boolean {
  const membership = me?.memberships.find((m) => m.workspace.slug === ws);
  return Boolean(membership?.extensions.includes(extensionId));
}
