import { expect } from "@playwright/test";
import { apiAs, command, PEOPLE, test, unique } from "./fixtures";
import { BASE, openProject, palette, signIn, toasts } from "./helpers";

test("an admin archives a project from the palette and restores it", async ({ page, fresh }) => {
  const api = await apiAs(PEOPLE.member);
  const name = unique("Archive me");
  const made = await fresh(api, name, ["Only task"]);
  await command(api, "core.task.create", { projectId: made.id, title: "Second task" });
  for (const task of (await (await api.get(`/api/w/sandbox/projects/${made.id}/tasks`)).json()) as { id: string }[]) {
    expect((await api.patch(`/api/w/sandbox/tasks/${task.id}`, { data: { state: "done" } })).status()).toBe(200);
  }
  await signIn(page, PEOPLE.admin);
  await openProject(page, "sandbox", made.key);
  await page.keyboard.press("Control+K");
  await palette(page).getByRole("option", { name: "Archive project", exact: true }).click();
  await expect(toasts(page)).toContainText(`Archived ${name}`);
  await page.reload();
  await expect(page.getByLabel("Project status")).toHaveText("Archived");
  await page.goto(`${BASE}/w/sandbox/projects`);
  await page.getByRole("tablist", { name: "Project status" }).getByRole("tab", { name: "Archived" }).click();
  await expect(page.getByRole("list", { name: "Projects" }).getByRole("link", { name })).toBeVisible();

  await openProject(page, "sandbox", made.key);
  await page.keyboard.press("Control+K");
  await palette(page).getByRole("option", { name: "Restore project", exact: true }).click();
  await expect(toasts(page)).toContainText(`Restored ${name}`);
  await page.reload();
  await expect(page.getByLabel("Project status")).toHaveText("Active");
  await api.dispose();
});

test("archiving an archived project is refused", async ({ fresh }) => {
  const api = await apiAs(PEOPLE.admin);
  const made = await fresh(api, unique("Twice"), ["Done already"]);
  await api.patch(`/api/w/sandbox/tasks/${made.tasks[0].id}`, { data: { state: "done" } });
  await command(api, "core.project.archive", { projectId: made.id });
  const again = await api.post("/api/w/sandbox/cmd/core.project.archive", { data: { args: { projectId: made.id } } });
  expect(again.status()).toBe(409);
  expect((await again.json()).error).toBe("already_archived");
  await api.dispose();
});
