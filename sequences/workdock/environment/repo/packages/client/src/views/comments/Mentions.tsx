// "Mentioned you": the newest comments that mention the person, with the task and project they
// are on, shown on My tasks while the comments extension is on in the workspace.
import { commentExcerpt, type CommentMentioned } from "@workdock/shared";
import { http } from "../../api/http";
import { keys } from "../../cache/keys";
import { useQuery } from "../../cache/useQuery";
import { Link } from "../../router";

const SHOWN = 10;

export function Mentions({ ws }: { ws: string }) {
  const mentions = useQuery(keys.commentMentions(ws), () =>
    http.get<CommentMentioned[]>(`/api/w/${ws}/ext/comments/mentions?limit=${SHOWN}`),
  );
  if (mentions.status === "error") return null;
  const list = (mentions.data ?? []).filter(Boolean);
  return (
    <aside className="panel mentions" aria-label="Mentioned you">
      <h2>Mentioned you</h2>
      {mentions.status === "ready" && list.length === 0 && <p className="muted">Nobody has mentioned you yet.</p>}
      <ul>
        {list.map((mention) => (
          <li key={mention.id}>
            <span className="who">{mention.comment.authorName}</span> on{" "}
            <Link to={`/w/${ws}/p/${mention.projectKey}`}>{mention.projectName}</Link>
            <span className="muted"> · {mention.taskTitle}</span>
            <div className="excerpt">{commentExcerpt(mention.comment.body, 160)}</div>
          </li>
        ))}
      </ul>
    </aside>
  );
}
