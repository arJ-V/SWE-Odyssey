// Comment text: the server stores mentions with these functions and the client highlights them
// with the same ones (docs/adr/0011-comments-and-templates.md). A change here changes who is
// notified about a comment, so the cases below are the ones people write.
import assert from "node:assert/strict";
import { describe, test } from "node:test";
import {
  MAX_MENTIONS,
  REACTION_LABELS,
  commentExcerpt,
  commentParagraphs,
  handleAt,
  handleOf,
  isHandle,
  mentionHandles,
  normalizeCommentBody,
} from "./commentText.js";
import { COMMENT_REACTIONS } from "./schemas/comment.js";

describe("handles", () => {
  test("a handle is the email's local part, lower case", () => {
    assert.equal(handleOf("Dev.Ana@workdock.test"), "dev.ana");
    assert.equal(handleOf("plain"), "plain");
    assert.equal(handleOf("a@b@c.test"), "a@b");
  });

  test("handles start and end with a letter or digit", () => {
    for (const ok of ["a", "dev.ana", "x_y-z", "a1", "A.B"]) assert.equal(isHandle(ok), true, ok);
    for (const bad of ["", ".a", "a.", "-a", "a b", "a@b", "x".repeat(65)]) assert.equal(isHandle(bad), false, bad);
  });
});

describe("normalizeCommentBody", () => {
  test("line endings, trailing spaces and blank runs", () => {
    assert.equal(normalizeCommentBody("one  \r\ntwo\t\r\n\r\n\r\n\r\nthree\n\n"), "one\ntwo\n\nthree");
  });

  test("leading blank lines and surrounding space go", () => {
    assert.equal(normalizeCommentBody("\n\n  hello \n"), "hello");
    assert.equal(normalizeCommentBody(" \n \n "), "");
  });

  test("is idempotent", () => {
    const once = normalizeCommentBody("a \r\n\r\n\r\nb\n");
    assert.equal(normalizeCommentBody(once), once);
  });
});

describe("mentions", () => {
  test("in order, each once, lower case", () => {
    assert.deepEqual(mentionHandles("@Bea and @ana, then @bea again"), ["bea", "ana"]);
  });

  test("an email address is not a mention", () => {
    assert.deepEqual(mentionHandles("write to ana@example.com or @ana"), ["ana"]);
  });

  test("nothing inside a code span is a mention", () => {
    assert.deepEqual(mentionHandles("run `notify @ops` then ask @dev.ana"), ["dev.ana"]);
  });

  test("a mention may end a sentence; the full stop is not part of it", () => {
    assert.deepEqual(mentionHandles("Thanks @dev.ana."), ["dev.ana"]);
    assert.deepEqual(mentionHandles("(cc @lee)"), ["lee"]);
  });

  test("a handle followed by more handle characters is not cut short", () => {
    assert.deepEqual(mentionHandles("@a-b-c"), ["a-b-c"]);
    assert.deepEqual(mentionHandles("@ab@cd"), []);
  });

  test("a mention inside a link is part of the link", () => {
    assert.deepEqual(mentionHandles("see https://example.test/@ana/posts"), []);
  });

  test("the limit is a number the composer and the server share", () => {
    assert.equal(MAX_MENTIONS, 20);
  });
});

describe("paragraphs and tokens", () => {
  test("blank lines split paragraphs, single breaks stay as breaks", () => {
    const paragraphs = commentParagraphs("one\ntwo\n\nthree");
    assert.equal(paragraphs.length, 2);
    assert.deepEqual(paragraphs[0].tokens, [{ kind: "text", text: "one" }, { kind: "break" }, { kind: "text", text: "two" }]);
    assert.deepEqual(paragraphs[1].tokens, [{ kind: "text", text: "three" }]);
  });

  test("links lose the punctuation that ends the sentence, keep parentheses they opened", () => {
    const [p] = commentParagraphs("Docs: https://example.test/a_(b)). Also http://x.test/y?z=1,");
    const links = p.tokens.filter((t) => t.kind === "link").map((t) => (t.kind === "link" ? t.href : ""));
    assert.deepEqual(links, ["https://example.test/a_(b)", "http://x.test/y?z=1"]);
  });

  test("code spans are shown as written; an empty pair is text", () => {
    const [p] = commentParagraphs("use `a && b` or ``");
    assert.deepEqual(p.tokens, [
      { kind: "text", text: "use " },
      { kind: "code", text: "a && b" },
      { kind: "text", text: " or ``" },
    ]);
  });

  test("an unclosed backtick is text", () => {
    const [p] = commentParagraphs("half `open @ana");
    assert.deepEqual(p.tokens.map((t) => t.kind), ["text", "mention"]);
  });

  test("neighbouring text is joined into one token", () => {
    const [p] = commentParagraphs("a ana@example.com b");
    assert.deepEqual(p.tokens, [{ kind: "text", text: "a ana@example.com b" }]);
  });

  test("an empty body has no paragraphs", () => {
    assert.deepEqual(commentParagraphs("   \n\n "), []);
  });
});

describe("commentExcerpt", () => {
  test("one line, code kept in backticks", () => {
    assert.equal(commentExcerpt("first\nsecond\n\n`third`"), "first second `third`");
  });

  test("cut with an ellipsis within the limit", () => {
    const excerpt = commentExcerpt("word ".repeat(100), 20);
    assert.ok(excerpt.length <= 20);
    assert.ok(excerpt.endsWith("…"));
    assert.equal(commentExcerpt("short", 20), "short");
  });
});

describe("handleAt (the composer's suggestions)", () => {
  test("the handle being typed after an @", () => {
    assert.deepEqual(handleAt("hello @De", 9), { start: 6, prefix: "de" });
    assert.deepEqual(handleAt("@", 1), { start: 0, prefix: "" });
  });

  test("not after a word character, not after a space, not in code", () => {
    assert.equal(handleAt("ana@ex", 6), null);
    assert.equal(handleAt("@ana and", 8), null);
    assert.equal(handleAt("`code @an", 9), null);
    assert.deepEqual(handleAt("`code` @an", 10), { start: 7, prefix: "an" });
  });

  test("only up to the caret", () => {
    assert.deepEqual(handleAt("@anabel", 4), { start: 0, prefix: "ana" });
  });
});

test("every reaction has a symbol and a name", () => {
  for (const reaction of COMMENT_REACTIONS) {
    const label = REACTION_LABELS[reaction];
    assert.ok(label.symbol && label.name, reaction);
  }
  assert.deepEqual(Object.keys(REACTION_LABELS).sort(), [...COMMENT_REACTIONS].sort());
});
