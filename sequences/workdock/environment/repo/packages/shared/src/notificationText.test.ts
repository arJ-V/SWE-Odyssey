// How a notification reads (docs/adr/0012-notifications.md): the Inbox and the digest email use the
// same sentences, so these are what both say.
import assert from "node:assert/strict";
import { describe, test } from "node:test";
import {
  NOTIFICATION_KIND_LABELS,
  digestGroups,
  digestSubject,
  notificationPath,
  notificationSentence,
} from "./notificationText.js";
import { ROLES } from "./roles.js";
import { NOTIFICATION_KINDS, type NotificationKind } from "./schemas/notification.js";

const [, higher, lower] = ROLES;

function about(kind: NotificationKind, extra: Partial<Parameters<typeof notificationSentence>[0]> = {}) {
  return {
    kind,
    actorName: "Dev Admin",
    title: "Fix the login page",
    excerpt: "",
    projectKey: "WEB",
    roleBefore: null,
    roleAfter: null,
    ...extra,
  };
}

describe("notificationSentence", () => {
  test("each kind", () => {
    assert.equal(notificationSentence(about("mention")), "Dev Admin mentioned you on “Fix the login page” (WEB)");
    assert.equal(notificationSentence(about("assigned")), "Dev Admin assigned you “Fix the login page” (WEB)");
    assert.equal(
      notificationSentence(about("comment")),
      "Dev Admin commented on “Fix the login page”, which is assigned to you (WEB)",
    );
    assert.equal(
      notificationSentence(about("project_archived", { title: "Website" })),
      "Dev Admin archived “Website”, which you watch (WEB)",
    );
    assert.equal(
      notificationSentence(about("project_restored", { title: "Website" })),
      "Dev Admin restored “Website”, which you watch (WEB)",
    );
  });

  test("a role change names both roles, and no project", () => {
    const n = about("role_changed", { projectKey: null, roleBefore: higher, roleAfter: lower });
    assert.equal(notificationSentence(n), `Dev Admin changed your role to ${lower} (it was ${higher})`);
    assert.equal(notificationSentence({ ...n, roleBefore: null }), `Dev Admin changed your role to ${lower}`);
  });

  test("a change with no person behind it is Workdock's", () => {
    assert.match(notificationSentence(about("assigned", { actorName: null })), /^Workdock assigned you/);
  });

  test("no project key, no parentheses", () => {
    assert.equal(notificationSentence(about("assigned", { projectKey: null })), "Dev Admin assigned you “Fix the login page”");
  });
});

describe("notificationPath", () => {
  test("a task opens in its project; a project is its page; a role change is the members page", () => {
    assert.equal(notificationPath("sandbox", { kind: "mention", projectKey: "WEB", taskId: "t-1" }), "/w/sandbox/p/WEB?task=t-1");
    assert.equal(notificationPath("sandbox", { kind: "project_archived", projectKey: "WEB", taskId: null }), "/w/sandbox/p/WEB");
    assert.equal(notificationPath("sandbox", { kind: "role_changed", projectKey: null, taskId: null }), "/w/sandbox/members");
  });

  test("parts are encoded", () => {
    assert.equal(notificationPath("a b", { kind: "assigned", projectKey: "K1", taskId: "x/y" }), "/w/a%20b/p/K1?task=x%2Fy");
  });
});

describe("digests", () => {
  test("grouped by project in order of first appearance, the workspace's own last", () => {
    const list = [
      { id: 1, projectKey: "B" },
      { id: 2, projectKey: null },
      { id: 3, projectKey: "A" },
      { id: 4, projectKey: "B" },
    ];
    assert.deepEqual(digestGroups(list), [
      { projectKey: "B", items: [list[0], list[3]] },
      { projectKey: "A", items: [list[2]] },
      { projectKey: null, items: [list[1]] },
    ]);
    assert.deepEqual(digestGroups([]), []);
  });

  test("the subject counts updates", () => {
    assert.equal(digestSubject(1, "Sandbox"), "1 update in Sandbox");
    assert.equal(digestSubject(4, "Sandbox"), "4 updates in Sandbox");
  });
});

test("every kind is labelled for the Inbox filter and the preferences", () => {
  assert.deepEqual(Object.keys(NOTIFICATION_KIND_LABELS).sort(), [...NOTIFICATION_KINDS].sort());
});
