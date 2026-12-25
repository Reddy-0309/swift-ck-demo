/** Before a project: an enquiry from first call to closing, the wording, and an agreement on both sides. */
import { expect, test } from "@playwright/test";
import { expectGoodScreen, signIn } from "./support";

test("sales takes an enquiry through its steps", async ({ page }) => {
  test.setTimeout(90_000);
  const company = `Test Works ${Date.now()}`;
  await signIn(page, "swift", "sales");
  await page.locator('#nav a[href="/enquiries"]').click();
  await page.getByRole("button", { name: "New enquiry" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Company").fill(company);
  await dialog.getByLabel("Contact person").fill("Test Person");
  await dialog.getByLabel("What they need").fill("Ladder safety for ten people");
  await expectGoodScreen(page);
  await dialog.getByRole("button", { name: "Save" }).click();
  await page.getByRole("button", { name: `Propose as client: ${company}` }).click();
  await dialog.getByLabel("Client code").fill("logistics");
  await dialog.getByRole("button", { name: "Propose as client" }).click();
  await expect(dialog.getByText("That client code is already in use.")).toBeVisible();
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: `Close as lost: ${company}` }).click();
  await dialog.getByRole("button", { name: "Close as lost" }).click();
  await expect(page.getByText(company)).toHaveCount(0);
  await page.getByRole("link", { name: "Closed", exact: true }).click();
  await expect(page.getByText(company)).toBeVisible();
  await page.getByRole("link", { name: "NDA wording" }).click();
  await expect(page.getByText("In use")).toBeVisible();
  await page.getByText("Read the text").first().click();
  await expectGoodScreen(page);
});

test("a client reads a signed agreement", async ({ page }) => {
  await signIn(page, "logistics", "client.admin");
  await page.locator('#nav a[href="/agreements"]').click();
  await page.getByRole("link", { name: /^Agreement 1:/ }).click();
  await expect(page.getByText("Signed by both sides")).toBeVisible();
  await expect(page.getByText(/Head of HR/)).toBeVisible();
  await expect(page.getByText("Navdhara Logistics (demo), 14 Hub Road", { exact: false })).toBeVisible();
  await expectGoodScreen(page);
});

test("signing is closed to somebody without an authenticator", async ({ page }) => {
  await signIn(page, "manufacturing", "client.admin");
  await page.locator('#nav a[href="/agreements"]').click();
  await page.getByRole("link", { name: /^Agreement 1:/ }).click();
  await expect(page.getByText("Signing needs an authenticator app", { exact: false })).toBeVisible();
  await expectGoodScreen(page);
});
