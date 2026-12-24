import { readFileSync } from "node:fs";
import { expect, test } from "@playwright/test";
import { expectGoodScreen, signIn } from "./support";

test("a project manager compares clients and downloads the month", async ({ page }) => {
  await signIn(page, "swift", "pm");
  await expect(page.getByRole("navigation").first()).toBeVisible();
  await page.goto("/portfolio");
  await expect(page.getByRole("table").getByText("Navdhara Logistics", { exact: false })).toBeVisible();
  await expectGoodScreen(page);
  await page.goto("/usage");
  await expect(page.getByRole("heading", { name: /Navdhara Logistics/ })).toBeVisible();
  await expect(page.getByText("above the plan").first()).toBeVisible();
  await expectGoodScreen(page);
  const [file] = await Promise.all([page.waitForEvent("download"), page.getByRole("button", { name: "Download as CSV" }).click()]);
  expect(readFileSync(await file.path(), "utf8")).toContain("video_minutes");
});
