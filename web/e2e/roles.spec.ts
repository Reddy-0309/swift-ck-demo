/** Every role opens every screen in its menu. The journeys of each role are in the other files; the administrator's is in admin.spec.ts. */
import { expect, test } from "@playwright/test";
import { everyScreen, signIn } from "./support";

const CLIENT = ["client.admin", "lead", "manager", "reviewer", "trainer", "worker.kn", "worker.ta"];
const SWIFT = ["sales", "finance", "pm", "designer", "qa", "sme", "bilingual", "hazard", "media", "analyst"];

for (const login of CLIENT) {
  test(`${login} can open every screen in the menu`, async ({ page }) => {
    test.setTimeout(90_000);
    await signIn(page, "logistics", login);
    expect((await everyScreen(page)).length).toBeGreaterThan(1);
  });
}

for (const login of SWIFT) {
  test(`${login} can open every screen in the menu, at home and in a client`, async ({ page }) => {
    test.setTimeout(120_000);
    await signIn(page, "swift", login);
    await everyScreen(page);
    await page.locator('#nav a[href="/clients"]').click();
    await page.getByRole("button", { name: /Navdhara/ }).click();
    await expect(page.getByText("Working in a client")).toBeVisible();
    expect((await everyScreen(page)).length).toBeGreaterThan(1);
  });
}
