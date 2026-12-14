import { expect, test } from "@playwright/test";
import { PEOPLE } from "./fixtures";
import { BASE, openProject, signIn } from "./helpers";

test("the project list: active and archived projects", async ({ page }) => {
  await signIn(page, PEOPLE.member);
  const projects = page.getByRole("list", { name: "Projects", exact: true });
  for (const name of ["Website", "Onboarding", "Roadmap"]) await expect(projects.getByRole("link", { name, exact: true })).toBeVisible();
  await expect(projects.getByRole("link", { name: "Old experiments" })).toHaveCount(0);
  await page.getByRole("tablist", { name: "Project status" }).getByRole("tab", { name: "Archived" }).click();
  await expect(projects.getByRole("link", { name: "Old experiments" })).toBeVisible();
  await expect(page.getByRole("navigation", { name: "Workspace" }).getByRole("list", { name: "Active projects" })).toContainText("Website");
});

test("a project page: name, status, open tasks and its views", async ({ page }) => {
  await signIn(page, PEOPLE.member);
  await openProject(page, "sandbox", "ROAD");
  await expect(page.getByRole("heading", { name: "Roadmap" })).toBeVisible();
  await expect(page.getByLabel("Project status")).toHaveText("Active");
  await expect(page.getByLabel("Open tasks")).toHaveText(/^\d+ open$/);
  const views = page.getByRole("tablist", { name: "Task view" });
  await expect(views.getByRole("tab", { name: "List" })).toBeVisible();
  await expect(views.getByRole("tab", { name: "Board" })).toBeVisible();
});

test("an archived project reads as archived", async ({ page }) => {
  await signIn(page, PEOPLE.member);
  await openProject(page, "sandbox", "OLD");
  await expect(page.getByLabel("Project status")).toHaveText("Archived");
});

test("a key the workspace does not have", async ({ page }) => {
  await signIn(page, PEOPLE.member);
  await page.goto(`${BASE}/w/sandbox/p/NOPE`);
  await expect(page.getByText("No project NOPE here.")).toBeVisible();
});
