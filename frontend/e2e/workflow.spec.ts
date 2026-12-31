import { type APIRequestContext, expect, type Page, test } from "@playwright/test";

/*
  The whole journey in a real browser: sign up, pay, be told, ask the assistant, watch it
  as an administrator, recover an uncertain payment, and sell through a payment link.
  Demo accounts exist only in the temporary database e2e/server.py makes.
*/

const PIN = "1234";
const PASSWORD = "paystream-demo-1";
const NEW = { name: "Nia Newcomer", handle: "nia", email: "nia@test.example.com", password: "a-long-test-passphrase" };

async function signIn(page: Page, email: string, password = PASSWORD) {
  await page.goto("/login");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password", { exact: true }).fill(password);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page).toHaveURL(/dashboard/);
}

async function apiAs(request: APIRequestContext, email: string, password = PASSWORD) {
  const r = await request.post("/api/v1/auth/login", { data: { email, password } });
  expect(r.ok()).toBeTruthy();
  const headers = { Authorization: `Bearer ${(await r.json()).access_token}` };
  return {
    get: async (path: string) => (await request.get(path, { headers })).json(),
    post: (path: string, data: object, extra: Record<string, string> = {}) => request.post(path, { headers: { ...headers, ...extra }, data }),
    put: (path: string, data: object) => request.put(path, { headers, data }),
  };
}

test.describe.configure({ mode: "serial" });

test("a new person signs up, gets money, pays, and everyone sees it", async ({ page, request }) => {
  await page.goto("/register");
  await page.getByLabel("Full name").fill(NEW.name);
  await page.getByLabel(/^Handle/).fill(NEW.handle);
  await page.getByLabel("Email").fill(NEW.email);
  await page.getByLabel("Password", { exact: true }).fill(NEW.password);
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page).toHaveURL(/dashboard/);

  const nia = await apiAs(request, NEW.email, NEW.password);
  expect((await nia.put("/api/v1/me/pin", { pin: PIN, password: NEW.password })).ok()).toBeTruthy();
  expect((await nia.post("/api/v1/wallet/top-up", { amount_cents: 20_000 }, { "Idempotency-Key": "e2e-top-up" })).ok()).toBeTruthy();
  expect((await nia.get("/api/v1/wallet")).balance_cents).toBe(20_000);

  const sent = await nia.post("/api/v1/payments", { to_handle: "bob", amount_cents: 1_500, description: "Lunch", pin: PIN }, { "Idempotency-Key": "e2e-pay" });
  let txn = await sent.json();
  if (txn.status === "ON_HOLD") txn = await (await nia.post(`/api/v1/transactions/${txn.id}/confirm`, { pin: PIN })).json();
  expect(txn.status).toBe("COMPLETED");
  await page.goto(`/transactions/${txn.id}`);
  await expect(page.getByText(txn.reference).first()).toBeVisible();
  await expect(page.getByText("Completed").first()).toBeVisible();

  // The recipient is told, from the published event.
  const bob = await apiAs(request, "bob@demo.example.com");
  await expect.poll(async () => (await bob.get("/api/v1/notifications")).items.some((n: { transaction_id: number }) => n.transaction_id === txn.id)).toBeTruthy();

  // The administrator sees the fraud check's result, the journals, and a balanced ledger.
  const admin = await apiAs(request, "admin@demo.example.com");
  const detail = await admin.get(`/api/v1/admin/transactions/${txn.id}`);
  expect(detail.transaction.risk_score).not.toBeNull();
  expect(detail.journals.map((j: { kind: string }) => j.kind)).toEqual(["RESERVE", "SETTLE"]);
  expect((await admin.get("/api/v1/admin/ledger/verify")).balanced).toBe(true);

  // The assistant answers from the data (no model here).
  await page.goto("/assistant");
  await page.getByRole("textbox").first().fill("What is the status of my last payment?");
  await page.keyboard.press("Enter");
  await expect(page.getByText(txn.reference).first()).toBeVisible();
});

test("a payment the bank leaves uncertain is finished by reconciliation", async ({ request }) => {
  const alice = await apiAs(request, "alice@demo.example.com");
  const before = (await alice.get("/api/v1/wallet")).balance_cents;
  let txn = await (await alice.post("/api/v1/payments", { to_handle: "carol", amount_cents: 1_063, pin: PIN }, { "Idempotency-Key": "e2e-late" })).json();
  if (txn.status === "ON_HOLD") txn = await (await alice.post(`/api/v1/transactions/${txn.id}/confirm`, { pin: PIN })).json();
  expect(txn.status).toBe("UNKNOWN");
  await expect.poll(async () => (await alice.get(`/api/v1/transactions/${txn.id}`)).status, { timeout: 40_000 }).toBe("COMPLETED");
  expect((await alice.get("/api/v1/wallet")).balance_cents).toBe(before - 1_063);
});

test("a business makes a payment link and a customer pays it", async ({ browser, request }) => {
  const shop = await (await browser.newContext()).newPage();
  await signIn(shop, "dave@demo.example.com");
  await shop.goto("/business");
  await shop.getByLabel("Business name").fill("Bean There");
  await shop.getByLabel("Handle").fill("beanthere");
  await shop.getByLabel("Category").selectOption("food_drink");
  await shop.getByRole("button", { name: "Open business account" }).click();
  await expect(shop.getByRole("heading", { name: "Bean There" })).toBeVisible();
  await shop.getByRole("tab", { name: "Payment links" }).click();
  await shop.getByLabel("What is it for?").fill("Coffee tasting");
  await shop.getByLabel("Amount").fill("12.50");
  await shop.getByRole("button", { name: "Create link" }).click();
  const href = await shop.getByRole("link", { name: "Open" }).getAttribute("href");

  // The customer opens it signed out, signs in, and lands back on it.
  const buyer = await (await browser.newContext()).newPage();
  await buyer.goto(href!);
  await expect(buyer.getByRole("heading", { name: "$12.50" })).toBeVisible();
  await buyer.getByRole("link", { name: "Sign in" }).click();
  await buyer.getByLabel("Email").fill("alice@demo.example.com");
  await buyer.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await buyer.getByRole("button", { name: "Sign in", exact: true }).click();
  await buyer.getByRole("button", { name: "Continue to payment" }).click();
  await expect(buyer).toHaveURL(/\/checkout\/cs_test_/);
  await buyer.getByLabel("Transaction PIN").fill("9999");
  await buyer.getByRole("button", { name: "Pay $12.50" }).click();
  await expect(buyer.getByRole("alert")).toContainText(/PIN/);
  await buyer.getByLabel("Transaction PIN").fill(PIN);
  await buyer.getByRole("button", { name: "Pay $12.50" }).click();

  // The fraud check may ask for a second look; either way the page never claims "Paid" early.
  const alice = await apiAs(request, "alice@demo.example.com");
  const latest = (await alice.get("/api/v1/transactions?page_size=1")).items[0];
  if (latest.status === "ON_HOLD") {
    await expect(buyer.getByRole("heading", { name: "Not confirmed yet" })).toBeVisible();
    await alice.post(`/api/v1/transactions/${latest.id}/confirm`, { pin: PIN });
  }
  await expect(buyer.getByRole("heading", { name: "Paid" })).toBeVisible();

  await shop.getByRole("tab", { name: "Payments", exact: true }).click();
  await expect(shop.getByText("Alice Moreno (demo)", { exact: true })).toBeVisible();
  await expect(shop.getByText("$12.50").first()).toBeVisible();
});

test("an administrator suspends and reinstates someone", async ({ page, request }) => {
  await signIn(page, "admin@demo.example.com");
  await page.goto("/admin");
  await expect(page.getByText("Completed payment volume")).toBeVisible();
  await page.getByRole("tab", { name: "People" }).click();
  await page.getByLabel("Find someone").fill("nia");
  await page.getByRole("row", { name: /Nia Newcomer/ }).getByRole("button", { name: "Suspend" }).click();
  await page.getByLabel("Reason").fill("End-to-end test");
  await page.getByRole("dialog").getByRole("button", { name: "Suspend" }).click();
  await expect(page.getByRole("button", { name: "Reinstate" })).toBeVisible();
  expect((await request.post("/api/v1/auth/login", { data: { email: NEW.email, password: NEW.password } })).status()).toBe(403);
  await page.getByRole("button", { name: "Reinstate" }).click();
  await page.getByLabel("Reason").fill("Test finished");
  await page.getByRole("dialog").getByRole("button", { name: "Reinstate" }).click();
  await expect(page.getByRole("row", { name: /Nia Newcomer/ }).getByRole("button", { name: "Suspend" })).toBeVisible();
});
