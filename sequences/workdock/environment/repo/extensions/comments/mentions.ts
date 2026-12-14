// Who a comment mentions: the `@handle`s of its text (packages/shared/src/commentText.ts) matched to
// the workspace's members by the local part of their email. A handle nobody in the workspace has
// stays plain text: it is not an error, since people mention outsiders by name too.
import { AppError, handleOf, MAX_MENTIONS, mentionHandles, type CommandCtx, type MentionInput } from "@workdock/shared";

/** The members `body` mentions, in the order the text first names them. */
export async function resolveMentions(ctx: CommandCtx, body: string): Promise<MentionInput[]> {
  const handles = mentionHandles(body);
  if (handles.length === 0) return [];
  if (handles.length > MAX_MENTIONS) {
    throw new AppError("invalid", 400, { field: "body", reason: "too_many_mentions", max: MAX_MENTIONS });
  }
  const byHandle = new Map<string, string>();
  for (const member of await ctx.data.members.list()) {
    const handle = handleOf(member.email);
    // Two members with the same local part (dev.ana@a.test, dev.ana@b.test): the handle is theirs
    // to share, so neither is picked.
    byHandle.set(handle, byHandle.has(handle) ? "" : member.userId);
  }
  const out: MentionInput[] = [];
  for (const handle of handles) {
    const userId = byHandle.get(handle);
    if (userId) out.push({ userId, handle });
  }
  return out;
}
