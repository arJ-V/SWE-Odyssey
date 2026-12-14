import { expect } from "@playwright/test";
import { apiAs, command, PEOPLE, test, unique } from "./fixtures";
import { BASE, signIn } from "./helpers";

/** A word nothing else in the sandbox contains. */
const word = () => `zq${Date.now().toString(36)}`;

test("the search box finds a task and marks the match", async ({ page, fresh }) => {
  const api = await apiAs(PEOPLE.member);
  const w = word();
  const made = await fresh(api, unique("Search"), [`Check the ${w} report`]);
  await signIn(page, PEOPLE.member);
  const box = page.getByRole("searchbox", { name: "Search" });
  await box.fill(w);
  await box.press("Enter");
  await expect(page.getByRole("heading", { name: "Search" })).toBeVisible();
  const results = page.getByRole("list", { name: "Search results" });
  await expect(results.getByRole("link", { name: `Check the ${w} report` })).toBeVisible();
  await expect(results.locator("mark")).toHaveText([w]);
  await results.getByRole("link", { name: `Check the ${w} report` }).click();
  await expect(page).toHaveURL(new RegExp(`/w/sandbox/p/${made.key}\\?task=${made.tasks[0].id}`));
  await api.dispose();
});

test("an archived project's tasks are found only when archived projects are asked for", async ({ page, fresh }) => {
  const api = await apiAs(PEOPLE.admin);
  const w = word();
  const made = await fresh(api, unique("Shelved"), [`Shelve the ${w} plan`]);
  await api.patch(`/api/w/sandbox/tasks/${made.tasks[0].id}`, { data: { state: "done" } });
  await command(api, "core.project.archive", { projectId: made.id });
  await signIn(page, PEOPLE.member);
  await page.goto(`${BASE}/w/sandbox/search?q=${w}`);
  const results = page.getByRole("list", { name: "Search results" });
  await expect(page.getByRole("heading", { name: "Search" })).toBeVisible();
  await expect(results.getByRole("link", { name: `Shelve the ${w} plan` })).toHaveCount(0);
  await page.getByLabel("Include archived projects").check();
  await expect(results.getByRole("link", { name: `Shelve the ${w} plan` })).toBeVisible();
  await api.dispose();
});
