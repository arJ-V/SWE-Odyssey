import { expect } from "@playwright/test";
import { apiAs, PEOPLE, test, unique } from "./fixtures";
import { BASE, signIn } from "./helpers";

test("a comment posted in the drawer's discussion stays there", async ({ page, fresh }) => {
  const api = await apiAs(PEOPLE.member);
  const made = await fresh(api, unique("Talk"), ["Choose the venue"]);
  await signIn(page, PEOPLE.member);
  await page.goto(`${BASE}/w/sandbox/p/${made.key}?task=${made.tasks[0].id}`);
  const discussion = page.getByRole("region", { name: "Discussion of Choose the venue" });
  const text = unique("The hall by the river");
  await discussion.getByRole("textbox", { name: "Comment" }).fill(text);
  await discussion.getByRole("button", { name: "Post comment" }).click();
  const comments = discussion.getByRole("list", { name: "Comments" });
  await expect(comments.getByRole("listitem").filter({ hasText: text })).toBeVisible();
  const mine = comments.getByRole("listitem").filter({ hasText: text });
  const reactions = mine.getByRole("group", { name: "Reactions" });
  await expect(reactions).toBeVisible();
  await page.reload();
  await expect(page.getByRole("region", { name: "Discussion of Choose the venue" }).getByRole("list", { name: "Comments" })).toContainText(text);
  await api.dispose();
});

test("typing @ offers people to mention", async ({ page, fresh }) => {
  const api = await apiAs(PEOPLE.member);
  const made = await fresh(api, unique("Mention"), ["Plan the launch"]);
  await signIn(page, PEOPLE.member);
  await page.goto(`${BASE}/w/sandbox/p/${made.key}?task=${made.tasks[0].id}`);
  const discussion = page.getByRole("region", { name: "Discussion of Plan the launch" });
  await discussion.getByRole("textbox", { name: "Comment" }).pressSequentially("Over to @dev.adm");
  await expect(discussion.getByRole("listbox", { name: "People to mention" })).toContainText("Dev Admin");
  await api.dispose();
});
