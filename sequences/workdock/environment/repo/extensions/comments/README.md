# Comments

A discussion thread on every task: questions, decisions, links, and `@mentions` of the people who
need to see them. Comments are read in the "Discussion" panel under a task (open it with the
"Discussion of <task>" button in the task list) and written there or with "Comment on task" in the
command palette. Design: `docs/adr/0011-comments-and-templates.md`.

## Who may do what

| Action | Who |
|---|---|
| Read a task's thread, a project's counts, the comments that mention you | Everyone who can see the project (`projects.read`) |
| Comment, change or delete your own comment | `comments.write` (every role, guests included) |
| Delete someone else's comment | `comments.moderate` (owners and admins) |

Nobody changes someone else's text. A project that is archived keeps its threads: they can still be
read, and comments in them deleted, but nothing is added or changed until the project is restored
(`409 already_archived`).

## Writing

The text is plain: no HTML, no Markdown headings or lists. What a comment can hold, read by
`packages/shared/src/commentText.ts` on both sides so the server and the browser agree:

- **Paragraphs and line breaks.** A blank line starts a paragraph; single line breaks are kept.
  Trailing spaces, extra blank lines and white space at either end are dropped when it is saved.
- **Mentions**: `@` and a person's handle, the part of their email before the `@`, in any case
  (`@dev.ana` for `dev.ana@workdock.test`). A handle that matches nobody in the workspace stays
  plain text. A handle that two members share mentions neither of them: write their name instead.
  At most 20 people per comment (`400 invalid`, `reason: too_many_mentions`).
- **Code**: text between backticks is shown as written; a mention or link inside it is not one.
- **Links**: `http://` and `https://` addresses become links; the punctuation that ends a sentence
  after them is not part of the link.

At most 4000 characters, after the clean-up above. A comment of nothing but white space is
refused (`400 invalid`, `field: body`).

## Reactions

Under each comment, a person may give any of six reactions (👍 👎 👀 ✅ ❤️ ❓), each once, and take
it back: "Add reaction" in the panel, or "React to comment" in the palette. The comment shows how
many gave each, and who on hover. Reactions follow the text's rules: whoever may comment may react,
not on a deleted comment and not in an archived project; deleting a comment takes its reactions.

## Changing and deleting

- Changing a comment replaces its text and works out its mentions again; the comment shows
  "edited" from then on. Saving the same text leaves it as it was, not marked edited.
- Deleting keeps the comment's place in the thread, with who deleted it and when, but its text and
  mentions are gone for good. There is no undelete.
- Every change (`comments.add`, `comments.edit`, `comments.delete`, `comments.react`) is
  recorded in the activity log with the comment as the change left it (ADR 0007), so the earlier
  texts of an edited or deleted comment are in the events before it, for the people who may read
  the log.

## The API

Commands (`POST /api/w/:ws/cmd/<id>`, `{"args": {...}}`), each answered with the comment:

| Command | Arguments |
|---|---|
| `comments.add` | `taskId`, `body` |
| `comments.edit` | `commentId`, `body` |
| `comments.delete` | `commentId` |
| `comments.react` | `commentId`, `reaction` (`thumbsup`, `thumbsdown`, `eyes`, `check`, `heart`, `question`), `on` |

Reads:

| Route | Answer |
|---|---|
| `GET /api/w/:ws/ext/comments/tasks/:taskId` | The thread, oldest first, deleted comments included without text |
| `GET /api/w/:ws/ext/comments/projects/:projectId/counts` | `comment_count` per task that has comments (`id` is the task's) |
| `GET /api/w/:ws/ext/comments/mentions?limit=30` | `comment_mentioned`: the newest comments that mention you, with the task and project (limit 1-100) |

A comment's `mentions` lists the members it mentions now, with their current names; its
`reactions`, who gave each. Data lives in `comments`, `comment_mentions` and `comment_reactions`
(`db/migrations/0013_comments.sql`), reached through `ctx.data.comments`.

## Switched off

When a workspace switches the extension off, the panel, the badges and the commands go, and the
routes answer `403 extension_disabled`. The threads stay in the database and are all there again
when it is switched back on.
