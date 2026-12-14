// The search box in the bar under the top bar: Enter opens the search page for what was typed.
import { useEffect, useState, type FormEvent } from "react";
import { SEARCH_QUERY_MAX } from "@workdock/shared";
import { navigate } from "../../router";
import { searchPagePath } from "./searchApi";

export function SearchBox({ ws, initial }: { ws: string; initial: string }) {
  const [text, setText] = useState(initial);
  useEffect(() => setText(initial), [initial]);

  function submit(event: FormEvent) {
    event.preventDefault();
    const q = text.trim();
    if (q) navigate(searchPagePath(ws, q));
  }

  return (
    <form role="search" aria-label="Search workspace" className="search-box" onSubmit={submit}>
      <input
        type="search"
        aria-label="Search"
        placeholder="Search projects, tasks, comments"
        maxLength={SEARCH_QUERY_MAX}
        value={text}
        onChange={(event) => setText(event.target.value)}
      />
    </form>
  );
}
