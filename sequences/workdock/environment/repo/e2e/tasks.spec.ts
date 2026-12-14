import { expect } from "@playwright/test";
import { apiAs, PEOPLE, test, unique } from "./fixtures";
import { BASE, openProject, signIn, tasks } from "./helpers";

test("a project's tasks, ticked done and kept done", async ({ page, fresh }) => {
  const api = await apiAs(PEOPLE.member);
  const made = await fresh(api, unique("Tick"), ["Book the room", "Print the agenda"]);
  await signIn(page, PEOPLE.member);
  await openProject(page, "sandbox", made.key);
  await page.getByRole("tablist", { name: "Task view" }).getByRole("tab", { name: "List" }).click();
  const list = tasks(page).first();
  await expect(list.getByRole("checkbox", { name: "Done: Print the agenda" })).not.toBeChecked();
  const saved = page.waitForResponse((r) => r.request().method() === "PATCH" && r.url().endsWith(`/tasks/${made.tasks[1].id}`));
  await list.getByRole("checkbox", { name: "Done: Print the agenda" }).click();
  expect((await saved).status()).toBe(200);
  await page.reload();
  await page.getByRole("tablist", { name: "Task view" }).getByRole("tab", { name: "List" }).click();
  await expect(tasks(page).first().getByRole("checkbox", { name: "Done: Print the agenda" })).toBeChecked();
  await expect(page.getByLabel("Open tasks")).toHaveText("1 open");
  await api.dispose();
});

test("my tasks: what is assigned to me, here and on My tasks", async ({ page, fresh }) => {
  const api = await apiAs(PEOPLE.member);
  const title = unique("Mine");
  const made = await fresh(api, unique("Assigned"), [title, "Not mine"]);
  await signIn(page, PEOPLE.member);
  await openProject(page, "sandbox", made.key);
  await expect(page.getByRole("complementary", { name: "Assigned to me" })).toContainText(title);
  await page.goto(`${BASE}/w/sandbox/my`);
  await expect(page.getByRole("list", { name: "Tasks" }).first()).toContainText(title);
  await expect(page.getByRole("list", { name: "Tasks" }).first()).not.toContainText("Not mine");
  await api.dispose();
});
