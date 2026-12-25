/** After delivery: a ticket goes through the plan, work outside it becomes a change request, and the client orders maintenance. */
import { expect, test, type Page } from "@playwright/test";
import { expectGoodScreen, signIn } from "./support";

test("a ticket is compared with the plan, and the client orders maintenance", async ({ browser }) => {
  test.setTimeout(240_000);
  const title = `Test ticket ${Date.now()}`;
  const visit = async (org: string, login: string) => {
    const page = await (await browser.newContext()).newPage();
    await signIn(page, org, login);
    return page;
  };
  const support = (page: Page) => page.locator('#nav a[href="/support"]').click();

  const lead = await visit("logistics", "lead");
  await support(lead);
  await expectGoodScreen(lead);
  await lead.getByRole("button", { name: "New ticket" }).click();
  const form = lead.getByRole("dialog");
  await form.getByLabel("What is it?").selectOption("change");
  await form.getByLabel("Title", { exact: true }).fill(title);
  await form.getByLabel("What happened? What did you expect?").fill("Please add a lesson about the new dock.");
  await expectGoodScreen(lead);
  await form.getByRole("button", { name: "Send the ticket" }).click();
  await expect(lead.getByRole("heading", { name: title })).toBeVisible();
  await expect(lead.getByText("Not compared yet")).toBeVisible();
  await expectGoodScreen(lead);

  const pm = await visit("swift", "pm");
  await pm.locator('#nav a[href="/clients"]').click();
  await pm.getByRole("button", { name: /Navdhara/ }).click();
  await expect(pm.getByText("Working in a client")).toBeVisible();
  await support(pm);
  await pm.getByRole("link", { name: title }).click();
  await pm.getByLabel("Your message").fill("Ask design for a price.");
  await pm.getByLabel("Only for Swift. The client never sees it.").check();
  await pm.getByRole("button", { name: "Send", exact: true }).click();
  await expect(pm.getByText("Note, only for Swift")).toBeVisible();
  await pm.getByRole("button", { name: "Compare with the plan" }).click();
  await pm.getByLabel("Estimated hours").fill("30");
  await expectGoodScreen(pm);
  await pm.getByRole("dialog").getByRole("button", { name: "Compare with the plan" }).click();
  await expect(pm.getByRole("dialog")).toBeHidden();
  await expect(pm.getByText("Outside the plan").first()).toBeVisible();
  await pm.getByRole("button", { name: "Ask the client" }).click();
  await expect(pm.getByLabel("Billable hours")).toHaveValue("30");
  await expectGoodScreen(pm);
  await pm.getByRole("dialog").getByRole("button", { name: "Ask the client" }).click();
  await expect(pm.getByRole("link", { name: /^Change request/ })).toBeVisible();
  await expectGoodScreen(pm);

  await lead.reload();
  await expect(lead.getByText(/Waiting for the client's reviewer/)).toBeVisible();
  await expect(lead.getByText("Ask design for a price.")).toBeHidden();

  const admin = await visit("logistics", "client.admin");
  await support(admin);
  // The demo data has one year to order. A second run of this test finds it ordered.
  const order = admin.getByRole("button", { name: /^Order a year of maintenance/ });
  const years = admin.getByRole("table", { name: /^Years of maintenance/ });
  await expect(order.or(years).first()).toBeVisible();
  if (await order.isVisible()) {
    await order.click();
    await expect(admin.getByText(/This is a binding order/)).toBeVisible();
    await expectGoodScreen(admin);
    await admin.getByRole("button", { name: "Order this year" }).click();
  }
  await expect(years).toContainText(/0 of \d+/);
  await expectGoodScreen(admin);
});
