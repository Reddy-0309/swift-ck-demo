import { expect, test, type Page } from "@playwright/test";
import { expectGoodScreen, signIn } from "./support";

const stored = (page: Page) =>
  page.evaluate(async () => {
    const db = await new Promise<IDBDatabase>((resolve) => {
      const r = indexedDB.open("swift-field");
      r.onsuccess = () => resolve(r.result);
    });
    const count = await new Promise<number>((resolve) => {
      const r = db.transaction("texts").objectStore("texts").count();
      r.onsuccess = () => resolve(r.result);
    });
    db.close();
    return { count, caches: (await caches.keys()).length };
  });

test("a worker reads a guide without a connection, and signing out leaves nothing", async ({ page, context }) => {
  await signIn(page, "logistics", "worker.kn");
  await expect(page.getByRole("navigation").first()).toBeVisible();
  await page.goto("/field");
  // No guide of this client is approved in Kannada, so the worker chooses the English ones.
  await page.getByLabel("ಮಾರ್ಗದರ್ಶಿಗಳ ಭಾಷೆ").selectOption("en");
  await page.getByRole("button", { name: "ಈ ಫೋನ್‌ನಲ್ಲಿ ಇರಿಸಿ" }).click();
  await expect(page.getByRole("button", { name: "ಈಗ ಪರಿಶೀಲಿಸಿ" })).toBeEnabled({ timeout: 20_000 });
  await expect.poll(async () => (await stored(page)).count).toBeGreaterThan(1);
  await expect.poll(async () => (await stored(page)).caches).toBe(1);
  // The app has to be complete before the connection goes.
  await page.evaluate(() => navigator.serviceWorker.ready);
  await expectGoodScreen(page);

  await context.setOffline(true);
  await page.goto("/field");
  await expect(page.getByText(/ಸಂಪರ್ಕವಿಲ್ಲ/)).toBeVisible();
  await expectGoodScreen(page);
  const guides = page.getByRole("region").or(page.locator("main")).getByRole("link");
  const title = await guides.first().innerText();
  await guides.first().click();
  await expect(page.getByRole("heading", { level: 2, name: title })).toBeVisible();
  await expect(page.locator("main").getByText("1.", { exact: true })).toBeVisible();
  await expectGoodScreen(page);
  // Kannada letters come from the font on the phone.
  expect(await page.evaluate(() => document.fonts.check('16px "Noto Sans Kannada Variable"', "ಕ"))).toBe(true);

  await page.getByRole("button", { name: "ಸೈನ್ ಔಟ್" }).click();
  await expect(page.getByRole("button", { name: "ಈಗ ಪರಿಶೀಲಿಸಿ" })).toHaveCount(0);
  await expect.poll(() => stored(page)).toEqual({ count: 0, caches: 0 });

  // The open page tells the service as soon as the connection is back, so listen before that.
  const goodbye = page.waitForResponse((r) => r.url().endsWith("/api/auth/logout"));
  await context.setOffline(false);
  await page.goto("/field");
  expect((await goodbye).status()).toBe(204);
  await expect(page.locator("[name=password]")).toBeVisible();
});
