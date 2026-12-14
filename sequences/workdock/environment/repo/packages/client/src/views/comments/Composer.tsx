// The comment box: a textarea that suggests people while an @handle is being typed. Up and Down move
// through the suggestions, Enter or Tab takes one, Escape closes them; Ctrl+Enter (or Cmd+Enter)
// sends. The suggestions are the workspace's members whose handle or name starts with what has been
// typed after the @.
import { useLayoutEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import { COMMENT_MAX_LENGTH, handleAt, handleOf, type Membership } from "@workdock/shared";

const SUGGESTIONS = 6;

interface Suggestion {
  handle: string;
  name: string;
}

function suggestionsFor(members: Membership[], prefix: string): Suggestion[] {
  const out: Suggestion[] = [];
  for (const member of members) {
    const handle = handleOf(member.email);
    const name = member.displayName.toLowerCase();
    if (handle.startsWith(prefix) || name.startsWith(prefix) || name.split(/\s+/).some((word) => word.startsWith(prefix))) {
      out.push({ handle, name: member.displayName });
    }
    if (out.length === SUGGESTIONS) break;
  }
  return out;
}

export function Composer({
  label,
  members,
  initial = "",
  submitLabel,
  pending,
  onSubmit,
  onCancel,
}: {
  label: string;
  members: Membership[];
  initial?: string;
  submitLabel: string;
  pending: boolean;
  onSubmit: (body: string) => Promise<boolean>;
  onCancel?: () => void;
}) {
  const [body, setBody] = useState(initial);
  const [caret, setCaret] = useState(initial.length);
  const [active, setActive] = useState(0);
  const [dismissed, setDismissed] = useState<number | null>(null);
  const area = useRef<HTMLTextAreaElement>(null);
  // Where the caret goes once the text a suggestion changed is on the page: set before any key
  // typed after it is handled, so nothing typed lands at the end of the text instead.
  const caretAfterRender = useRef<number | null>(null);

  useLayoutEffect(() => {
    const at = caretAfterRender.current;
    if (at === null || !area.current) return;
    caretAfterRender.current = null;
    area.current.focus();
    area.current.setSelectionRange(at, at);
  });

  const typing = handleAt(body, caret);
  const suggestions = typing && typing.start !== dismissed ? suggestionsFor(members, typing.prefix) : [];
  const left = COMMENT_MAX_LENGTH - body.trim().length;

  function take(suggestion: Suggestion) {
    if (!typing) return;
    const before = body.slice(0, typing.start);
    const after = body.slice(caret).replace(/^[A-Za-z0-9._-]*/, "");
    const inserted = `@${suggestion.handle} `;
    const next = before + inserted + after;
    setBody(next);
    const at = before.length + inserted.length;
    setCaret(at);
    setActive(0);
    caretAfterRender.current = at;
  }

  async function submit(event?: FormEvent) {
    event?.preventDefault();
    if (!body.trim() || left < 0 || pending) return;
    if (await onSubmit(body)) {
      setBody("");
      setCaret(0);
    }
  }

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (suggestions.length > 0) {
      if (event.key === "ArrowDown" || event.key === "ArrowUp") {
        event.preventDefault();
        const step = event.key === "ArrowDown" ? 1 : suggestions.length - 1;
        setActive((current) => (current + step) % suggestions.length);
        return;
      }
      if (event.key === "Enter" || event.key === "Tab") {
        event.preventDefault();
        take(suggestions[Math.min(active, suggestions.length - 1)]);
        return;
      }
      if (event.key === "Escape") {
        event.preventDefault();
        event.stopPropagation();
        setDismissed(typing?.start ?? null);
        return;
      }
    }
    if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
      event.preventDefault();
      void submit();
    } else if (event.key === "Escape" && onCancel) {
      event.preventDefault();
      event.stopPropagation();
      onCancel();
    }
  }

  return (
    <form className="composer" onSubmit={submit}>
      <textarea
        ref={area}
        aria-label={label}
        rows={3}
        value={body}
        placeholder="Write a comment. @ mentions someone; Ctrl+Enter sends."
        onChange={(event) => {
          setBody(event.target.value);
          setCaret(event.target.selectionStart);
          setDismissed(null);
        }}
        onSelect={(event) => setCaret(event.currentTarget.selectionStart)}
        onKeyDown={onKeyDown}
      />
      {suggestions.length > 0 && (
        <ul role="listbox" aria-label="People to mention" className="mention-suggestions">
          {suggestions.map((suggestion, index) => (
            <li
              key={suggestion.handle}
              role="option"
              aria-selected={index === active}
              onMouseDown={(event) => {
                event.preventDefault();
                take(suggestion);
              }}
            >
              {suggestion.name} <span className="muted">@{suggestion.handle}</span>
            </li>
          ))}
        </ul>
      )}
      <div className="composer-actions">
        <button type="submit" disabled={pending || !body.trim() || left < 0}>
          {submitLabel}
        </button>
        {onCancel && (
          <button type="button" onClick={onCancel}>
            Cancel
          </button>
        )}
        {left < 200 && <span className={left < 0 ? "error" : "muted"}>{left} characters left</span>}
      </div>
    </form>
  );
}
