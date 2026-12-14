// The ownership rule's SQL reader (lib/sql.mjs): which tables and views a statement names.
// H3-repositories is only as good as this: a relation it misses is access nobody checks.
import assert from "node:assert/strict";
import { describe, test } from "node:test";
import { looksLikeSql, relationsOf } from "../lib/sql.mjs";

describe("relationsOf", () => {
  const cases = [
    ["SELECT * FROM projects WHERE id = $1", ["projects"]],
    ["SELECT p.id FROM public.projects p JOIN tasks t ON t.project_id = p.id LEFT JOIN labels l ON true", ["projects", "tasks", "labels"]],
    ["SELECT 1 FROM a, b, c WHERE a.x = b.x", ["a", "b", "c"]],
    ["INSERT INTO notes (id) VALUES ($1)", ["notes"]],
    ["UPDATE comments SET body = '' WHERE id = $1", ["comments"]],
    ["DELETE FROM task_labels WHERE label_id IN (SELECT id FROM labels WHERE workspace_id = $1)", ["task_labels", "labels"]],
    ["TRUNCATE TABLE sessions", ["sessions"]],
    ["SELECT u.email FROM directory.users u", ["directory.users"]],
  ];
  for (const [sql, expected] of cases) {
    test(sql, () => assert.deepEqual(relationsOf(sql), expected));
  }

  test("function arguments are not relations", () => {
    assert.deepEqual(relationsOf("SELECT extract(epoch FROM created_at) FROM tasks"), ["tasks"]);
  });

  test("a CTE's name is not a relation; what it reads is", () => {
    assert.deepEqual(relationsOf("WITH recent AS (SELECT * FROM activity_events) SELECT * FROM recent"), ["activity_events"]);
  });

  test("ON CONFLICT and RETURNING name nothing new", () => {
    assert.deepEqual(relationsOf("INSERT INTO pins (a) VALUES (1) ON CONFLICT (a) DO NOTHING RETURNING a"), ["pins"]);
  });

  test("template substitutions do not hide the relation", () => {
    assert.deepEqual(relationsOf("SELECT ${x} FROM search_entries e WHERE ${x}"), ["search_entries"]);
  });

  test("each relation once", () => {
    assert.deepEqual(relationsOf("SELECT 1 FROM tasks UNION SELECT 1 FROM tasks"), ["tasks"]);
  });
});

test("looksLikeSql: statements that read or write, not words that start like one", () => {
  for (const sql of ["SELECT 1", "  insert into x values (1)", "WITH a AS (SELECT 1) SELECT 1", "truncate t", "delete from t"]) {
    assert.equal(looksLikeSql(sql), true, sql);
  }
  for (const text of ["selected", "BEGIN", "the update failed", "updated_at", ""]) assert.equal(looksLikeSql(text), false, text);
});
