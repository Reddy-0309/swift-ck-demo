import { expect, test } from "@playwright/test";
import { expectGoodScreen, signIn } from "./support";

test("the learning lead sees what training changed, with what each figure means", async ({ page }) => {
  await signIn(page, "logistics", "lead");
  await expect(page.getByRole("navigation").first()).toBeVisible();
  await page.goto("/impact");
  await expect(page.getByText("Period:")).toBeVisible();
  await expectGoodScreen(page);
  await page.getByRole("link", { name: "Damaged parcels" }).click();
  await expect(page.getByRole("heading", { name: "Learning: what people know" })).toBeVisible();
  await expect(page.getByText(/do not prove that the training caused/)).toBeVisible();
  await expect(page.getByText("Parcels that arrive damaged")).toBeVisible();
  await expectGoodScreen(page);
  await page.goto("/impact?view=figures");
  await page.getByLabel("File", { exact: true }).setInputFiles({ name: "k.csv", mimeType: "text/csv", buffer: Buffer.from("code,month,value\nDAMAGE,2199-01,3\n") });
  await page.getByRole("button", { name: "Check the file" }).click();
  await expect(page.getByText(/This month has not started/)).toBeVisible();
  await expectGoodScreen(page);
});

test("a manager records what somebody does at work", async ({ page }) => {
  await signIn(page, "logistics", "manager");
  await expect(page.getByRole("navigation").first()).toBeVisible();
  await page.goto("/team");
  await expect(page.getByRole("heading", { level: 3 }).first()).toBeVisible();
  await expectGoodScreen(page);
  await page.getByRole("button", { name: /^Observe Tunga|^Observe Betwa/ }).first().click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByLabel("Did it").first()).toBeVisible();
  for (const choice of await dialog.getByLabel("Did it").all()) await choice.check();
  await expectGoodScreen(page);
  await dialog.getByRole("button", { name: "Save the observation" }).click();
  await expect(dialog).toBeHidden();
});
