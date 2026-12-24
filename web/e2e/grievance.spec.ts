import { expect, test } from "@playwright/test";
import { expectGoodScreen, signIn } from "./support";

test("somebody complains without an account, staff answer, and the code opens the answer", async ({ page, browser }) => {
  const text = `The guide is wrong ${Date.now()}`;
  await page.goto("/complaint");
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await expectGoodScreen(page);
  await page.getByLabel("What happened?").fill(text);
  await page.getByLabel("Organisation code (optional)").first().fill("retail");
  await page.getByRole("button", { name: "Send the complaint" }).click();
  const code = (await page.getByRole("status").locator("bdi").textContent()) ?? "";
  expect(code).toMatch(/^[A-Z2-7]{4}(-[A-Z2-7]{4}){3}$/);
  await expectGoodScreen(page);

  const staff = await (await browser.newContext()).newPage();
  await signIn(staff, "retail", "client.admin");
  await expect(staff.getByRole("navigation").first()).toBeVisible();
  await staff.goto("/grievances");
  await expect(staff.getByText("72 hours", { exact: false }).first()).toBeVisible();
  await expect(staff.getByRole("table")).toBeVisible();
  await expectGoodScreen(staff);
  // The newest open complaint is the last open one.
  const open = staff.getByRole("row").filter({ hasText: "Wrong or unsafe guidance" }).filter({ hasText: "New" });
  await open.last().getByRole("link").click();
  await expect(staff.getByText(text)).toBeVisible();
  await expectGoodScreen(staff);
  await staff.getByLabel("What you decided, and what happens now").fill("The guide is corrected.");
  await staff.getByRole("button", { name: "Send and close" }).click();
  await expect(staff.getByText("Closed (The complaint is right)")).toBeVisible();

  await page.getByLabel("Your code").fill(code);
  await page.getByLabel("Organisation code (optional)").last().fill("retail");
  await page.getByRole("button", { name: "Open", exact: true }).click();
  await expect(page.getByText("The guide is corrected.")).toBeVisible();
  await expect(page.getByText("You were right")).toBeVisible();
});

test("the public form works from right to left", async ({ page }) => {
  await page.goto("/complaint");
  await page.getByRole("combobox").first().selectOption("ar");
  await expect(page.locator("html")).toHaveAttribute("dir", "rtl");
  await expectGoodScreen(page);
});

test("a worker sees the answer to their complaint in their account", async ({ page }) => {
  await signIn(page, "retail", "worker.hi");
  await expect(page.getByRole("navigation").first()).toBeVisible();
  await page.goto("/account");
  await expect(page.getByText("Which phone do you use?", { exact: false })).toBeVisible();
  await expectGoodScreen(page);
});
