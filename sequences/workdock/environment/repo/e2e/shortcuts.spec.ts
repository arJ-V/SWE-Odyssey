import { expect, test } from "@playwright/test";
import { PEOPLE, focusPage } from "./fixtures";
import { BASE, signIn } from "./helpers";

test("? opens the shortcuts, Escape closes them; / goes to the search box", async ({ page }) => {
  await signIn(page, PEOPLE.member);
  await focusPage(page);
  await page.keyboard.press("?");
  const help = page.getByRole("dialog", { name: "Keyboard shortcuts" });
  await expect(help).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(help).toHaveCount(0);
  await page.keyboard.press("/");
  await expect(page.getByRole("searchbox", { name: "Search" })).toBeFocused();
});

test("shortcuts do not act while a field has focus", async ({ page }) => {
  await signIn(page, PEOPLE.member);
  const box = page.getByRole("searchbox", { name: "Search" });
  await box.click();
  await page.keyboard.type("? g p");
  await expect(box).toHaveValue("? g p");
  await expect(page.getByRole("dialog", { name: "Keyboard shortcuts" })).toHaveCount(0);
});

test("g then a letter goes to a page", async ({ page }) => {
  await signIn(page, PEOPLE.member);
  await page.goto(`${BASE}/w/sandbox/members`);
  await focusPage(page);
  await page.keyboard.press("g");
  await page.keyboard.press("p");
  await expect(page).toHaveURL(/\/w\/sandbox\/projects$/);
});
