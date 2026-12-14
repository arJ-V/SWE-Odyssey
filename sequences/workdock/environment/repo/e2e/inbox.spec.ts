import { expect } from "@playwright/test";
import { apiAs, command, PEOPLE, test, unique } from "./fixtures";
import { BASE, openProject, signIn } from "./helpers";

test("watching a project is a toggle", async ({ page, fresh }) => {
  const api = await apiAs(PEOPLE.admin);
  const made = await fresh(api, unique("Watch"), ["Something"]);
  await signIn(page, PEOPLE.member2);
  await openProject(page, "sandbox", made.key);
  const watch = page.getByRole("button", { name: "Watch project" });
  await expect(watch).toHaveAttribute("aria-pressed", "false");
  await watch.click();
  await expect(watch).toHaveAttribute("aria-pressed", "true");
  await page.reload();
  await expect(page.getByRole("button", { name: "Watch project" })).toHaveAttribute("aria-pressed", "true");
  await page.getByRole("button", { name: "Watch project" }).click();
  await expect(page.getByRole("button", { name: "Watch project" })).toHaveAttribute("aria-pressed", "false");
  await api.dispose();
});

test("a task assigned by someone else reaches the Inbox; Mark all read empties the count", async ({ page, fresh }) => {
  const admin = await apiAs(PEOPLE.admin);
  const member = await apiAs(PEOPLE.member2);
  const me = await (await member.get("/api/me")).json();
  const made = await fresh(admin, unique("Inbox"), ["Kick-off"]);
  const title = unique("Prepare the slides");
  await command(admin, "core.task.create", { projectId: made.id, title, assigneeId: me.id });
  await signIn(page, PEOPLE.member2);
  await page.getByRole("button", { name: /^Inbox, \d+ unread$/ }).click();
  const panel = page.getByRole("dialog", { name: "Inbox" });
  await expect(panel.getByRole("list", { name: "Inbox items" }).getByRole("listitem").filter({ hasText: title })).toContainText("assigned you");
  await panel.getByRole("button", { name: "Mark all read" }).click();
  await expect(page.getByRole("button", { name: "Inbox", exact: true })).toBeVisible();
  await page.goto(`${BASE}/w/sandbox/inbox`);
  await expect(page.getByRole("heading", { name: "Inbox", exact: true })).toBeVisible();
  await admin.dispose();
  await member.dispose();
});
