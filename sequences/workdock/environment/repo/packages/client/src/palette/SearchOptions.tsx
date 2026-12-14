// The palette's "Search..." provider (docs/adr/0013-search.md). While something is typed in the
// command palette, it offers, below the commands, the best few hits for it and an option to search
// for it on the search page. Commands come first: the palette is for commands, and Enter runs the
// first one; Enter searches only when no command matches.
import { useEffect, useState } from "react";
import { searchKindLabel, type SearchHit } from "@workdock/shared";
import { navigate } from "../router";
import { hitPath, searchPagePath, usePaletteSearch } from "../views/search/searchApi";

/** Typing pauses this long before the palette asks the server. */
const SETTLE_MS = 180;
const MIN_LENGTH = 2;

/** Opens the search page for what was typed in the palette. */
export function openSearch(ws: string, text: string): boolean {
  const q = text.trim();
  if (q.length < MIN_LENGTH) return false;
  navigate(searchPagePath(ws, q));
  return true;
}

function Hits({ ws, q, onDone }: { ws: string; q: string; onDone: () => void }) {
  const found = usePaletteSearch(ws, q);
  const hits = (found.data?.hits ?? []).filter(Boolean);
  const go = (hit: SearchHit) => {
    navigate(hitPath(ws, hit));
    onDone();
  };
  return (
    <>
      {hits.map((hit) => (
        <li key={hit.id} role="option" aria-selected="false" className="search-option" onClick={() => go(hit)}>
          <span className="kind">{searchKindLabel(hit.kind)}</span> {hit.title || "(untitled)"}
          {hit.projectKey && hit.kind !== "project" && <span className="muted"> · {hit.projectKey}</span>}
        </li>
      ))}
    </>
  );
}

export function SearchOptions({ ws, text, onDone }: { ws: string; text: string; onDone: () => void }) {
  const [settled, setSettled] = useState("");
  const q = text.trim();
  useEffect(() => {
    const timer = window.setTimeout(() => setSettled(q), SETTLE_MS);
    return () => window.clearTimeout(timer);
  }, [q]);
  if (q.length < MIN_LENGTH) return null;
  return (
    <ul role="listbox" aria-label="Search" className="palette-search">
      {settled.length >= MIN_LENGTH && <Hits ws={ws} q={settled} onDone={onDone} />}
      <li
        role="option"
        aria-selected="false"
        onClick={() => {
          if (openSearch(ws, q)) onDone();
        }}
      >
        Search for “{q}”
      </li>
    </ul>
  );
}
