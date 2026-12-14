// A comment's text, shown from tokens (packages/shared/src/commentText.ts), never from markup: what
// someone typed cannot become HTML. Mentions show the person's current name, with the handle the
// author wrote as its title.
import type { CommentMention } from "@workdock/shared";
import { commentParagraphs } from "@workdock/shared";

export function CommentText({ body, mentions }: { body: string; mentions: CommentMention[] }) {
  const byHandle = new Map(mentions.map((mention) => [mention.handle, mention]));
  return (
    <div className="comment-text">
      {commentParagraphs(body).map((paragraph, p) => (
        <p key={p}>
          {paragraph.tokens.map((token, t) => {
            switch (token.kind) {
              case "break":
                return <br key={t} />;
              case "code":
                return <code key={t}>{token.text}</code>;
              case "link":
                return (
                  <a key={t} href={token.href} target="_blank" rel="noopener noreferrer nofollow">
                    {token.text}
                  </a>
                );
              case "mention": {
                const mention = byHandle.get(token.handle);
                return mention ? (
                  <span key={t} className="mention" title={`@${mention.handle}`}>
                    @{mention.displayName}
                  </span>
                ) : (
                  <span key={t}>{token.text}</span>
                );
              }
              default:
                return <span key={t}>{token.text}</span>;
            }
          })}
        </p>
      ))}
    </div>
  );
}
