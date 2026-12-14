// The digest's mail (docs/adr/0012-notifications.md): RFC 5322 text appended to an mbox sink. Mail
// readers and the environment's mailer parse what is written here, so the format is tested exactly.
import assert from "node:assert/strict";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, test } from "node:test";
import { digestText } from "./digest.js";
import { appendToSink, encodeHeader, mailDate, mailbox, mboxEntry, renderMessage, type MailMessage } from "./mail.js";

const message: MailMessage = {
  from: '"Workdock" <digest@workdock.test>',
  to: { name: "Dev Member", address: "dev.member@workdock.test" },
  subject: "2 updates in Sandbox",
  date: new Date("2026-09-08T07:00:00Z"),
  messageId: "digest.1@workdock",
  headers: { "X-Workdock-Workspace": "sandbox" },
  text: "Hello,\r\n\r\nFrom the board: two things.\nFrom here on, fine.\n\n\n",
};

describe("headers", () => {
  test("ASCII stays as it is; anything else is an encoded word", () => {
    assert.equal(encodeHeader("Plain subject"), "Plain subject");
    assert.equal(encodeHeader("Café"), `=?UTF-8?B?${Buffer.from("Café").toString("base64")}?=`);
  });

  test("mailboxes quote the name, escape quotes, encode non-ASCII, drop an empty name", () => {
    assert.equal(mailbox("Dev Member", "a@b.test"), '"Dev Member" <a@b.test>');
    assert.equal(mailbox('Dev "D" Member', "a@b.test"), '"Dev \\"D\\" Member" <a@b.test>');
    assert.match(mailbox("Zoë", "a@b.test"), /^=\?UTF-8\?B\?.+\?= <a@b\.test>$/);
    assert.equal(mailbox("", "a@b.test"), "a@b.test");
  });

  test("dates are RFC 5322 in UTC", () => {
    assert.equal(mailDate(new Date("2026-09-08T07:00:00Z")), "Tue, 08 Sep 2026 07:00:00 +0000");
    assert.equal(mailDate(new Date("2026-01-01T23:59:59.900Z")), "Thu, 01 Jan 2026 23:59:59 +0000");
  });
});

describe("renderMessage", () => {
  const text = renderMessage(message);
  const [head, body] = [text.slice(0, text.indexOf("\n\n")), text.slice(text.indexOf("\n\n") + 2)];

  test("the headers, in order, extra ones last", () => {
    assert.deepEqual(head.split("\n").map((line) => line.split(":")[0]), [
      "From", "To", "Subject", "Date", "Message-ID", "MIME-Version", "Content-Type", "Content-Transfer-Encoding",
      "X-Workdock-Workspace",
    ]);
    assert.ok(head.includes("Message-ID: <digest.1@workdock>"));
    assert.ok(head.includes("Content-Type: text/plain; charset=utf-8"));
  });

  test("LF line ends and exactly one final newline", () => {
    assert.ok(!text.includes("\r"));
    assert.equal(body, "Hello,\n\nFrom the board: two things.\nFrom here on, fine.\n");
  });
});

describe("mbox", () => {
  test("a From_ line in asctime form, body lines that start with From quoted, a blank line after", () => {
    const entry = mboxEntry(message, "digest@workdock");
    const lines = entry.split("\n");
    assert.equal(lines[0], "From digest@workdock Tue Sep  8 07:00:00 2026");
    assert.ok(lines.includes(">From the board: two things."));
    assert.ok(lines.includes(">From here on, fine."));
    assert.equal(lines.filter((line) => line.startsWith("From ")).length, 1);
    assert.ok(entry.endsWith("\n\n"));
  });

  test("already quoted lines get one more >", () => {
    const entry = mboxEntry({ ...message, text: ">From an old quote" }, "x@y");
    assert.ok(entry.includes("\n>>From an old quote\n"));
  });

  test("the sink is appended to, its directory made", () => {
    const dir = mkdtempSync(join(tmpdir(), "wd-mail-"));
    try {
      const sink = join(dir, "nested", "digests.mbox");
      appendToSink(sink, [mboxEntry(message, "a@b")]);
      appendToSink(sink, []);
      appendToSink(sink, [mboxEntry(message, "a@b")]);
      const written = readFileSync(sink, "utf8");
      assert.equal(written.split("\n").filter((line) => line.startsWith("From a@b ")).length, 2);
    } finally {
      rmSync(dir, { recursive: true, force: true });
    }
  });
});

describe("the digest's text", () => {
  const workspace = { type: "workspace" as const, id: "00000000-0000-4000-8000-000000000001", slug: "sandbox", name: "Sandbox" };
  const base = {
    type: "notification" as const,
    actorId: null,
    actorName: "Dev Admin",
    action: "comments.add",
    entity: "comment",
    entityId: "c-1",
    projectId: "p-1",
    taskId: "t-1",
    readAt: null,
    mailed: false,
    roleBefore: null,
    roleAfter: null,
  };
  const items = [
    { ...base, id: "3", kind: "mention" as const, title: "Fix the footer", excerpt: "can you look?", projectKey: "SITE",
      createdAt: "2026-09-07T16:05:00.000Z" },
    { ...base, id: "2", kind: "assigned" as const, title: "Ship it", excerpt: "", projectKey: "SITE", taskId: "t-2",
      createdAt: "2026-09-07T15:00:00.000Z" },
  ];

  test("greets, counts, groups by project, quotes, links into the app and to the settings", () => {
    const text = digestText({ workspace, name: "Dev Member", items: items as never, baseUrl: "https://app.workdock.test/" });
    const lines = text.split("\n");
    assert.equal(lines[0], "Hello Dev Member,");
    assert.equal(lines[2], "2 things happened in Sandbox that you have not seen in Workdock yet.");
    assert.ok(lines.includes("SITE"));
    assert.ok(lines.includes("  - Dev Admin mentioned you on “Fix the footer” (2026-09-07 16:05 UTC)"));
    assert.ok(lines.includes("      “can you look?”"));
    assert.ok(lines.includes("      https://app.workdock.test/w/sandbox/p/SITE?task=t-1"));
    assert.ok(lines.includes("  - Dev Admin assigned you “Ship it” (2026-09-07 15:00 UTC)"));
    assert.ok(text.includes("Your Inbox: https://app.workdock.test/w/sandbox/inbox"));
    assert.ok(text.endsWith("https://app.workdock.test/w/sandbox/inbox?settings"));
  });

  test("one thing reads as one thing", () => {
    const text = digestText({ workspace, name: "Dev Member", items: [items[0]] as never, baseUrl: "http://x" });
    assert.ok(text.includes("One thing happened in Sandbox"));
  });
});
