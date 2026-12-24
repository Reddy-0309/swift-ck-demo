import { expect, test, type Browser, type Page } from "@playwright/test";
import { expectGoodScreen, signIn } from "./support";

const link = (page: Page, name: string) => page.getByRole("navigation").first().getByRole("link", { name, exact: true });
const button = (page: Page, name: string) => page.getByRole("button", { name, exact: true });

async function staff(browser: Browser, login: string, client: RegExp): Promise<Page> {
  const page = await (await browser.newContext()).newPage();
  await signIn(page, "swift", login);
  await link(page, "Clients").click();
  await page.getByRole("button", { name: client }).click();
  await expect(page.getByText("Working in a client")).toBeVisible();
  page.on("dialog", (d) => void d.accept());
  return page;
}

test("a worker practises with help, then alone, and sees why, in Kannada", async ({ page }) => {
  await signIn(page, "logistics", "worker.kn");
  await link(page, "ಅಭ್ಯಾಸ").click();
  await expect(page.getByRole("heading", { name: "Damaged parcel at pickup" })).toBeVisible();
  await expectGoodScreen(page);

  await page.getByRole("button", { name: "ಸಹಾಯದೊಂದಿಗೆ: Damaged parcel at pickup" }).click();
  await button(page, "ಸುಳಿವು ತೋರಿಸಿ").click();
  await expect(page.getByText("Think about who must explain")).toBeVisible();
  await expectGoodScreen(page);
  await button(page, "Pause the pickup in the app").click();
  await expect(page.getByText("you have time to look")).toBeVisible();
  // By keyboard: the focus is already at the new part.
  await page.keyboard.press("Tab");
  await page.keyboard.press("Tab");
  await expect(button(page, "Leave the tear as it is, take two photos and fill in the form")).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page.getByText("ನಿಮ್ಮ ಅಂಕ 100%")).toBeVisible();
  await expect(page.getByText("Do not repair or re-tape the packaging yourself.")).toBeVisible();
  await expectGoodScreen(page);

  await button(page, "ನೀವೇ ಸ್ವತಃ").click();
  await expect(page.getByText("the corner of a box is crushed")).toBeVisible();
  await expect(button(page, "ಸುಳಿವು ತೋರಿಸಿ")).toBeHidden();
  await button(page, "Accept it, because the sender cannot wait").click();
  await expect(page.getByText("ನಿಮ್ಮ ಅಂಕ 0%")).toBeVisible();
  await expect(page.getByText("ನೀವು ಇದಕ್ಕೆ ವಿರುದ್ಧವಾಗಿ ಮಾಡಿದ್ದೀರಿ. ಆಯ್ಕೆ 1 ರಿಂದ ನಿರ್ಧಾರವಾಯಿತು.")).toBeVisible();
  await page.getByRole("link", { name: "Damaged packaging at pickup" }).first().click();
  // Nothing is approved in Kannada, so the guide says so and offers the language it does have.
  await expect(page.getByText("ಈ ಭಾಷೆಯಲ್ಲಿ ಅನುಮೋದಿತ ಪಠ್ಯ ಇಲ್ಲ.", { exact: false })).toBeVisible();
  await page.getByRole("main").getByRole("button", { name: "English" }).first().click();
  await expect(page.getByRole("heading", { name: "Damaged packaging at pickup" })).toBeVisible();
});

test("a designer writes a scenario and somebody else approves it", async ({ browser }) => {
  test.setTimeout(120_000);
  const store = /^Open Suvarna/;
  const [designer, sme] = await Promise.all([staff(browser, "designer", store), staff(browser, "sme", store)]);
  const title = `Blocked exit ${String(Date.now())}`;
  await link(designer, "Scenarios").click();
  await button(designer, "New scenario").click();
  const form = designer.getByRole("dialog");
  await form.getByLabel("Title").fill(title);
  await form.getByLabel("Code").fill(`EXIT-${String(Date.now())}`);
  await form.getByRole("button", { name: "Create the scenario" }).click();
  await expect(designer.getByText("Choose the first scene.")).toBeVisible();

  await designer.getByLabel("Situation").fill("Boxes stand in front of the fire exit.");
  await button(designer, "Add a rule").click();
  const rule = designer.getByRole("region", { name: "Rule 1" });
  await rule.getByLabel("What must be shown").fill("Keep the exit free");
  await rule.getByLabel("Approved guide").selectOption({ label: "Daily fire exit and extinguisher check" });
  await rule.getByLabel("Words that say so").selectOption({ label: "Do not: Do not lock or block a fire exit at any time." });
  await button(designer, "Add a scene").click();
  await designer.getByLabel("What happens in this scene").fill("A delivery is due in five minutes.");
  for (const [n, text, outcome, effect] of [
    [1, "Move the boxes now", "The way out is free again.", "Meets the rule"],
    [2, "Leave them until the delivery is done", "Nobody could get out in a fire.", "Breaks the rule"],
  ] as const) {
    await designer.getByRole("button", { name: "Add a choice" }).click();
    const choice = designer.getByRole("region", { name: `Scene 1, Choice ${String(n)}` });
    await choice.getByLabel("What a person can do").fill(text);
    await choice.getByLabel("What comes of it, and why").fill(outcome);
    await choice.getByLabel("Keep the exit free").selectOption({ label: effect });
  }
  await button(designer, "Save changes").click();
  await expect(designer.getByText("Nothing is missing.")).toBeVisible();
  await expectGoodScreen(designer);
  await button(designer, "Try it").click();
  await button(designer, "Start the try").click();
  await button(designer, "Move the boxes now").click();
  await expect(designer.getByText("Your score is 100%")).toBeVisible();
  await button(designer, "Close").click();
  await button(designer, "Send for review").click();
  await expect(button(designer, "Take it back")).toBeVisible();
  await expect(button(designer, "Approve and publish")).toBeHidden();

  await link(sme, "Scenarios").click();
  await expectGoodScreen(sme);
  await sme.getByRole("link", { name: title }).click();
  await expect(sme.getByText("Do not lock or block a fire exit at any time.")).toBeVisible();
  await expectGoodScreen(sme);
  await button(sme, "Approve and publish").click();
  await expect(sme.getByText("Approved by")).toBeVisible();

  await link(sme, "Readiness").click();
  await expect(sme.getByText("What the words mean")).toBeVisible();
  await expectGoodScreen(sme);
});
