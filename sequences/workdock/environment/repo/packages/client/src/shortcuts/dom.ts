// What the page is doing when a key is pressed: whether someone is typing in a field, whether a
// modal dialog (the palette, the shortcut help) has the keyboard, and finding the fields some
// shortcuts move to. Fields are found by their accessible names, the same names the UI contract
// fixes (docs/architecture.md), so a shortcut follows the field wherever a view renders it.

const TEXT_INPUTS = new Set([
  "text", "search", "email", "url", "tel", "password", "number", "date", "datetime-local", "month", "time", "week",
]);

/** Whether keys pressed in this element are typing: text fields, text areas, selects and
 * anything editable. Shortcuts leave those keys alone. */
export function isTypingTarget(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  if (target.isContentEditable) return true;
  if (target instanceof HTMLTextAreaElement || target instanceof HTMLSelectElement) return true;
  if (target instanceof HTMLInputElement) return TEXT_INPUTS.has(target.type);
  return false;
}

/** Whether Enter or Space on this element already does something (a button, a link, a box to
 * tick): shortcuts leave those two keys to it. */
export function activatesOnKey(target: EventTarget | null, key: string): boolean {
  if (key !== "Enter" && key !== " ") return false;
  if (!(target instanceof HTMLElement)) return false;
  if (target instanceof HTMLButtonElement || target instanceof HTMLAnchorElement) return true;
  if (target instanceof HTMLInputElement) return target.type === "checkbox" || target.type === "radio";
  const role = target.getAttribute("role");
  return role === "button" || role === "option" || role === "tab" || role === "checkbox" || role === "link";
}

/** Whether a modal dialog is open (the command palette, the shortcut help): it has the keyboard. */
export function modalOpen(): boolean {
  return document.querySelector('[aria-modal="true"]') !== null;
}

function escape(name: string): string {
  return name.replace(/["\\]/g, "\\$&");
}

/** Focuses the first field named `name` (its aria-label); false when there is none on the page. */
export function focusField(name: string, select = false): boolean {
  const field = document.querySelector<HTMLInputElement | HTMLTextAreaElement>(
    `input[aria-label="${escape(name)}"], textarea[aria-label="${escape(name)}"]`,
  );
  if (!field || field.disabled) return false;
  field.focus();
  if (select) field.select();
  field.scrollIntoView({ block: "nearest" });
  return true;
}

/** Focuses the search box of the bar under the top bar (form "Search workspace"). */
export function focusSearch(): boolean {
  const field = document.querySelector<HTMLInputElement>('form[role="search"][aria-label="Search workspace"] input');
  if (!field) return false;
  field.focus();
  field.select();
  return true;
}
