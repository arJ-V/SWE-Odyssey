// The shortcuts that are live now, as a stack of layers: each mounted view that handles shortcuts
// pushes a layer (useShortcuts) and pops it when it goes. A key press goes to the innermost layer
// that binds it: the task drawer's Escape closes the drawer before the board's Escape clears the
// selection. Layers are ordered by scope (catalog SCOPES), then by when they were pushed.
//
// Chords are collected into a sequence while some live binding starts with what has been pressed
// ("g", then "p"); a sequence that matches nothing is dropped, and its last chord is tried alone.
import { SCOPES, sequencesOf, type Scope, type ShortcutId } from "./catalog";

/** Handles a shortcut. Returning false declines it: the next layer down may take it. */
export type ShortcutHandler = (event: KeyboardEvent) => boolean | void;

export type Bindings = Partial<Record<ShortcutId, ShortcutHandler>>;

interface Layer {
  id: number;
  scope: Scope;
  bindings: Bindings;
}

let layers: Layer[] = [];
let counter = 0;

function order(layer: Layer): number {
  return SCOPES.indexOf(layer.scope);
}

/** Adds a layer of bindings; returns the function that removes it. */
export function pushLayer(scope: Scope, bindings: Bindings): () => void {
  const layer: Layer = { id: ++counter, scope, bindings };
  layers = [...layers, layer].sort((a, b) => order(a) - order(b) || a.id - b.id);
  emit();
  return () => {
    layers = layers.filter((other) => other.id !== layer.id);
    emit();
  };
}

/** The live layers, innermost first. */
function innermostFirst(): Layer[] {
  return [...layers].reverse();
}

function same(a: readonly string[], b: readonly string[]): boolean {
  return a.length === b.length && a.every((chord, i) => chord === b[i]);
}

function startsWith(sequence: readonly string[], prefix: readonly string[]): boolean {
  return sequence.length > prefix.length && prefix.every((chord, i) => chord === sequence[i]);
}

export type Outcome = "handled" | "pending" | "none";

/** Offers a pressed sequence to the live layers, innermost first. */
export function dispatch(pressed: readonly string[], event: KeyboardEvent): Outcome {
  let pending = false;
  for (const layer of innermostFirst()) {
    for (const [id, handler] of Object.entries(layer.bindings) as [ShortcutId, ShortcutHandler | undefined][]) {
      if (!handler) continue;
      for (const sequence of sequencesOf(id)) {
        if (same(sequence, pressed)) {
          if (handler(event) !== false) return "handled";
        } else if (startsWith(sequence, pressed)) {
          pending = true;
        }
      }
    }
  }
  return pending ? "pending" : "none";
}

/** The ids bound in the live layers (for the help dialog's "here now" marks). */
export function liveIds(): Set<ShortcutId> {
  const out = new Set<ShortcutId>();
  for (const layer of layers) for (const id of Object.keys(layer.bindings)) out.add(id as ShortcutId);
  return out;
}

// --- the sequence being typed, for the "g …" hint ------------------------------------------------

let typed: readonly string[] = [];
const listeners = new Set<() => void>();

function emit(): void {
  listeners.forEach((listener) => listener());
}

export function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

/** The chords typed so far of a sequence that is not complete yet (empty when none is). */
export function typedSoFar(): readonly string[] {
  return typed;
}

export function setTyped(next: readonly string[]): void {
  if (same(typed, next)) return;
  typed = next;
  emit();
}

/** The live layers' version, for components that show what is bound (changes on push and pop). */
export function layerSnapshot(): readonly unknown[] {
  return layers;
}
