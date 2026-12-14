import { expect, type Page } from "@playwright/test";
import { apiAs, PEOPLE, test, unique } from "./fixtures";
import { openProject, signIn, toasts } from "./helpers";

const column = (page: Page, name: "Open" | "Done") => page.getByRole("region", { name, exact: true });

async function board(page: Page, key: string) {
  await openProject(page, "sandbox", key);
  await page.getByRole("tablist", { name: "Task view" }).getByRole("tab", { name: "Board" }).click();
  await expect(column(page, "Open")).toBeVisible();
}

test("the board: a column per state, cards in it, filters that hide and come back", async ({ page, fresh }) => {
  const api = await apiAs(PEOPLE.member);
  const made = await fresh(api, unique("Board"), ["Sketch the poster", "Order the banners", "Sketch the flyer"]);
  await signIn(page, PEOPLE.member);
  await board(page, made.key);
  const open = column(page, "Open");
  await expect(open.getByRole("listitem")).toHaveCount(3);
  await expect(column(page, "Done").getByRole("listitem")).toHaveCount(0);
  await page.getByLabel("Filter by title").fill("sketch");
  await expect(open.getByRole("listitem")).toHaveCount(2);
  await page.getByLabel("Filter by title").fill("sketch flyer");
  await expect(open.getByRole("button", { name: "Open Sketch the flyer" })).toBeVisible();
  await expect(open.getByRole("listitem")).toHaveCount(1);
  await page.getByRole("button", { name: "Clear filters" }).click();
  await expect(open.getByRole("listitem")).toHaveCount(3);
  await api.dispose();
});

test("a card dragged to Done is done", async ({ page, fresh }) => {
  const api = await apiAs(PEOPLE.member);
  const made = await fresh(api, unique("Drag"), ["Water the plants", "Feed the fish"]);
  await signIn(page, PEOPLE.member);
  await board(page, made.key);
  const card = column(page, "Open").getByRole("listitem").filter({ hasText: "Feed the fish" });
  await card.dragTo(column(page, "Done"));
  await expect(toasts(page)).toContainText("Moved Feed the fish to Done");
  await page.reload();
  await page.getByRole("tablist", { name: "Task view" }).getByRole("tab", { name: "Board" }).click();
  await expect(column(page, "Done").getByRole("checkbox", { name: "Done: Feed the fish" })).toBeChecked();
  await expect(column(page, "Open").getByRole("listitem")).toHaveCount(1);
  await api.dispose();
});

test("a guest's board is read-only", async ({ page, fresh }) => {
  await signIn(page, PEOPLE.guest);
  await board(page, "ONB");
  await expect(page.getByRole("checkbox", { name: /^Select task / })).toHaveCount(0);
  await expect(page.getByLabel("New task title")).toHaveCount(0);
});
