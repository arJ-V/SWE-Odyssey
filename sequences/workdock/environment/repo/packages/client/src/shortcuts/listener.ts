// The one keydown listener behind every shortcut. It names the chord, leaves typing and modal
// dialogs alone, collects sequences ("g" then "p") and hands what was pressed to the live layers
// (./registry). Installed by the ShortcutHost while the app is shown.
import { activatesOnKey, isTypingTarget, modalOpen } from "./dom";
import { chordOf } from "./keys";
import { dispatch, setTyped, typedSoFar } from "./registry";

/** How long the second key of a sequence may wait for the first. */
export const SEQUENCE_MS = 1200;

let timer: number | null = null;

function clearTyped(): void {
  if (timer !== null) window.clearTimeout(timer);
  timer = null;
  setTyped([]);
}

function onKeyDown(event: KeyboardEvent): void {
  // A key held down does not repeat its way through a sequence.
  if (event.defaultPrevented || (event.repeat && typedSoFar().length > 0)) return;
  const chord = chordOf(event);
  if (!chord) return;
  // A field keeps its keys (Escape included: a field that wants it, like the drawer's title, handles
  // it itself); a modal dialog has the keyboard; Enter and Space belong to a focused button.
  if (isTypingTarget(event.target) || modalOpen() || activatesOnKey(event.target, event.key)) {
    clearTyped();
    return;
  }
  const pressed = [...typedSoFar(), chord];
  let outcome = dispatch(pressed, event);
  if (outcome === "none" && pressed.length > 1) {
    // "g" then something no sequence continues with: drop the "g" and try the key on its own.
    outcome = dispatch([chord], event);
    if (outcome === "pending") {
      event.preventDefault();
      setTyped([chord]);
      arm();
      return;
    }
  }
  if (outcome === "handled") {
    event.preventDefault();
    clearTyped();
  } else if (outcome === "pending") {
    event.preventDefault();
    setTyped(pressed);
    arm();
  } else {
    clearTyped();
  }
}

function arm(): void {
  if (timer !== null) window.clearTimeout(timer);
  timer = window.setTimeout(clearTyped, SEQUENCE_MS);
}

let installs = 0;

/** Starts listening (once, however many hosts ask); returns the function that stops. */
export function installKeyListener(): () => void {
  if (installs++ === 0) window.addEventListener("keydown", onKeyDown);
  return () => {
    if (--installs === 0) {
      window.removeEventListener("keydown", onKeyDown);
      clearTyped();
    }
  };
}
