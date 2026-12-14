// Keyboard shortcuts for the whole app: installs the key listener, binds the shortcuts that work
// anywhere (help, search, "g" then a letter to go somewhere) and the project page's "c", shows the
// sequence being typed, and the help dialog. Rendered once by App, beside the header tools.
//
// What a person may use is decided from the `me` App passes down on each render (catalog
// `allowed`): a shortcut to a page their role cannot read, or to a switched-off extension, is not
// bound, as the palette does not offer such commands.
import { useEffect, useState } from "react";
import type { Me } from "@workdock/shared";
import { navigate, type Route } from "../router";
import { t } from "../i18n";
import { allowed, shortcut, type ShortcutId } from "./catalog";
import { focusField, focusSearch } from "./dom";
import { displayChord } from "./keys";
import { installKeyListener } from "./listener";
import type { Bindings } from "./registry";
import { ShortcutHelp } from "./ShortcutHelp";
import { useShortcuts, useTypedSoFar } from "./useShortcuts";

const PAGES: Partial<Record<ShortcutId, string>> = {
  "go.projects": "projects",
  "go.my": "my",
  "go.inbox": "inbox",
  "go.activity": "activity",
  "go.templates": "templates",
  "go.members": "members",
};

export function ShortcutHost({ ws, me, route }: { ws: string; me: Me; route: Route }) {
  const [help, setHelp] = useState(false);
  const typed = useTypedSoFar();

  useEffect(() => installKeyListener(), []);

  const may = (id: ShortcutId) => allowed(shortcut(id), me, ws);

  const global: Bindings = { help: () => setHelp(true) };
  if (may("search")) global.search = () => focusSearch();
  for (const [id, page] of Object.entries(PAGES) as [ShortcutId, string][]) {
    if (!may(id)) continue;
    global[id] = () => {
      const path = `/w/${encodeURIComponent(ws)}/${page}`;
      if (window.location.pathname !== path) navigate(path);
    };
  }
  useShortcuts("global", global);

  // The project page's new-task field, wherever the list or the board renders it.
  useShortcuts(
    "project",
    may("task.new") ? { "task.new": () => focusField("New task title") } : {},
    route.name === "project",
  );

  return (
    <>
      {typed.length > 0 && (
        <div className="shortcut-typed" aria-live="polite">
          {t("shortcuts.pending", { keys: typed.map((chord) => displayChord(chord).join("+")).join(" ") })}
        </div>
      )}
      {help && <ShortcutHelp ws={ws} me={me} onClose={() => setHelp(false)} />}
    </>
  );
}
