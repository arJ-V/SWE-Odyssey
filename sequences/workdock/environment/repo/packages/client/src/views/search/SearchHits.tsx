// A list of search hits: what was found (a project, a task, a comment, a template), its title, where
// it is, and the words that matched, marked. Archived projects' hits say so.
import { searchKindLabel, snippetParts, type SearchHit } from "@workdock/shared";
import { Link } from "../../router";
import { hitPath } from "./searchApi";

export function Snippet({ text }: { text: string }) {
  return (
    <span className="snippet">
      {snippetParts(text).map((part, index) => (part.match ? <mark key={index}>{part.text}</mark> : <span key={index}>{part.text}</span>))}
    </span>
  );
}

function where(hit: SearchHit): string | null {
  if (hit.kind === "project_template") return null;
  if (hit.kind === "project") return hit.projectKey;
  const project = hit.projectName ? `${hit.projectName} (${hit.projectKey})` : hit.projectKey;
  return hit.kind === "comment" ? `on a task in ${project}` : `in ${project}`;
}

export function SearchHits({ ws, hits, label = "Search results" }: { ws: string; hits: SearchHit[]; label?: string }) {
  return (
    <ol aria-label={label} className="search-hits">
      {hits.map((hit) => (
        <li key={hit.id} className={`search-hit ${hit.kind}`}>
          <span className="kind">{searchKindLabel(hit.kind)}</span>
          <Link to={hitPath(ws, hit)} className="title">
            {hit.title || "(untitled)"}
          </Link>
          {hit.kind === "task" && hit.taskState === "done" && <span className="muted"> · done</span>}
          {hit.projectStatus === "archived" && <span className="archived">Archived</span>}
          {where(hit) && <span className="where muted">{where(hit)}</span>}
          {hit.snippet && <Snippet text={hit.snippet} />}
        </li>
      ))}
    </ol>
  );
}
