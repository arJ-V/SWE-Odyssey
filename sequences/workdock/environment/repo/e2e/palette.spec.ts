import { expect } from "@playwright/test";
import { apiAs, PEOPLE, test, unique } from "./fixtures";
import { openProject, palette, paletteOptions, signIn, toasts } from "./helpers";

test("Ctrl+K opens the palette over a project, Escape closes it", async ({ page, fresh }) => {
  await signIn(page, PEOPLE.member);
  await openProject(page, "sandbox", "SITE");
  await page.keyboard.press("Control+K");
  await expect(palette(page)).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(palette(page)).toHaveCount(0);
});

test("what the palette offers follows the project's state", async ({ page, fresh }) => {
  await signIn(page, PEOPLE.admin);
  await openProject(page, "sandbox", "OLD");
  const onArchived = await paletteOptions(page);
  expect(onArchived).toContain("Restore project");
  expect(onArchived).not.toContain("Archive project");
  expect(onArchived).not.toContain("Create task");
});

test("a guest is offered no writes on a project", async ({ page, fresh }) => {
  await signIn(page, PEOPLE.guest);
  await openProject(page, "sandbox", "SITE");
  const options = await paletteOptions(page);
  for (const title of ["Create task", "Archive project", "Rename project", "Purge all labels"]) expect(options).not.toContain(title);
});

test("the palette runs a command: Create task", async ({ page, fresh }) => {
  const api = await apiAs(PEOPLE.member);
  const made = await fresh(api, unique("Palette"), ["Existing"]);
  await signIn(page, PEOPLE.member);
  await openProject(page, "sandbox", made.key);
  const before = await (await api.get(`/api/w/sandbox/projects/${made.id}/tasks`)).json();
  await page.keyboard.press("Control+K");
  await palette(page).getByRole("option", { name: "Create task", exact: true }).click();
  await palette(page).getByLabel("Task title").fill("Made from the palette");
  await palette(page).getByRole("button", { name: "OK" }).click();
  await expect(toasts(page)).toContainText("Created Made from the palette");
  await expect.poll(async () => (await (await api.get(`/api/w/sandbox/projects/${made.id}/tasks`)).json()).length).toBe(before.length + 1);
  await api.dispose();
});
