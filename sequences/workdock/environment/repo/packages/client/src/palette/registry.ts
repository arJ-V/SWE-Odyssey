// Palette commands: each manifest command (from the generated registry) joined with the client
// registration its extension made in activate(palette) (ADR 0002).
import { can, type Me, type ManifestCommandT, type PaletteApi, type RunContext } from "@workdock/shared";
import { extensions } from "../extensions/registry.gen";

export interface PaletteCommand extends ManifestCommandT {
  extensionId: string;
  builtIn: boolean;
  run(c: RunContext): Promise<void>;
}

const registrations = new Map<string, { run(c: RunContext): Promise<void> }>();

export const palette: PaletteApi = {
  register(commandId, command) {
    if (registrations.has(commandId)) throw new Error(`palette: ${commandId} is registered twice`);
    registrations.set(commandId, command);
  },
};

export function allCommands(): PaletteCommand[] {
  const out: PaletteCommand[] = [];
  for (const { manifest } of extensions) {
    for (const command of manifest.commands) {
      const registration = registrations.get(command.id);
      if (!registration) continue;
      out.push({ ...command, extensionId: manifest.id, builtIn: Boolean(manifest.builtIn), run: registration.run });
    }
  }
  return out;
}

const available = new Map<string, PaletteCommand[]>();

/** The commands a person may run in a workspace: their role allows it and its extension is on. */
export function availableCommands(ws: string, me: Me): PaletteCommand[] {
  const known = available.get(ws);
  if (known) return known;
  const membership = me.memberships.find((m) => m.workspace.slug === ws);
  const commands = membership
    ? allCommands().filter(
        (command) =>
          (command.builtIn || membership.extensions.includes(command.extensionId)) &&
          can(membership.role, command.permission),
      )
    : [];
  available.set(ws, commands);
  return commands;
}
