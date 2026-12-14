import { expect } from "@playwright/test";
import { apiAs, command, PEOPLE, test, unique } from "./fixtures";
import { BASE, signIn } from "./helpers";

test("a rename shows on the Activity page, with its details", async ({ page, fresh }) => {
  const api = await apiAs(PEOPLE.admin);
  const made = await fresh(api, unique("Logged"), ["Anything"]);
  const renamed = unique("Logged and renamed");
  await command(api, "core.project.rename", { projectId: made.id, name: renamed });
  await signIn(page, PEOPLE.admin);
  await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Activity" }).click();
  await expect(page.getByRole("heading", { name: "Activity" })).toBeVisible();
  const item = page.getByRole("list", { name: "Activity" }).getByRole("listitem").filter({ hasText: renamed }).first();
  await expect(item).toBeVisible();
  await item.getByRole("button", { name: /^Details: / }).click();
  await expect(item.getByRole("table")).toContainText(renamed);
  await api.dispose();
});

test("the Kind and Period filters are in the address", async ({ page, fresh }) => {
  await signIn(page, PEOPLE.admin);
  await page.goto(`${BASE}/w/sandbox/activity`);
  await page.getByLabel("Kind").selectOption("project");
  await expect(page).toHaveURL(/kind=project/);
  await page.getByLabel("Period").selectOption("day");
  await expect(page).toHaveURL(/period=day/);
  await page.reload();
  await expect(page.getByLabel("Kind")).toHaveValue("project");
  await page.getByRole("button", { name: "Clear filters" }).click();
  await expect(page).toHaveURL(/\/activity$/);
});

test("guests have no Activity page link", async ({ page, fresh }) => {
  await signIn(page, PEOPLE.guest);
  await expect(page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Projects" })).toBeVisible();
  await expect(page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Activity" })).toHaveCount(0);
});
