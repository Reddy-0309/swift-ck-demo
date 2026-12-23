import { expect, test } from "@playwright/test";
import { expectAccessible, expectGoodScreen, expectNoSidewaysScroll, signIn } from "./support";

for (const [code, name, title] of [
  ["en", "English", "Sign in"],
  ["kn", "ಕನ್ನಡ", "ಸೈನ್ ಇನ್"],
  ["ar", "العربية", "تسجيل الدخول"],
] as const) {
  test(`sign-in in ${code} is accessible and fits a 320 px phone`, async ({ page }) => {
    const blocked: string[] = [];
    page.on("console", (m) => {
      if (m.text().includes("Content Security Policy")) blocked.push(m.text());
    });
    await page.setViewportSize({ width: 320, height: 640 });
    await page.goto("/");
    await page.getByRole("button", { name, exact: true }).click();
    await expect(page.getByRole("heading", { level: 1 })).toContainText(title);
    await expect(page.locator("html")).toHaveAttribute("lang", code);
    await expect(page.locator("html")).toHaveAttribute("dir", code === "ar" ? "rtl" : "ltr");
    await expectNoSidewaysScroll(page);
    await expectAccessible(page);
    for (const box of await page.locator("button, a, input:not([type=checkbox])").all()) {
      expect((await box.boundingBox())?.height).toBeGreaterThanOrEqual(44);
    }
    expect(blocked).toEqual([]);
  });
}

test("a worker signs in with the keyboard, stays signed in after a reload and signs out", async ({ page, context }) => {
  await page.goto("/");
  await page.locator("[name=org]").focus();
  await page.keyboard.type("retail");
  await page.keyboard.press("Tab");
  await page.keyboard.type("worker.kn");
  await page.keyboard.press("Tab");
  await page.keyboard.type(process.env.E2E_PASSWORD ?? "");
  await page.keyboard.press("Enter");
  await expect(page.locator("html")).toHaveAttribute("lang", "kn");
  await expect(page.getByRole("navigation")).toBeVisible();
  await expectAccessible(page);

  const stored = await page.evaluate(() => [window.localStorage.length, window.sessionStorage.length, document.cookie]);
  expect(stored).toEqual([0, 0, ""]);
  const [cookie] = await context.cookies();
  expect(cookie).toMatchObject({ httpOnly: true, secure: true, sameSite: "Lax" });

  await page.reload();
  await expect(page.getByRole("navigation")).toBeVisible();
  await page.locator("header button").last().click();
  await expect(page.locator("[name=password]")).toBeVisible();
  await page.reload();
  await expect(page.locator("[name=password]")).toBeVisible();
});

test("a session can be ended from another device", async ({ browser }) => {
  const [first, second] = await Promise.all([browser.newContext(), browser.newContext()]);
  const [a, b] = await Promise.all([first.newPage(), second.newPage()]);
  await Promise.all([signIn(a, "healthcare", "reviewer"), signIn(b, "healthcare", "reviewer")]);
  await expect(b.getByRole("navigation")).toBeVisible();
  await a.getByRole("link", { name: "Account" }).click();
  await expectAccessible(a);
  // Earlier runs can leave other sessions, so end them all.
  const end = a.getByRole("button", { name: "Sign out this device" });
  await expect(end.first()).toBeVisible();
  while ((await end.count()) > 0) {
    const before = await end.count();
    await end.first().click();
    await expect(end).toHaveCount(before - 1);
  }
  await b.getByRole("link", { name: "Account" }).click();
  await expect(b.getByText("Your session has ended. Sign in again.")).toBeVisible();
  await Promise.all([first.close(), second.close()]);
});

test("the screens a worker uses work from right to left", async ({ page }) => {
  await signIn(page, "egov", "worker.ta");
  await expect(page.getByRole("navigation")).toBeVisible();
  await expectGoodScreen(page);
  await page.goto("/account");
  const language = page.locator("select");
  await language.selectOption("ar");
  await expect(page.locator("html")).toHaveAttribute("dir", "rtl");
  await expectGoodScreen(page);
  await page.goto("/");
  await expect(page.getByRole("navigation")).toBeVisible();
  await expect(page.locator("html")).toHaveAttribute("dir", "rtl");
  await expectGoodScreen(page);
  await page.goto("/account");
  await language.selectOption("ta");
  await expect(page.locator("html")).toHaveAttribute("lang", "ta");
});

test("asking for a new password and setting up an authenticator are accessible", async ({ page }) => {
  await page.goto("/forgot");
  await expect(page.locator("[name=login]")).toBeVisible();
  await expectGoodScreen(page);
  await signIn(page, "logistics", "lead");
  await page.getByRole("link", { name: "My account" }).click();
  await page.getByRole("button", { name: "Turn on" }).click();
  await expect(page.getByRole("dialog").getByRole("img")).toBeVisible();
  await expectGoodScreen(page);
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Turn on" })).toBeFocused();
});
