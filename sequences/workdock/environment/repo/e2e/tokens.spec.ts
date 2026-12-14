import { expect, request, test } from "@playwright/test";
import { PEOPLE, acceptDialogs, unique } from "./fixtures";
import { BASE, signIn, toasts } from "./helpers";

test("a token made on the Tokens page reads the API until it is revoked", async ({ page }) => {
  acceptDialogs(page);
  await signIn(page, PEOPLE.member);
  await page.getByRole("link", { name: "API tokens" }).click();
  await expect(page.getByRole("heading", { name: "API tokens" })).toBeVisible();
  const name = unique("e2e token");
  await page.getByRole("textbox", { name: "Token name" }).fill(name);
  await page.getByRole("group", { name: "Scopes" }).getByRole("button", { name: "Read only" }).click();
  await page.getByRole("button", { name: "Create token" }).click();
  const secret = await page.getByRole("textbox", { name: "Token secret" }).inputValue();
  expect(secret).toMatch(/^wdp_[A-Za-z0-9_-]{40}$/);
  await expect(page.getByRole("table", { name: "API tokens" })).toContainText(name);
  await expect(page.getByRole("table", { name: "API tokens" })).not.toContainText(secret);

  const bearer = await request.newContext({ baseURL: BASE, extraHTTPHeaders: { authorization: `Bearer ${secret}` } });
  expect((await bearer.get("/api/w/sandbox/projects")).status()).toBe(200);

  await page.getByRole("button", { name: `Revoke ${name}` }).click();
  await expect(toasts(page)).toContainText(`Revoked ${name}`);
  expect((await bearer.get("/api/w/sandbox/projects")).status()).toBe(401);
  await bearer.dispose();
});

test("a token is a credential in its own workspace only, and only for its scopes", async () => {
  const api = await request.newContext({ baseURL: BASE });
  expect((await api.post("/api/session", { data: { email: PEOPLE.member } })).status()).toBe(201);
  const made = await api.post("/api/w/sandbox/tokens", { data: { name: unique("scoped"), scopes: ["projects.read"] } });
  expect(made.status()).toBe(201);
  const { secret, token } = await made.json();
  const bearer = await request.newContext({ baseURL: BASE, extraHTTPHeaders: { authorization: `Bearer ${secret}` } });
  expect((await bearer.get("/api/w/elsewhere/projects")).status()).toBe(401);
  expect((await bearer.get("/api/w/sandbox/members")).status()).toBe(403);
  expect((await api.delete(`/api/w/sandbox/tokens/${token.id}`)).status()).toBe(200);
  await bearer.dispose();
  await api.dispose();
});
