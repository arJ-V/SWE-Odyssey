// The help for keyboard shortcuts ("?"): a dialog "Keyboard shortcuts" listing, by where they work,
// the shortcuts the person may use in this workspace. Shortcuts that work on the page as it is now
// are marked. Escape, the close button or a click outside closes it, and focus goes back where it was.
import { useEffect, useRef } from "react";
import type { Me } from "@workdock/shared";
import { t } from "../i18n";
import { SCOPES, sequencesOf, shortcutsFor, type Scope, type ShortcutDef, type ShortcutId } from "./catalog";
import { displayChord } from "./keys";
import { useLiveIds } from "./useShortcuts";

const SCOPE_TITLE = {
  global: "shortcuts.scope.global",
  project: "shortcuts.scope.project",
  board: "shortcuts.scope.board",
  drawer: "shortcuts.scope.drawer",
} as const satisfies Record<Scope, Parameters<typeof t>[0]>;

function Chord({ chord }: { chord: string }) {
  const parts = displayChord(chord);
  return (
    <span className="chord">
      {parts.map((part, index) => (
        <kbd key={index}>{part}</kbd>
      ))}
    </span>
  );
}

function Keys({ def }: { def: ShortcutDef }) {
  const sequences = sequencesOf(def.id);
  return (
    <span className="keys">
      {sequences.map((sequence, i) => (
        <span key={i} className="sequence">
          {i > 0 && <span className="muted"> {t("shortcuts.or")} </span>}
          {sequence.map((chord, j) => (
            <span key={j}>
              {j > 0 && <span className="muted"> {t("shortcuts.then")} </span>}
              <Chord chord={chord} />
            </span>
          ))}
        </span>
      ))}
    </span>
  );
}

export function ShortcutHelp({ ws, me, onClose }: { ws: string; me: Me; onClose: () => void }) {
  const close = useRef<HTMLButtonElement>(null);
  const live = useLiveIds();

  useEffect(() => {
    const before = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    close.current?.focus();
    return () => before?.focus();
  }, []);

  const groups = SCOPES.map((scope) => ({ scope, defs: shortcutsFor(scope, me, ws) })).filter((group) => group.defs.length > 0);

  return (
    <div className="dialog-backdrop" onClick={onClose}>
      <div
        role="dialog"
        aria-modal="true"
        aria-label={t("shortcuts.title")}
        className="dialog shortcut-help"
        onClick={(event) => event.stopPropagation()}
        onKeyDown={(event) => {
          if (event.key === "Escape") {
            event.preventDefault();
            onClose();
          }
        }}
      >
        <header className="dialog-head">
          <h2>{t("shortcuts.title")}</h2>
          <button ref={close} type="button" onClick={onClose}>
            {t("common.close")}
          </button>
        </header>
        <p className="muted">{t("shortcuts.intro")}</p>
        {groups.map(({ scope, defs }) => (
          <section key={scope} aria-label={t(SCOPE_TITLE[scope])}>
            <h3>{t(SCOPE_TITLE[scope])}</h3>
            <dl className="shortcut-list">
              {defs.map((def) => (
                <div key={def.id} className={def.elsewhere || live.has(def.id as ShortcutId) ? "live" : undefined}>
                  <dt>
                    <Keys def={def} />
                  </dt>
                  <dd>{t(def.message)}</dd>
                </div>
              ))}
            </dl>
          </section>
        ))}
      </div>
    </div>
  );
}
