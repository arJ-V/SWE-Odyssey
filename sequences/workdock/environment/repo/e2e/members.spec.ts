import { expect, test } from "@playwright/test";
import { PEOPLE } from "./fixtures";
import { BASE, signIn } from "./helpers";

test("everyone in the sandbox is on the Members page", async ({ page }) => {
  await signIn(page, PEOPLE.member);
  await page.goto(`${BASE}/w/sandbox/members`);
  const table = page.getByRole("table", { name: "Members" });
  for (const email of Object.values(PEOPLE)) await expect(table).toContainText(email);
});

test("a member is offered no role changes", async ({ page }) => {
  await signIn(page, PEOPLE.member);
  await page.goto(`${BASE}/w/sandbox/members`);
  await expect(page.getByRole("table", { name: "Members" })).toBeVisible();
  await expect(page.getByRole("combobox", { name: /^Role of / })).toHaveCount(0);
});

test("an admin is offered role changes for people not above them, and not for themselves", async ({ page }) => {
  await signIn(page, PEOPLE.admin);
  await page.goto(`${BASE}/w/sandbox/members`);
  await expect(page.getByRole("combobox", { name: "Role of Dev Guest" })).toBeVisible();
  await expect(page.getByRole("combobox", { name: "Role of Dev Owner" })).toHaveCount(0);
  await expect(page.getByRole("combobox", { name: "Role of Dev Admin" })).toHaveCount(0);
});
