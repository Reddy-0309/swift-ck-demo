import { expect, test, type Page } from "@playwright/test";
import { expectAccessible, expectGoodScreen, expectNoSidewaysScroll, signIn } from "./support";

const HOSTS = [
  {
    url: process.env.E2E_BANK_URL ?? "http://localhost:8091",
    client: /^Open Kaveri/,
    task: "Fire alarm",
    guide: "Fire alarm in the branch",
    restricted: { task: "Open the cash counter", as: "Trainee without a branch role", guide: "Opening the cash counter" },
    question: "someone left a bag in the banking hall",
    found: "Unattended bag in the banking hall",
  },
  {
    url: process.env.E2E_PORTAL_URL ?? "http://localhost:8092",
    client: /^Open Navdhara/,
    task: "Vehicle breakdown",
    guide: "Vehicle breakdown on the road",
    restricted: { task: "Review a cash difference", as: "Delivery associate", guide: "Cash-on-delivery discrepancy review" },
    question: "the address feels unsafe",
    found: "Address that feels unsafe",
  },
];
const reason = (page: Page, code: string) => expect(page.locator("[data-reason]")).toHaveAttribute("data-reason", code);

for (const host of HOSTS) {
  test(`${new URL(host.url).port}: both ways of delivery, and a guide that is stopped`, async ({ page, browser }) => {
    test.setTimeout(90_000);
    const received: string[] = [];
    page.on("response", async (r) => received.push(JSON.stringify(r.headers()) + (await r.text().catch(() => ""))));
    const title = page.locator("#answer").getByRole("heading", { level: 2 });
    const task = (name: string) => page.getByRole("button", { name, exact: true }).click();
    const source = page.getByLabel("Source");
    await page.goto(host.url);

    await test.step("asking Swift", async () => {
      await task(host.task);
      await expect(title).toHaveText(host.guide);
      await expect(page.getByRole("note").first()).toBeVisible();
      await expectGoodScreen(page);
      await page.getByLabel("Language").selectOption("kn");
      await reason(page, "LANGUAGE_NOT_APPROVED");
      await expect(page.locator("#answer")).toContainText("Approved in: English");
      await page.getByLabel("Language").selectOption("en");
      await page.getByLabel(/own words/).fill(host.question);
      await page.getByRole("button", { name: "Ask", exact: true }).click();
      await expect(title).toHaveText(host.found);
    });
    await test.step("a role that the host claims", async () => {
      await task(host.restricted.task);
      await page.getByLabel("Signed in as").selectOption({ label: host.restricted.as });
      await reason(page, "RESTRICTED_ROLE");
      await page.getByLabel("Signed in as").selectOption({ index: host.restricted.as.startsWith("Trainee") ? 0 : 1 });
      await expect(title).toHaveText(host.restricted.guide);
    });
    await test.step("the signed package", async () => {
      await source.selectOption("current");
      await reason(page, "NO_APPROVED_MATCH"); // the restricted guide never left Swift
      await task(host.task);
      await expect(title).toHaveText(host.guide);
      await expect(page.locator("#answer")).toContainText("From the package on this server");
      await expectNoSidewaysScroll(page);
      await expectAccessible(page);
      await source.selectOption("expired");
      await reason(page, "expired");
      await expect(page.locator("#answer")).not.toContainText(host.guide);
    });
    await test.step("the subject expert stops the guide, and both ways follow", async () => {
      const sme = await (await browser.newContext()).newPage();
      await signIn(sme, "swift", "sme");
      await sme.getByRole("link", { name: "Clients" }).click();
      await sme.getByRole("button", { name: host.client }).click();
      await sme.getByRole("link", { name: "Guides", exact: true }).click();
      await sme.getByRole("link", { name: host.guide }).click();
      await sme.getByRole("button", { name: "Pause" }).click();
      const dialog = sme.getByRole("dialog");
      await dialog.getByRole("textbox").fill("Checking a report from the site");
      await dialog.getByRole("button", { name: "Pause" }).click();
      await expect(sme.getByRole("button", { name: "Resume" })).toBeVisible();
      try {
        await source.selectOption("");
        await reason(page, "WITHDRAWN");
        await source.selectOption("current");
        await expect(async () => {
          await task(host.task);
          await reason(page, "withdrawn_content");
        }).toPass({ timeout: 15_000 });
      } finally {
        await sme.getByRole("button", { name: "Resume" }).click();
        await expect(sme.getByRole("button", { name: "Pause" })).toBeVisible();
      }
    });
    // Nothing that reached the browser holds a key.
    expect(received.length).toBeGreaterThan(5);
    expect(received.join("\n")).not.toMatch(/sck_host_|claim_secret|x-swift/i);
  });
}
