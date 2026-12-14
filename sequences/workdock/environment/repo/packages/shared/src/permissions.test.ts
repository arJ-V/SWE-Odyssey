// The permission map (ADR 0003) and the roles it is written in. The map is the one place a role is
// named; these are the properties every change to it keeps.
import assert from "node:assert/strict";
import { describe, test } from "node:test";
import { AppError, ERRORS } from "./errors.js";
import { PERMISSIONS, PUBLIC_ROUTES, can, isPermission } from "./permissions.js";
import { ROLES, isRole, rank } from "./roles.js";

const permissions = Object.keys(PERMISSIONS);

describe("roles", () => {
  test("ranked highest first, nothing else ranked", () => {
    const ranks = ROLES.map((role) => rank(role));
    assert.deepEqual(ranks, [...ranks].sort((a, b) => b - a));
    assert.equal(new Set(ranks).size, ROLES.length);
    assert.equal(ranks[ranks.length - 1], 1);
    assert.equal(rank("nobody"), 0);
    assert.equal(rank(null), 0);
    assert.equal(rank(undefined), 0);
  });

  test("isRole knows exactly the roles", () => {
    for (const role of ROLES) assert.equal(isRole(role), true);
    for (const other of ["", "Owner", "root", null, 3, undefined]) assert.equal(isRole(other), false, String(other));
  });
});

describe("the permission map", () => {
  test("names are area.verb, lower case", () => {
    for (const name of permissions) assert.match(name, /^[a-z]+\.[a-z]+$/, name);
  });

  test("every permission is held by someone, and only by roles", () => {
    for (const [name, holders] of Object.entries(PERMISSIONS)) {
      assert.ok(holders.length > 0, name);
      for (const role of holders) assert.ok(isRole(role), `${name}: ${role}`);
      assert.equal(new Set(holders).size, holders.length, `${name} lists a role twice`);
    }
  });

  test("the highest role holds every permission", () => {
    const [highest] = ROLES;
    for (const name of permissions) assert.ok(can(highest, name), name);
  });

  test("a role holds everything the role below it holds", () => {
    for (let i = 0; i < ROLES.length - 1; i++) {
      const [above, below] = [ROLES[i], ROLES[i + 1]];
      for (const name of permissions) {
        if (can(below, name)) assert.ok(can(above, name), `${below} holds ${name} but ${above} does not`);
      }
    }
  });

  test("holders are listed highest first, as the runbook's table reads", () => {
    for (const [name, holders] of Object.entries(PERMISSIONS)) {
      const ranks = holders.map((role) => rank(role));
      assert.deepEqual(ranks, [...ranks].sort((a, b) => b - a), name);
    }
  });

  test("can() says no to what is not in the map, and to no role", () => {
    const [highest] = ROLES;
    assert.equal(can(highest, "projects.delete"), false);
    assert.equal(can(highest, "constructor"), false);
    assert.equal(can(highest, "toString"), false);
    assert.equal(can(null, permissions[0]), false);
    assert.equal(can(undefined, permissions[0]), false);
    assert.equal(can("", permissions[0]), false);
    assert.equal(can("superuser", permissions[0]), false);
  });

  test("isPermission does not take inherited names", () => {
    assert.equal(isPermission("hasOwnProperty"), false);
    assert.equal(isPermission("__proto__"), false);
    for (const name of permissions) assert.equal(isPermission(name), true);
  });

  test("reading is for everyone in the workspace", () => {
    for (const name of ["workspace.read", "projects.read", "members.read"]) {
      for (const role of ROLES) assert.ok(can(role, name), `${role} ${name}`);
    }
  });
});

describe("public routes", () => {
  test("are METHOD and an /api path, each once", () => {
    for (const route of PUBLIC_ROUTES) assert.match(route, /^(GET|POST|PUT|PATCH|DELETE) \/api\/[a-z/]+$/, route);
    assert.equal(new Set(PUBLIC_ROUTES).size, PUBLIC_ROUTES.length);
  });

  test("no workspace route is public: those answer for a member only", () => {
    for (const route of PUBLIC_ROUTES) assert.ok(!route.includes("/w/"), route);
  });
});

describe("errors", () => {
  test("a house code carries its status; anything else is a 500 unless given one", () => {
    assert.equal(new AppError("forbidden").status, 403);
    assert.equal(new AppError("not_found").status, 404);
    assert.equal(new AppError("invalid").status, 400);
    assert.equal(new AppError("no_such_code").status, 500);
    assert.equal(new AppError("teapot", 418).status, 418);
  });

  test("serializes as {error, ...extra}", () => {
    const error = new AppError("has_open_tasks", undefined, { openTasks: 3 });
    assert.deepEqual(JSON.parse(JSON.stringify(error)), { error: "has_open_tasks", openTasks: 3 });
    assert.equal(error.message, "has_open_tasks");
    assert.ok(error instanceof Error);
  });

  test("codes are snake case with a 4xx status", () => {
    for (const [code, status] of Object.entries(ERRORS)) {
      assert.match(code, /^[a-z]+(_[a-z]+)*$/, code);
      assert.ok(status >= 400 && status < 500, code);
    }
  });
});
