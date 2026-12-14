// The UI contract our e2e tests use (docs/architecture.md, "UI contract").
import { expect, type Page } from "@playwright/test";

/** The app under test: a running `bin/dockctl serve` (WD_URL to point elsewhere). */
export const BASE = process.env.WD_URL ?? "http://127.0.0.1:8080";

export async function signIn(page: Page, email: string) {
  await page.goto(`${BASE}/`);
  await page.getByLabel("Email").fill(email);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("navigation", { name: "Workspace" })).toBeVisible();
}

export async function openProject(page: Page, ws: string, key: string) {
  await page.goto(`${BASE}/w/${ws}/p/${key}`);
  await expect(page.getByRole("tablist", { name: "Task view" })).toBeVisible();
}

export function palette(page: Page) {
  return page.getByRole("dialog", { name: "Command palette" });
}

export async function paletteOptions(page: Page): Promise<string[]> {
  await page.keyboard.press("Control+K");
  const options = await palette(page).getByRole("option").allTextContents();
  await page.keyboard.press("Escape");
  return options;
}

export async function runCommand(page: Page, title: string) {
  await page.keyboard.press("Control+K");
  await palette(page).getByRole("option", { name: title, exact: true }).click();
}

export function tasks(page: Page) {
  return page.getByRole("list", { name: "Tasks" });
}

export function openTasks(page: Page) {
  return page.getByLabel("Open tasks");
}

export function toasts(page: Page) {
  return page.getByRole("status", { name: "Notifications" });
}
