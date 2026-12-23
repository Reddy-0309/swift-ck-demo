import { expect, test, type Page } from "@playwright/test";
import { expectGoodScreen, signIn } from "./support";

/** A Swift person signs in and opens one demo client. */
async function workIn(page: Page, login: string, client: RegExp) {
  await signIn(page, "swift", login);
  await page.getByRole("link", { name: "Clients" }).click();
  await page.getByRole("button", { name: client }).click();
  await expect(page.getByText("Working in a client")).toBeVisible();
}

const manual = (id: string) => `Document ID: ${id}
Title: Press line checks
Escalation route: Shift leader on radio channel 4

# Clearing a jam on the press
Task ID: T-JAM
1. Press the red stop button on panel P-7.
2. Wait 30 s until the drum stands still.
3. Remove the jam with the hook, from the front only.
Warning: Do not reach into the drum while the lamp is lit.
`;

const dialog = (page: Page) => page.getByRole("dialog");

test("a manual becomes a guide, is reviewed by keyboard, published, read and withdrawn", async ({ browser }) => {
  test.setTimeout(120_000);
  const client = /^Open Tungabhadra/;
  const [author, sme, hazard, media] = await Promise.all(
    ["designer", "sme", "hazard", "media"].map(async (login) => {
      const page = await (await browser.newContext()).newPage();
      await workIn(page, login, client);
      return page;
    }),
  );
  if (!author || !sme || !hazard || !media) throw new Error("no pages");
  const id = `E2E-${Date.now()}`;

  await author.getByRole("link", { name: "Documents", exact: true }).click();
  await author.getByRole("button", { name: "Add document" }).click();
  await expectGoodScreen(author);
  await dialog(author).getByLabel("File").setInputFiles({ name: "press.md", mimeType: "text/markdown", buffer: Buffer.from(manual(id)) });
  await dialog(author).getByLabel("Title").fill("Press line checks");
  await dialog(author).getByLabel("Document number").fill(id);
  await dialog(author).getByRole("button", { name: "Add document" }).click();
  await author.getByRole("button", { name: "Draft guides" }).click();
  await expect(author.getByText("Done", { exact: true })).toBeVisible();
  await expectGoodScreen(author);

  await author.getByRole("link", { name: "Guides", exact: true }).click();
  await author.getByLabel("Show").selectOption({ label: "Not finished" });
  await expectGoodScreen(author);
  await author.getByRole("link", { name: "Clearing a jam on the press" }).first().click();
  const third = author.getByLabel("Text of block 3");
  await third.focus();
  await expect(author.locator("mark")).toHaveText("3. Remove the jam with the hook, from the front only.");
  await expectGoodScreen(author);
  const address = new URL(author.url()).pathname;

  await test.step("two people edit one draft and nothing is lost", async () => {
    const other = await author.context().newPage();
    await other.goto(address);
    await other.getByLabel("Text of block 1").fill("Press the red stop button on panel P-7 firmly.");
    await other.getByLabel("Text of block 3").fill("Remove the jam with the long hook, from the front only.");
    await other.getByRole("button", { name: "Save changes" }).click();
    await expect(other.getByRole("status").filter({ hasText: "Changes saved" })).toBeVisible();
    await third.fill("Remove the jam with the hook. Stay at the front.");
    await author.getByRole("button", { name: "Save changes" }).click();
    await expect(dialog(author)).toContainText("Remove the jam with the long hook, from the front only.");
    await expectGoodScreen(author);
    await dialog(author).getByRole("radio", { name: /Yours/ }).focus();
    await author.keyboard.press("Space");
    await dialog(author).getByRole("button", { name: "Continue with this" }).press("Enter");
    await expect(dialog(author)).toHaveCount(0);
    await expect(author.getByLabel("Text of block 1")).toHaveValue("Press the red stop button on panel P-7 firmly.");
    await expect(third).toHaveValue("Remove the jam with the hook. Stay at the front.");
    await expect(author.getByText("You have changes that are not saved.")).toHaveCount(0);
    await other.close();
  });

  await author.getByRole("button", { name: "Move block 3 up" }).press("Enter");
  await expect(author.getByRole("button", { name: "Move block 2 up" })).toBeFocused();
  await author.getByRole("button", { name: "Move block 2 down" }).press("Enter");
  await expect(author.getByText("You have changes that are not saved.")).toHaveCount(0);
  await author.getByRole("button", { name: "Submit for review" }).click();
  await expect(author.getByText("You worked on this text, so someone else reviews it.")).toBeVisible();

  await test.step("the subject expert reviews with the keyboard only", async () => {
    await sme.getByRole("link", { name: "Reviews", exact: true }).press("Enter");
    await expect(sme.getByRole("table")).toBeVisible();
    await expectGoodScreen(sme);
    await sme.goto(address);
    await sme.getByRole("button", { name: /Block 2: Show passage/ }).focus();
    await expect(sme.locator("mark")).toHaveText("2. Wait 30 s until the drum stands still.");
    await expectGoodScreen(sme);
    await sme.keyboard.press("Tab");
    await expect(sme.getByRole("button", { name: /Block 3: Show passage/ })).toBeFocused();
    await sme.getByLabel("Add comment").focus();
    await sme.keyboard.type("Clear and short.");
    await sme.keyboard.press("Tab");
    await sme.keyboard.press("Enter");
    await expect(sme.getByText("Clear and short.")).toBeVisible();
    await sme.getByRole("button", { name: "Approve", exact: true }).press("Enter");
    await expect(sme.getByText("Next: Hazard check")).toBeVisible();
  });

  await hazard.goto(address);
  await hazard.getByRole("button", { name: "Approve", exact: true }).click();
  await expect(hazard.getByText("Every approval is in place. A subject expert can publish it.")).toBeVisible();
  await sme.reload();
  await sme.getByRole("button", { name: "Publish", exact: true }).click();
  await expect(dialog(sme).getByText(/first version/i)).toBeVisible();
  await expectGoodScreen(sme);
  await dialog(sme).getByRole("button", { name: "Publish", exact: true }).click();
  await expect(sme.getByText("Published", { exact: true })).toBeVisible();

  await test.step("a diagram needs rights, and is shown only from the storage address", async () => {
    await media.getByRole("link", { name: "Rights", exact: true }).click();
    await media.getByRole("button", { name: "Add rights record" }).click();
    await dialog(media).getByLabel("What it covers").fill(`Plant photos ${id}`);
    await dialog(media).getByLabel("Who owns it").fill("Tungabhadra Engineering");
    await dialog(media).getByLabel("What we may do with it").fill("Made for this project");
    await expectGoodScreen(media);
    await dialog(media).getByRole("button", { name: "Add rights record" }).click();
    await expect(dialog(media)).toHaveCount(0);
    await expectGoodScreen(media);
    await media.goto(address);
    await media.getByRole("link", { name: "Audio, slides and diagrams" }).click();
    await media.getByRole("button", { name: "Add media" }).click();
    await dialog(media).getByLabel("Kind").selectOption({ label: "Diagram" });
    await dialog(media).getByLabel("Title").fill("Press panel");
    await dialog(media).getByLabel("Picture (PNG").setInputFiles({ name: "panel.png", mimeType: "image/png", buffer: await media.screenshot() });
    await dialog(media).getByRole("button", { name: "Add label" }).click();
    await dialog(media).getByLabel("Label 1", { exact: true }).fill("Stop button P-7");
    await dialog(media).getByLabel("Across, 1").fill("25");
    await expectGoodScreen(media);
    await dialog(media).getByRole("button", { name: "Add media" }).click();
    const picture = media.getByRole("img", { name: "Press panel" });
    await expect(picture).toBeVisible();
    await expect.poll(() => picture.evaluate((e: HTMLImageElement) => e.naturalWidth)).toBeGreaterThan(0);
    await expect(media.getByText("You made this, so someone else approves it.")).toBeVisible();
    await expectGoodScreen(media);
  });

  await sme.getByRole("link", { name: "See it as a worker does" }).click();
  await expect(sme.getByRole("heading", { name: "As a worker sees it" })).toBeVisible();
  await expect(sme.getByText("Wait 30 s until the drum stands still.")).toBeVisible();
  await expect(sme.getByText(`Source: ${id}, revision 1`)).toBeVisible();
  await expectGoodScreen(sme);
  await sme.getByLabel("Language").selectOption("kn");
  await expect(sme.getByRole("alert")).toContainText("There is no approved text in this language.");

  await sme.goto(address);
  await sme.getByRole("button", { name: "Withdraw", exact: true }).click();
  await dialog(sme).getByLabel("Reason").fill("The press was replaced");
  await dialog(sme).getByRole("button", { name: "Withdraw", exact: true }).click();
  await expect(sme.getByText("Reason given: The press was replaced")).toBeVisible();
  const key = await sme.locator("bdi").filter({ hasText: id.toLowerCase() }).first().innerText();
  await sme.goto(`/preview/${key}`);
  await expect(sme.getByRole("alert")).toContainText("This guide was withdrawn.");
});

test("an Arabic translation is written from right to left beside its source", async ({ page }) => {
  await workIn(page, "bilingual", /^Open Navdhara/);
  await page.getByRole("link", { name: "Guides", exact: true }).click();
  await page.getByRole("link", { name: "Address mismatch at pickup" }).click();
  const arabic = page.getByRole("link", { name: "العربية" });
  await expect(page.getByRole("heading", { name: "Translations" })).toBeVisible();
  if ((await arabic.count()) === 0) {
    await page.getByLabel("Translate into").selectOption("ar");
    await page.getByRole("button", { name: "Start translation" }).click();
  } else await arabic.click();
  const field = page.getByLabel(/^Block 1 in/);
  await expect(field).toHaveCSS("direction", "rtl");
  await field.fill("اتصل على 112 واذكر الرمز SOP-DL-014.");
  const code = page.locator('[lang="ar"] bdi', { hasText: "SOP-DL-014" });
  await expect(code).toBeVisible();
  await expect(page.getByText("Needs native review")).toBeVisible();
  await expectGoodScreen(page);
});
