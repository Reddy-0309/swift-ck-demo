/** From offer to checked order: sales writes and sends it, the client accepts and orders, finance compares. */
import { expect, test, type Page } from "@playwright/test";
import { expectGoodScreen, signIn } from "./support";

test("an offer becomes an order that finance has checked", async ({ browser }) => {
  test.setTimeout(150_000);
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
});
