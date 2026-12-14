/// <reference types="node" />
// Keyboard chords (src/shortcuts/keys.ts): how a shortcut is written in the catalog and what a key
// press is called, reduced to one canonical form so the two can be compared. These run in Node,
// which is not an Apple keyboard: Mod is Ctrl here.
import assert from "node:assert/strict";
import { describe, test } from "node:test";
import { chordOf, parseChord, parseKeys } from "./keys";

function press(key: string, mods: Partial<Record<"ctrlKey" | "metaKey" | "altKey" | "shiftKey" | "isComposing", boolean>> = {}) {
  return chordOf({ key, ctrlKey: false, metaKey: false, altKey: false, shiftKey: false, isComposing: false, ...mods });
}

describe("written chords", () => {
  test("letters are lower case; modifiers in the order Mod, Ctrl, Alt, Shift", () => {
    assert.equal(parseChord("K"), "k");
    assert.equal(parseChord("Shift+Alt+Mod+k"), "Mod+Alt+Shift+k");
    assert.equal(parseChord("ctrl+enter"), "Mod+Enter");
  });

  test("key names people write are the browser's names", () => {
    assert.equal(parseChord("esc"), "Escape");
    assert.equal(parseChord("Return"), "Enter");
    assert.equal(parseChord("space"), " ");
    assert.equal(parseChord("Shift+right"), "Shift+ArrowRight");
    assert.equal(parseChord("del"), "Delete");
  });

  test("a symbol carries its own Shift", () => {
    assert.equal(parseChord("?"), "?");
    assert.equal(parseChord("Shift+?"), "?");
    assert.equal(parseChord("/"), "/");
  });

  test("plus is a key too", () => {
    assert.equal(parseChord("+"), "+");
    assert.equal(parseChord("Mod++"), "Mod++");
  });

  test("an unknown modifier is an error naming it", () => {
    assert.throws(() => parseChord("Hyper+k"), /unknown modifier "Hyper"/);
  });

  test("sequences are chords pressed one after the other", () => {
    assert.deepEqual(parseKeys("g p"), ["g", "p"]);
    assert.deepEqual(parseKeys("  g   Shift+a "), ["g", "Shift+a"]);
  });
});

describe("key presses", () => {
  test("a press names the same chord as its written form", () => {
    assert.equal(press("k", { ctrlKey: true }), parseChord("Mod+k"));
    assert.equal(press("Enter", { ctrlKey: true }), parseChord("Mod+Enter"));
    assert.equal(press("X", { shiftKey: true }), parseChord("Shift+x"));
    assert.equal(press("?", { shiftKey: true }), parseChord("?"));
    assert.equal(press("ArrowRight", { shiftKey: true }), parseChord("Shift+right"));
  });

  test("Meta off Apple keyboards is its own modifier, not Mod", () => {
    assert.equal(press("k", { metaKey: true }), "Ctrl+k");
    assert.notEqual(press("k", { metaKey: true }), parseChord("Mod+k"));
  });

  test("modifiers alone, dead keys and composition are no chord", () => {
    for (const key of ["Shift", "Control", "Meta", "Alt", "Dead", "Process"]) assert.equal(press(key), null, key);
    assert.equal(press("a", { isComposing: true }), null);
    assert.equal(press(""), null);
  });
});
