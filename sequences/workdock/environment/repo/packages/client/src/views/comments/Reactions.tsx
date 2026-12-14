// A comment's reactions: one toggle per reaction it has (pressed when the person gave it, with who
// gave it as the title), and "Add reaction" for the rest while the person may comment.
import { useState } from "react";
import { COMMENT_REACTIONS, REACTION_LABELS, type Comment, type CommentReaction, type Membership } from "@workdock/shared";

export function Reactions({
  comment,
  meId,
  members,
  canReact,
  pending,
  onReact,
}: {
  comment: Comment;
  meId: string;
  members: Membership[];
  canReact: boolean;
  pending: boolean;
  onReact: (reaction: CommentReaction, on: boolean) => void;
}) {
  const [picking, setPicking] = useState(false);
  const names = new Map(members.map((member) => [member.userId, member.displayName]));
  const given = new Set(comment.reactions.map((r) => r.reaction));
  const missing = COMMENT_REACTIONS.filter((reaction) => !given.has(reaction));
  if (comment.reactions.length === 0 && !canReact) return null;

  return (
    <div className="reactions" role="group" aria-label="Reactions">
      {comment.reactions.map(({ reaction, userIds }) => {
        const mine = userIds.includes(meId);
        const label = REACTION_LABELS[reaction];
        const who = userIds.map((id) => (id === meId ? "you" : (names.get(id) ?? "someone"))).join(", ");
        return (
          <button
            key={reaction}
            type="button"
            className={mine ? "reaction mine" : "reaction"}
            aria-pressed={mine}
            aria-label={`${label.name}: ${userIds.length}`}
            title={`${label.name}: ${who}`}
            disabled={!canReact || pending}
            onClick={() => onReact(reaction, !mine)}
          >
            {label.symbol} {userIds.length}
          </button>
        );
      })}
      {canReact && missing.length > 0 && (
        <span className="reaction-picker">
          <button type="button" aria-expanded={picking} disabled={pending} onClick={() => setPicking(!picking)}>
            Add reaction
          </button>
          {picking && (
            <span role="menu" aria-label="Reactions to add">
              {missing.map((reaction) => (
                <button
                  key={reaction}
                  type="button"
                  role="menuitem"
                  aria-label={REACTION_LABELS[reaction].name}
                  onClick={() => {
                    setPicking(false);
                    onReact(reaction, true);
                  }}
                >
                  {REACTION_LABELS[reaction].symbol}
                </button>
              ))}
            </span>
          )}
        </span>
      )}
    </div>
  );
}
