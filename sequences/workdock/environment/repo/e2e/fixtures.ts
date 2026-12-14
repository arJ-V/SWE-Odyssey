// What the e2e specs make for themselves on the sandbox (docs/runbooks/testing.md, "Browser tests").
// The sandbox is shared and kept between runs, so a spec that changes something works on things it
// made: a project from a template of its own, named and keyed uniquely, through the API as a
// developer would call it. Nothing here touches the database directly.
import { test as base, expect, request, type APIRequestContext, type Page } from "@playwright/test";
import { BASE } from "./helpers";

export const WS = "sandbox";
export const PEOPLE = {
  owner: "dev.owner@workdock.test",
  admin: "dev.admin@workdock.test",
  member: "dev.member@workdock.test",
  member2: "dev.member2@workdock.test",
  guest: "dev.guest@workdock.test",
} as const;

/** A name no earlier run used. */
export function unique(prefix: string): string {
  return `${prefix} ${Date.now().toString(36)}${Math.floor(Math.random() * 1296).toString(36)}`;
}

/** A project key no earlier run used: a letter, then nine letters or digits at most. */
export function uniqueKey(): string {
  return `E${Date.now().toString(36).toUpperCase().slice(-6)}${Math.floor(Math.random() * 36).toString(36).toUpperCase()}`;
}

/** An API client signed in as `email` (the same session cookie the app uses). */
export async function apiAs(email: string): Promise<APIRequestContext> {
  const api = await request.newContext({ baseURL: BASE });
  const response = await api.post("/api/session", { data: { email } });
  expect(response.status(), `sign-in of ${email}`).toBe(201);
  return api;
}

/** Runs a command through the API; fails the test with the answer when it is refused. */
export async function command<T = Record<string, unknown>>(api: APIRequestContext, id: string, args: unknown): Promise<T> {
  const response = await api.post(`/api/w/${WS}/cmd/${id}`, { data: { args } });
  expect(response.status(), `${id}: ${await response.text()}`).toBe(200);
  return (await response.json()) as T;
}

export interface Made {
  id: string;
  key: string;
  name: string;
  tasks: { id: string; title: string }[];
}

/**
 * A new active project with these open tasks, made the way people make one: from a template (saved,
 * used once, deleted again). The first task is assigned to the person `api` is signed in as.
 */
export async function freshProject(api: APIRequestContext, name: string, titles: string[]): Promise<Made> {
  const template = await command<{ id: string }>(api, "templates.save", {
    name: unique("e2e template"),
    tasks: titles.map((title, i) => ({ title, labels: [], assignToRunner: i === 0 })),
  });
  const project = await command<{ id: string; key: string; name: string }>(api, "templates.apply", {
    templateId: template.id,
    key: uniqueKey(),
    name,
  });
  await command(api, "templates.delete", { templateId: template.id });
  const tasks = (await (await api.get(`/api/w/${WS}/projects/${project.id}/tasks`)).json()) as { id: string; title: string }[];
  return { ...project, tasks: tasks.map(({ id, title }) => ({ id, title })) };
}

/** Accepts the confirmation dialogs a page asks (archive, revoke, delete). */
export function acceptDialogs(page: Page): void {
  page.on("dialog", (dialog) => void dialog.accept());
}

/** A click somewhere that is not a field, so shortcuts are heard. */
export async function focusPage(page: Page): Promise<void> {
  await page.locator("body").click({ position: { x: 5, y: 300 } });
}

/**
 * The specs' `test`: Playwright's, with `fresh(api, name, titles)`, a freshProject that is archived
 * again (by an admin) when the test is over, so the sandbox's sidebar does not fill up with them.
 */
export const test = base.extend<{ fresh: (api: APIRequestContext, name: string, titles: string[]) => Promise<Made> }>({
  // eslint-disable-next-line no-empty-pattern
  fresh: async ({}, use) => {
    const made: Made[] = [];
    await use(async (api, name, titles) => {
      const project = await freshProject(api, name, titles);
      made.push(project);
      return project;
    });
    if (made.length === 0) return;
    const admin = await apiAs(PEOPLE.admin);
    for (const project of made) {
      // Already archived by the test, or refused by the workspace's setting: either way, left as it is.
      await admin.post(`/api/w/${WS}/cmd/core.project.archive`, { data: { args: { projectId: project.id } } });
    }
    await admin.dispose();
  },
});
