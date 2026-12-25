/** From offer to payment: sales offers, the client accepts and orders, finance checks, invoices and gets the money. */
import { expect, test, type Page } from "@playwright/test";
import { expectGoodScreen, signIn } from "./support";

test("an offer becomes a checked order, an invoice and a payment", async ({ browser }) => {
  test.setTimeout(240_000);
  const title = `Test offer ${Date.now()}`;
  /** Each person has their own browser, as in real life. */
  const visit = async (org: string, login: string) => {
    const page = await (await browser.newContext()).newPage();
    await signIn(page, org, login);
    return page;
  };
  const enter = async (page: Page) => {
    await page.locator('#nav a[href="/clients"]').click();
    await page.getByRole("button", { name: /Tungabhadra/ }).click();
    await expect(page.getByText("Working in a client")).toBeVisible();
  };
  const show = async (page: Page) => {
    await page.locator('#nav a[href="/quotations"]').click();
    await page.getByRole("link", { name: title }).click();
  };

  const sales = await visit("swift", "sales");
  await enter(sales);
  await sales.locator('#nav a[href="/quotations"]').click();
  await sales.getByRole("button", { name: "New quotation" }).click();
  const dialog = sales.getByRole("dialog");
  await dialog.getByLabel("Title").fill(title);
  await dialog.getByLabel("What is included, and what is not").fill("One short course.");
  await dialog.getByLabel("Item 1", { exact: true }).fill("Course");
  await dialog.getByLabel("Price for one, item 1 (₹)").fill("125000.50");
  await dialog.getByLabel("Payment 1 is due after").fill("Delivery");
  await dialog.getByLabel("Share of payment 1 (%)").fill("100");
  await dialog.getByLabel("Days to pay an invoice").fill("30");
  await dialog.getByLabel("Warranty in days").fill("90");
  await expectGoodScreen(sales);
  await dialog.getByRole("button", { name: "Save changes" }).click();
  await sales.getByRole("button", { name: "Send to the client" }).click();
  await expect(sales.getByRole("heading", { name: /-Q\d{4}$/ })).toBeVisible();
  await expectGoodScreen(sales);

  const buyer = await visit("manufacturing", "client.admin");
  await show(buyer);
  await buyer.getByRole("button", { name: "Accept" }).click();
  await buyer.getByLabel("Your order number").fill(title);
  await buyer.getByLabel("Date of the order").fill("2026-01-05");
  await buyer.getByLabel("Amount without GST (₹)").fill("125000.50");
  await buyer.getByLabel("The order as a file").setInputFiles({ name: "order.pdf", mimeType: "application/pdf", buffer: Buffer.from("%PDF-1.7 order") });
  await expectGoodScreen(buyer);
  await buyer.getByRole("button", { name: "Place the purchase order" }).click();
  await expect(buyer.getByText("Waiting to be checked")).toBeVisible({ timeout: 30_000 });

  const finance = await visit("swift", "finance");
  await enter(finance);
  await show(finance);
  await expect(finance.getByText("The amount is the same as in the quotation.")).toBeVisible();
  await expect(finance.getByRole("button", { name: "Open the file" })).toBeVisible();
  await expectGoodScreen(finance);
  await finance.getByRole("button", { name: "The order is right" }).click();
  await expect(finance.getByText("Checked", { exact: true })).toBeVisible();

  await finance.locator('#nav a[href="/invoices"]').click();
  await finance.getByRole("button", { name: "Change the billing details" }).click();
  await finance.getByLabel("Legal name").fill("Tungabhadra Works Pvt Ltd (demo)");
  await finance.getByLabel("Address").fill("Plot 7, Hosapete, Karnataka");
  await finance.getByLabel("State").selectOption("29");
  await expectGoodScreen(finance);
  await finance.getByRole("button", { name: "Save changes" }).click();
  await expect(finance.getByRole("dialog")).toBeHidden();
  await expect(finance.getByText("Tungabhadra Works Pvt Ltd (demo)")).toBeVisible();
  const steps = finance.getByRole("table", { name: new RegExp(title) });
  await steps.getByRole("button", { name: "Prepare the invoice for Delivery" }).click();
  await expect(finance.getByText("CGST at 9%")).toBeVisible();
  await expectGoodScreen(finance);
  await finance.getByRole("button", { name: "Issue the invoice" }).click();
  const code = finance.getByRole("heading", { name: /^DMO\/\d\d-\d\d\/\d{5}$/ });
  await expect(code).toBeVisible();
  const number = await code.innerText();
  // The worker makes the PDF.
  await expect(finance.getByRole("button", { name: "Download the invoice" })).toBeVisible({ timeout: 60_000 });
  await finance.getByLabel("Received on").fill("2026-01-10");
  await finance.getByLabel("Amount received (₹)").fill("135000.55");
  await finance.getByLabel("TDS kept back (₹)").fill("12500.05");
  await expectGoodScreen(finance);
  await finance.getByRole("button", { name: "Record the payment" }).click();
  await expect(finance.getByText("Paid", { exact: true })).toBeVisible();

  await buyer.locator('#nav a[href="/invoices"]').click();
  await expect(buyer.getByRole("row", { name: new RegExp(number) })).toContainText("Paid");
  await expectGoodScreen(buyer);
  await buyer.getByRole("link", { name: number }).click();
  await expect(buyer.getByRole("button", { name: "Cancel with a credit note" })).toBeHidden();
  const [file] = await Promise.all([buyer.waitForEvent("download"), buyer.getByRole("button", { name: "Download the invoice" }).click()]);
  expect(file.suggestedFilename()).toBe(`${number.replaceAll("/", "-")}.pdf`);
});

test("finance sees what is owed, and takes the file for the accounting software", async ({ page }) => {
  await signIn(page, "swift", "finance");
  await page.locator('#nav a[href="/billing"]').click();
  await expect(page.getByRole("cell", { name: "All clients" })).toBeVisible();
  await expect(page.getByRole("heading", { name: /^In use, version/ })).toBeVisible();
  await expectGoodScreen(page);
  const [file] = await Promise.all([page.waitForEvent("download"), page.getByRole("button", { name: "Download the file" }).click()]);
  expect(file.suggestedFilename()).toMatch(/^invoices-\d{4}-\d\d\.csv$/);
  await page.getByRole("button", { name: "Write new settings" }).click();
  await expect(page.getByLabel("GST rate for Maintenance (%)")).toHaveValue("18");
  await expectGoodScreen(page);
});
