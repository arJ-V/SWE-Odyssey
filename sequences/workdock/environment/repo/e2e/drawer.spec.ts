import { expect } from "@playwright/test";
import { apiAs, focusPage, PEOPLE, test, unique } from "./fixtures";
import { BASE, openProject, signIn, toasts } from "./helpers";

test("a card opens the task drawer; Escape closes it", async ({ page, fresh }) => {
  const api = await apiAs(PEOPLE.member);
  const made = await fresh(api, unique("Drawer"), ["Draft the invite", "Send the invite"]);
  await signIn(page, PEOPLE.member);
  await openProject(page, "sandbox", made.key);
  await page.getByRole("tablist", { name: "Task view" }).getByRole("tab", { name: "Board" }).click();
  await page.getByRole("button", { name: "Open Draft the invite" }).click();
  const drawer = page.getByRole("complementary", { name: "Task details" });
  await expect(drawer.getByRole("heading", { name: "Draft the invite" })).toBeVisible();
  await expect(page).toHaveURL(new RegExp(`\\?task=${made.tasks[0].id}$`));
  await expect(drawer.getByRole("region", { name: "Discussion of Draft the invite" })).toBeVisible();
  await drawer.getByRole("heading", { name: "Draft the invite" }).click();
  await page.keyboard.press("Escape");
  await expect(drawer).toHaveCount(0);
  await expect(page).not.toHaveURL(/\?task=/);
  await api.dispose();
});

test("renaming in the drawer", async ({ page, fresh }) => {
  const api = await apiAs(PEOPLE.member);
  const made = await fresh(api, unique("Rename"), ["Old title"]);
  await signIn(page, PEOPLE.member);
  await page.goto(`${BASE}/w/sandbox/p/${made.key}?task=${made.tasks[0].id}`);
  const drawer = page.getByRole("complementary", { name: "Task details" });
  await drawer.getByRole("button", { name: "Rename task" }).click();
  await drawer.getByRole("textbox", { name: "Task title" }).fill("New title");
  await drawer.getByRole("button", { name: "Save title" }).click();
  await expect(toasts(page)).toContainText("Renamed to New title");
  await page.reload();
  await expect(drawer.getByRole("heading", { name: "New title" })).toBeVisible();
  await api.dispose();
});

test("a link to a task that is not in the project", async ({ page, fresh }) => {
  await signIn(page, PEOPLE.member);
  await page.goto(`${BASE}/w/sandbox/p/ONB?task=00000000-0000-0000-0000-000000000000`);
  await expect(page.getByRole("complementary", { name: "Task details" })).toContainText("This task is not in this project");
  await focusPage(page);
});
