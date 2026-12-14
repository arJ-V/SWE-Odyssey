// Key chords: how a key press is named, and how a shortcut's keys are written.
//
// A shortcut's keys are written as chords separated by spaces, pressed one after the other:
// "g p" is g, then p; "Mod+Enter" is Ctrl+Enter (Cmd+Enter on Apple keyboards); "Shift+ArrowRight";
// "?" and "/" as typed (the Shift a symbol needs is part of the symbol, not written). Letters are
// written in lower case; "Shift+x" is a capital X.
//
// The canonical form of a chord, which both sides are reduced to: modifiers in the order Mod, Ctrl,
// Alt, Shift, then the key. "Ctrl" appears only on Apple keyboards, where Mod is Cmd.

const APPLE =
  typeof navigator !== "undefined" && /Mac|iPhone|iPad|iPod/.test(navigator.platform || navigator.userAgent || "");

const MODIFIER_KEYS = new Set(["Control", "Meta", "Alt", "Shift", "AltGraph", "CapsLock", "Fn", "OS", "Hyper", "Super"]);

/** Key names as KeyboardEvent.key gives them, with the spellings people write in specs. */
const ALIASES: Record<string, string> = {
  esc: "Escape",
  escape: "Escape",
  enter: "Enter",
  return: "Enter",
  space: " ",
  spacebar: " ",
  up: "ArrowUp",
  down: "ArrowDown",
  left: "ArrowLeft",
  right: "ArrowRight",
  arrowup: "ArrowUp",
  arrowdown: "ArrowDown",
  arrowleft: "ArrowLeft",
  arrowright: "ArrowRight",
  tab: "Tab",
  backspace: "Backspace",
  delete: "Delete",
  del: "Delete",
  home: "Home",
  end: "End",
  pageup: "PageUp",
  pagedown: "PageDown",
};

function keyName(raw: string): string {
  if (raw.length === 1) return raw.toLowerCase();
  return ALIASES[raw.toLowerCase()] ?? raw;
}

/** Whether a key is a printed symbol other than a letter ("?", "/", "1"): Shift is part of it. */
function isSymbol(key: string): boolean {
  return key.length === 1 && key.toLowerCase() === key.toUpperCase() && key !== " ";
}

function canonical(mod: boolean, ctrl: boolean, alt: boolean, shift: boolean, key: string): string {
  const parts: string[] = [];
  if (mod) parts.push("Mod");
  if (ctrl) parts.push("Ctrl");
  if (alt) parts.push("Alt");
  if (shift && !isSymbol(key)) parts.push("Shift");
  parts.push(key);
  return parts.join("+");
}

/** One chord as written ("Mod+Enter", "Shift+x", "?") in canonical form. */
export function parseChord(written: string): string {
  const parts = written.split("+");
  // "+" itself, alone or as the last part ("Shift++"), is the key.
  let key = parts.pop() ?? "";
  if (key === "" && parts.length > 0 && parts[parts.length - 1] === "") {
    parts.pop();
    key = "+";
  }
  let mod = false;
  let ctrl = false;
  let alt = false;
  let shift = false;
  for (const part of parts) {
    switch (part.toLowerCase()) {
      case "mod":
      case "cmdorctrl":
        mod = true;
        break;
      case "ctrl":
      case "control":
        if (APPLE) ctrl = true;
        else mod = true;
        break;
      case "cmd":
      case "meta":
        if (APPLE) mod = true;
        else ctrl = true;
        break;
      case "alt":
      case "option":
        alt = true;
        break;
      case "shift":
        shift = true;
        break;
      default:
        throw new Error(`shortcuts: unknown modifier "${part}" in "${written}"`);
    }
  }
  return canonical(mod, ctrl, alt, shift, keyName(key));
}

/** A shortcut's keys as written ("g p") as the canonical chords to press in order. */
export function parseKeys(written: string): string[] {
  return written.trim().split(/\s+/).map(parseChord);
}

/** The chord a key press makes, in canonical form; null for a modifier pressed on its own and for
 * keys an input method is still composing. */
export function chordOf(event: Pick<KeyboardEvent, "key" | "ctrlKey" | "metaKey" | "altKey" | "shiftKey" | "isComposing">): string | null {
  if (event.isComposing || !event.key || event.key === "Dead" || event.key === "Process") return null;
  if (MODIFIER_KEYS.has(event.key)) return null;
  const mod = APPLE ? event.metaKey : event.ctrlKey;
  const ctrl = APPLE ? event.ctrlKey : event.metaKey;
  return canonical(mod, ctrl, event.altKey, event.shiftKey, keyName(event.key));
}

const SHOWN: Record<string, string> = {
  " ": "Space",
  ArrowUp: "↑",
  ArrowDown: "↓",
  ArrowLeft: "←",
  ArrowRight: "→",
  Escape: "Esc",
};

/** How a canonical chord is shown to people: "Ctrl+Enter" (or "⌘Enter" on Apple keyboards). */
export function displayChord(chord: string): string[] {
  return chord.split("+").map((part, index, all) => {
    if (index < all.length - 1) {
      if (part === "Mod") return APPLE ? "⌘" : "Ctrl";
      if (part === "Alt") return APPLE ? "⌥" : "Alt";
      if (part === "Shift") return APPLE ? "⇧" : "Shift";
      return part;
    }
    // Letters are shown as pressed, in lower case: "Shift+x" reads as Shift and x.
    return SHOWN[part] ?? part;
  });
}

/** Whether the keyboard is an Apple one (Mod is Cmd). */
export function appleKeyboard(): boolean {
  return APPLE;
}
