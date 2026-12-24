import { expect, test } from "@playwright/test";
import { expectGoodScreen, portal, signIn } from "./support";

const PORTAL = portal("logistics");
const PNG = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==";

test("a client's own address, and sign-in at its identity provider", async ({ page }) => {
  await page.goto(PORTAL);
  await expect(page.getByText("Navdhara Road School")).toBeVisible();
  await expect(page.getByLabel("Organisation code")).toHaveCount(0);
  await expectGoodScreen(page);
  await page.getByRole("button", { name: "Use my organisation account" }).click();
  // The real Keycloak of docker-compose.yml.
  await page.locator("#username").fill("sso.worker");
  await page.locator("#password").fill("dev-only-sso");
  await page.locator("#kc-login").click();
  await expect(page.getByRole("heading", { name: /Sara Demo/ })).toBeVisible();
  expect(new URL(page.url()).origin).toBe(PORTAL);
  expect(page.url()).not.toContain("code=");
  await page.reload();
  await expect(page.getByRole("heading", { name: /Sara Demo/ })).toBeVisible();
  await page.getByRole("link", { name: "My account" }).click();
  await expect(page.getByRole("heading", { name: "Organisation sign-in" })).toBeVisible();
  await expect(page.getByLabel("Present password")).toHaveCount(0);
  await expectGoodScreen(page);
});

test("another client's people cannot sign in there", async ({ page }) => {
  await page.goto(portal("retail"));
  await expect(page.getByText("Suvarna Stores (demo)").first()).toBeVisible();
  await expect(page.getByText("Navdhara Road School")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Use my organisation account" })).toHaveCount(0);
});

test("a client sets its look, its sign-in and its connections", async ({ page }) => {
  await signIn(page, "manufacturing", "client.admin");
  await page.getByRole("link", { name: "Settings" }).click();
  await expect(page.getByLabel("Brand colour")).toBeVisible();
  await page.getByLabel("Second colour").fill("#FFD700");
  await expect(page.getByRole("button", { name: "Save changes" })).toBeDisabled();
  await page.getByLabel("Second colour").fill("#0F5C5C");
  await page.getByLabel("Choose a picture").setInputFiles({ name: "logo.png", mimeType: "image/png", buffer: Buffer.from(PNG, "base64") });
  await expect(page.getByText("The picture is ready.")).toBeVisible({ timeout: 20_000 });
  await page.getByLabel("Heading").fill("Workshop school");
  await expectGoodScreen(page);
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByAltText("Your logo")).toBeVisible();
  await expect.poll(() => page.getByAltText("Your logo").evaluate((i: HTMLImageElement) => i.naturalWidth)).toBeGreaterThan(0);
  await expect(page.getByLabel("Heading")).toHaveValue("Workshop school");

  await page.getByRole("link", { name: "Sign-in" }).click();
  await expect(page.getByLabel("Address of the provider")).toBeVisible();
  await expectGoodScreen(page);
  await page.getByRole("link", { name: "Learning systems" }).click();
  await page.getByRole("button", { name: "Add a system" }).click();
  await expectGoodScreen(page);
  await page.getByRole("button", { name: "Close" }).click();
  await expectGoodScreen(page);
  await page.getByRole("link", { name: "Notices to other systems" }).click();
  await page.getByRole("button", { name: "Add an address" }).click();
  const form = page.getByRole("dialog");
  await form.getByLabel("Name").fill("Our HR");
  await form.getByLabel("Address").fill("https://127.0.0.1/hook");
  await expectGoodScreen(page);
  await form.getByRole("button", { name: "Save changes" }).click();
  // The address of a computer inside our own network is refused.
  await expect(form.getByRole("alert")).toBeVisible();
});
