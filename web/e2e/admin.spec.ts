import { expect, test } from "@playwright/test";
import { adminCode, everyScreen, expectGoodScreen, signIn } from "./support";

// One journey, because an authenticator code works only once.
test("a Swift administrator adds a worker to a client, who then signs in", async ({ page, browser }) => {
  test.setTimeout(60_000);
  await signIn(page, "swift", "admin");
  await page.getByLabel("Code", { exact: true }).fill(adminCode());
  await expectGoodScreen(page);
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(page.getByRole("heading", { name: /Welcome/ })).toBeFocused();

  await test.step("shared parts are accessible, also for content in Arabic", async () => {
    await page.goto("/design");
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await expect(page.locator('[role="note"][lang="ar"]')).toHaveCSS("direction", "rtl");
    await expectGoodScreen(page);
  });

  await test.step("a client's plan changes", async () => {
    await page.goto("/usage");
    await page.getByRole("button", { name: /^Change .*[Ss]eats.*Suvarna/ }).click();
    const plan = page.getByRole("dialog");
    await expectGoodScreen(page);
    await plan.getByRole("spinbutton").fill("321");
    await plan.getByRole("button", { name: "Save changes" }).click();
    await expect(plan).toHaveCount(0);
    await expect(page.getByRole("cell", { name: "321", exact: true })).toBeVisible();
    await page.goto("/");
  });

  await test.step("every screen in the menu opens", async () => {
    test.setTimeout(150_000);
    await everyScreen(page);
  });

  await page.getByRole("link", { name: "Clients" }).click();
  await expect(page.getByRole("table")).toBeVisible();
  await expectGoodScreen(page);
  await page.getByRole("button", { name: /^Open Suvarna Stores/ }).click();
  await expect(page.getByText("Working in a client")).toBeVisible();
  await test.step("and every screen inside a client", async () => {
    await everyScreen(page);
  });

  await test.step("holds and retention are shown, and a dry run counts", async () => {
    await page.getByRole("link", { name: "Privacy", exact: true }).click();
    await page.getByRole("link", { name: "Legal holds" }).click();
    await expect(page.getByRole("button", { name: "Place a hold" })).toBeVisible();
    await expectGoodScreen(page);
    await page.getByRole("link", { name: "Retention" }).click();
    await page.getByRole("button", { name: "Dry run" }).first().click();
    await expect(page.getByText("Another person decides").first()).toBeVisible();
    await expectGoodScreen(page);
  });

  await test.step("an application gets a key that is shown once, and a package is made", async () => {
    await page.getByRole("link", { name: "Applications" }).click();
    await page.getByRole("button", { name: "Add application" }).click();
    const form = page.getByRole("dialog");
    await form.getByLabel("Name", { exact: true }).fill(`Till ${Date.now()}`);
    await expectGoodScreen(page);
    await form.getByRole("button", { name: "Add application" }).click();
    await expect(page.getByRole("dialog")).toContainText("sck_host_retail.");
    await expectGoodScreen(page);
    await page.getByRole("button", { name: "Close" }).click();
    await expect(page.getByRole("table")).toBeVisible();
    await expect(page.locator("body")).not.toContainText("sck_host_");
    await expectGoodScreen(page);
    await page.getByRole("link", { name: "Packages" }).click();
    await page.getByRole("button", { name: "Make a package" }).click();
    await expect(page.getByRole("dialog").getByText("There is no published guide that everyone may read.")).toBeVisible();
    await expectGoodScreen(page);
    await page.getByRole("button", { name: "Close" }).click();
  });

  await page.getByRole("link", { name: "People" }).click();
  await expect(page.getByRole("table")).toBeVisible();
  await expectGoodScreen(page);

  const login = `e2e-${Date.now()}`;
  await page.getByRole("button", { name: "Add person" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Name", { exact: true }).fill("Test Worker");
  await dialog.getByLabel("Sign-in name").fill(login);
  await expectGoodScreen(page);
  await dialog.getByRole("button", { name: "Add person" }).click();
  const code = await page.getByRole("dialog").locator("bdi").last().innerText();
  await page.getByRole("button", { name: "Close" }).click();

  await test.step("the new person chooses a password and signs in", async () => {
    const context = await browser.newContext();
    const worker = await context.newPage();
    await worker.goto("/activate");
    await expectGoodScreen(worker);
    await worker.locator("[name=org]").fill("retail");
    await worker.locator("[name=login]").fill(login);
    await worker.locator("[name=code]").fill(code);
    await worker.locator("[name=password]").fill("river stone lamp 47");
    await worker.locator("form button[type=submit]").click();
    await expect(worker.getByText("Your password is set. You can sign in now.")).toBeVisible();
    await worker.goto("/");
    await worker.locator("[name=org]").fill("retail");
    await worker.locator("[name=login]").fill(login);
    await worker.locator("[name=password]").fill("river stone lamp 47");
    await worker.locator("form button[type=submit]").click();
    await expect(worker.getByRole("heading", { name: /Test Worker/ })).toBeVisible();
    await worker.goto("/people");
    await expect(worker.getByRole("heading", { name: "This page does not exist" })).toBeVisible();
    await context.close();
  });

  await page.getByRole("link", { name: "Audit trail" }).click();
  await expect(page.getByText("User: created").first()).toBeVisible();
  await page.getByRole("button", { name: "Check the chain" }).click();
  await expect(page.getByRole("status")).toContainText(/entries/);
  await expectGoodScreen(page);

  await page.getByRole("link", { name: "Settings" }).click();
  await page.getByLabel("Brand colour").fill("#FFD700");
  await expect(page.getByRole("button", { name: "Save" })).toBeDisabled();
  await expectGoodScreen(page);
  await page.getByRole("button", { name: /^Use #/ }).click();
  await expect(page.getByRole("button", { name: "Save" })).toBeEnabled();
});
