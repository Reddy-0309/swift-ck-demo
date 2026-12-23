import { devices, expect, test } from "@playwright/test";
import { expectAccessible, expectNoSidewaysScroll, signIn } from "./support";

test.use({ ...devices["Galaxy S5"], viewport: { width: 320, height: 568 } });

test("a worker finds a guide in three taps on a small phone", async ({ page }) => {
  await signIn(page, "retail", "worker.hi");
  // 1, 2, 3: the lookup, the way to look, the guide.
  await page.getByRole("link", { name: "मार्गदर्शन खोजें" }).first().tap();
  await expectNoSidewaysScroll(page);
  await expectAccessible(page);
  await page.getByRole("button", { name: "काम", exact: true }).tap();
  await page.getByRole("link", { name: /fire exit/i }).first().tap();

  // There is no approved Hindi yet. The page says so and offers English, and never switches by itself.
  const alert = page.getByRole("alert");
  await expect(alert).toContainText("इस भाषा में स्वीकृत पाठ नहीं है");
  await expect(alert).toContainText("अपने सुपरवाइज़र से पूछें");
  await expectAccessible(page);
  await alert.getByRole("button", { name: "English" }).tap();
  const guide = page.getByRole("heading", { level: 2, name: /fire exit/i });
  await expect(guide).toHaveAttribute("lang", "en");
  await expect(page.getByRole("note").first()).toBeVisible();
  for (const card of await page.getByRole("note").all()) await expect(card).toContainText(/^(Warning|Do not)/);
  await expectNoSidewaysScroll(page);
  await expectAccessible(page);

  await page.getByRole("button", { name: "तेज़ रोशनी मोड" }).tap();
  await expectNoSidewaysScroll(page);
  await expectAccessible(page);
});

test("a question without an answer says what to do, and staff see it without a name", async ({ page, browser }) => {
  // Letters only: long numbers are masked before a question is stored.
  const word = String(Date.now()).replace(/\d/g, (d) => "abcdefghij".charAt(Number(d)));
  const question = `polish the brass bell ${word}`;
  await signIn(page, "logistics", "worker.kn");
  await page.getByRole("link", { name: "ಮಾರ್ಗದರ್ಶನ ಹುಡುಕಿ" }).first().tap();
  await page.locator("[name=query]").fill(question);
  await page.locator("form[role=search] button").tap();
  const alert = page.getByRole("alert");
  await expect(alert).toContainText("ಇದಕ್ಕೆ ಅನುಮೋದಿತ ಮಾರ್ಗದರ್ಶಿ ಇಲ್ಲ");
  await expect(alert).toContainText("ಮೇಲ್ವಿಚಾರಕರನ್ನು ಕೇಳಿ");
  expect(page.url()).not.toContain("brass");
  await expectNoSidewaysScroll(page);
  await expectAccessible(page);

  const staff = await (await browser.newContext({ viewport: { width: 1280, height: 800 } })).newPage();
  await signIn(staff, "swift", "designer");
  await staff.getByRole("link", { name: "Clients" }).click();
  await staff.getByRole("button", { name: /^Open Navdhara/ }).click();
  await staff.getByRole("link", { name: "Unanswered" }).click();
  const row = staff.getByRole("row").filter({ hasText: question });
  await expect(row).toContainText("No approved guide");
  await expect(row).not.toContainText("Manjunath");
  await expectAccessible(staff);
});
