import { expect, test } from "@playwright/test";
import { PEOPLE, acceptDialogs, unique, uniqueKey } from "./fixtures";
import { BASE, signIn, tasks, toasts } from "./helpers";

test("a template written on the page, used for a new project, then deleted", async ({ page }) => {
  acceptDialogs(page);
  await signIn(page, PEOPLE.member);
  await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Templates" }).click();
  await expect(page.getByRole("heading", { name: "Templates" })).toBeVisible();
  const name = unique("Offsite");
  await page.getByRole("button", { name: "New template" }).click();
  await page.getByRole("textbox", { name: "Template name" }).fill(name);
  await page.getByRole("textbox", { name: "Template tasks" }).fill("Book the venue @me\nOrder lunch #food\n// a comment line\nSend the agenda");
  await page.getByRole("button", { name: "Save template" }).click();
  const list = page.getByRole("list", { name: "Templates" });
  await expect(list.getByRole("listitem").filter({ hasText: name })).toBeVisible();

  await list.getByRole("button", { name: `Use ${name}` }).click();
  const projectName = unique("Offsite project");
  const key = uniqueKey();
  await page.getByRole("textbox", { name: "Project name" }).fill(projectName);
  await page.getByRole("textbox", { name: "Project key" }).fill(key);
  await page.getByRole("button", { name: "Create project" }).click();
  await expect(toasts(page)).toContainText(`Made ${projectName} from ${name}`);
  await expect(page).toHaveURL(new RegExp(`/w/sandbox/p/${key}$`));
  await expect(page.getByRole("heading", { name: projectName })).toBeVisible();
  await page.getByRole("tablist", { name: "Task view" }).getByRole("tab", { name: "List" }).click();
  for (const title of ["Book the venue", "Order lunch", "Send the agenda"]) {
    await expect(tasks(page).first().getByRole("checkbox", { name: `Done: ${title}` })).toBeVisible();
  }
  await expect(page.getByRole("complementary", { name: "Assigned to me" })).toContainText("Book the venue");

  await page.goto(`${BASE}/w/sandbox/templates`);
  await page.getByRole("list", { name: "Templates" }).getByRole("button", { name: `Delete ${name}` }).click();
  await expect(toasts(page)).toContainText(`Deleted ${name}`);
  await expect(page.getByRole("list", { name: "Templates" }).getByRole("listitem").filter({ hasText: name })).toHaveCount(0);
});

test("a guest is not offered the template editor", async ({ page }) => {
  await signIn(page, PEOPLE.guest);
  await page.goto(`${BASE}/w/sandbox/templates`);
  await expect(page.getByRole("heading", { name: "Templates" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Save template" })).toHaveCount(0);
});
