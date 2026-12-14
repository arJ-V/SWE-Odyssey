import { expect, test } from "@playwright/test";
import { PEOPLE } from "./fixtures";
import { BASE, signIn } from "./helpers";

test("signing in lands on the first workspace's projects", async ({ page }) => {
  await signIn(page, PEOPLE.member);
  await expect(page).toHaveURL(/\/w\/sandbox\/projects$/);
  await expect(page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Projects" })).toBeVisible();
});

test("an email the directory does not know is refused", async ({ page }) => {
  await page.goto(`${BASE}/`);
  await page.getByLabel("Email").fill("nobody.here@workdock.test");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByText("No such person in the directory.")).toBeVisible();
  await expect(page.getByRole("navigation", { name: "Workspace" })).toHaveCount(0);
});

test("signing out ends the session", async ({ page }) => {
  await signIn(page, PEOPLE.member);
  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page.getByRole("heading", { name: "Sign in to Workdock" })).toBeVisible();
  await page.goto(`${BASE}/w/sandbox/projects`);
  await expect(page.getByRole("heading", { name: "Sign in to Workdock" })).toBeVisible();
});
