import { expect, test } from "@playwright/test";
import { openProject, openTasks, paletteOptions, signIn, tasks } from "./helpers";

// The sandbox workspace of db/dev/ (bin/dockctl dev seed).
test("a member sees the project and the palette", async ({ page }) => {
  await signIn(page, "dev.member@workdock.test");
  await openProject(page, "sandbox", "SITE");
  await expect(page.getByRole("heading", { name: "Website" })).toBeVisible();
  await expect(openTasks(page)).toHaveText(/\d+ open/);
  await expect(tasks(page).getByRole("listitem").first()).toBeVisible();
  expect(await paletteOptions(page)).toContain("Create task");
});

test("a guest is not offered archiving", async ({ page }) => {
  await signIn(page, "dev.guest@workdock.test");
  await openProject(page, "sandbox", "ONB");
  expect(await paletteOptions(page)).not.toContain("Archive project");
});
