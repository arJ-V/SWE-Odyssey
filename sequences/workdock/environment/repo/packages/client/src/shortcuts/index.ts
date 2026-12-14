// Keyboard shortcuts (docs/architecture.md, "The client"). Declare a shortcut in ./catalog, bind it
// from the view that handles it with useShortcuts(scope, { id: handler }); the help dialog ("?")
// lists it from the catalog.
export { allowed, SCOPES, SHORTCUTS, shortcut, shortcutsFor, type Scope, type ShortcutDef, type ShortcutId } from "./catalog";
export { activatesOnKey, focusField, focusSearch, isTypingTarget, modalOpen } from "./dom";
export { appleKeyboard, chordOf, displayChord, parseChord, parseKeys } from "./keys";
export { ShortcutHost } from "./ShortcutHost";
export type { Bindings, ShortcutHandler } from "./registry";
export { useShortcuts } from "./useShortcuts";
