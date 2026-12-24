import { readFileSync } from "node:fs";
import { expect, test } from "@playwright/test";
import { expectGoodScreen, signIn } from "./support";

test("somebody gets a copy of their own data", async ({ page }) => {
  await signIn(page, "retail", "worker.kn");
  await expect(page.getByRole("navigation").first()).toBeVisible();
  await page.goto("/account");
  await page.getByRole("button", { name: "ಪ್ರತಿ ಪಡೆಯಿರಿ" }).click();
  const button = page.getByRole("button", { name: "ಪ್ರತಿಯನ್ನು ಡೌನ್‌ಲೋಡ್ ಮಾಡಿ" }).first();
  await expect(button).toBeVisible({ timeout: 20_000 });
  await expectGoodScreen(page);
  const [file] = await Promise.all([page.waitForEvent("download"), button.click()]);
  expect(readFileSync(await file.path()).subarray(0, 2).toString()).toBe("PK");
});

test("a client administrator sees requests and people under 18", async ({ page }) => {
  await signIn(page, "retail", "client.admin");
  await expect(page.getByRole("navigation").first()).toBeVisible();
  await page.goto("/privacy");
  await expect(page.getByRole("button", { name: /^Answer Imran/ }).first()).toBeVisible();
  await expectGoodScreen(page);
  await page.getByRole("link", { name: "Under 18" }).click();
  await expect(page.getByRole("button", { name: "End consent for Asha (demo)" })).toBeVisible();
  await expectGoodScreen(page);
  await page.getByRole("button", { name: "Record consent for Dev (demo)" }).click();
  await expect(page.getByRole("dialog").getByText("Sample text for the demo.")).toBeVisible();
  await expectGoodScreen(page);
});
