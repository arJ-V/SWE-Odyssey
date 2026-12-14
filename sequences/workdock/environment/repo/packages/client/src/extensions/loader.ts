// Calls each extension's activate(palette), once, at start.
import type { ClientExtension } from "@workdock/shared";
import { palette } from "../palette/registry";
import { extensions } from "./registry.gen";

let loaded = false;

export function loadExtensions(): void {
  if (loaded) return;
  loaded = true;
  for (const entry of extensions) (entry.module as ClientExtension).activate(palette);
}
