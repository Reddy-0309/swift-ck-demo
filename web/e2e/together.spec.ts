/** A team and its client work on one project: messages, notes, waiting tasks, files, hours and lessons. */
import { expect, test, type Page } from "@playwright/test";
import { expectGoodScreen, signIn } from "./support";

test("the team and the client work together, and each sees only their side", async ({ browser }) => {
  test.setTimeout(240_000);
  const mark = String(Date.now());
  const visit = async (login: string) => {
    const page = await (await browser.newContext()).newPage();
    page.on("dialog", (d) => void d.accept());
    await signIn(page, "swift", login);
    await page.locator('#nav a[href="/clients"]').click();
    await page.getByRole("button", { name: /^Open Navdhara/ }).click();
    await expect(page.getByText("Working in a client")).toBeVisible();
    await page.locator('#nav a[href="/projects"]').click();
    await page.getByRole("link", { name: /^Damaged parcels/ }).click();
    return page;
  };
  const atClient = async () => {
    const page = await (await browser.newContext()).newPage();
    await signIn(page, "logistics", "reviewer");
    await page.locator('#nav a[href="/reviews/builds"]').click();
    await page.getByRole("link", { name: /^Damaged parcels/ }).click();
    return page;
  };
  const [pm, designer, qa, reader] = await Promise.all([visit("pm"), visit("designer"), visit("qa"), atClient()]);
  const dialog = (page: Page) => page.getByRole("dialog");
  const part = (page: Page, name: string) => page.getByRole("navigation", { name: "Parts of this page" }).getByRole("link", { name, exact: true }).click();

  await test.step("a message for the team stays with the team", async () => {
    await part(pm, "Messages");
    await pm.getByLabel("Message to the team").fill(`Only for us ${mark}`);
    await pm.getByRole("button", { name: "Send to the team" }).click();
    await expect(pm.getByText(`Only for us ${mark}`)).toBeVisible();
    await expectGoodScreen(pm);
    await pm.getByRole("link", { name: "The team and the client" }).click();
    await pm.getByLabel("Message that the client can read").fill(`For you ${mark}`);
    await pm.getByRole("button", { name: "Send to the client" }).click();
    await expect(pm.getByText(`For you ${mark}`)).toBeVisible();
    await reader.reload();
    await expect(reader.getByText(`For you ${mark}`)).toBeVisible();
    await expect(reader.getByText(`Only for us ${mark}`)).toHaveCount(0);
    await reader.getByLabel("Message to the project team").fill(`Thank you ${mark}`);
    await reader.getByRole("button", { name: "Send", exact: true }).click();
    await expect(reader.getByText(`Thank you ${mark}`)).toBeVisible();
    await expectGoodScreen(reader);
  });

  await test.step("notes become a task, and the client reads them once they are shared", async () => {
    await part(designer, "Meetings");
    await designer.getByRole("button", { name: "Write meeting notes" }).click();
    await dialog(designer).getByLabel("Meeting", { exact: true }).fill(`Call ${mark}`);
    await dialog(designer).getByLabel("What was decided").fill("The poster gets a bigger number.");
    await expectGoodScreen(designer);
    await dialog(designer).getByRole("button", { name: "Save the notes" }).click();
    await expect(dialog(designer)).toBeHidden();
    await part(pm, "Meetings");
    for (const name of ["Draw", "Print"]) {
      await pm.getByRole("button", { name: `Make a task: Call ${mark}` }).click();
      await dialog(pm).getByLabel("Task", { exact: true }).fill(`${name} ${mark}`);
      await dialog(pm).getByLabel("Due on").fill("2031-05-05");
      await dialog(pm).getByRole("button", { name: "Make a task" }).click();
      await expect(dialog(pm)).toBeHidden();
    }
    await designer.getByRole("button", { name: `Share with the client: Call ${mark}` }).click();
    await expect(designer.getByRole("button", { name: `Change: Call ${mark}` })).toHaveCount(0);
    await expectGoodScreen(designer);
    await reader.reload();
    await expect(reader.getByRole("heading", { name: `Call ${mark}` })).toBeVisible();
    await expect(reader.getByText(`Draw ${mark}`)).toHaveCount(0);
  });

  await test.step("one task waits for the other", async () => {
    await part(pm, "List");
    await pm.getByRole("table").getByRole("link").first().click();
    await pm.getByRole("button", { name: `Order: Print ${mark}` }).click();
    await dialog(pm).getByLabel(`Draw ${mark}`).check();
    await expectGoodScreen(pm);
    await dialog(pm).getByRole("button", { name: "Save changes" }).click();
    await expect(dialog(pm)).toBeHidden();
    await expect(pm.getByRole("checkbox", { name: `Print ${mark}` })).toBeDisabled();
    await pm.getByRole("button", { name: `Files (0): Draw ${mark}` }).click();
    await dialog(pm).getByLabel("Add a file").setInputFiles({ name: "brief.png", mimeType: "image/png", buffer: await pm.screenshot() });
    await dialog(pm).getByRole("button", { name: "Add the file" }).click();
    await expect(dialog(pm).getByText("brief.png")).toBeVisible({ timeout: 60_000 });
    const download = pm.waitForEvent("download");
    await dialog(pm).getByRole("button", { name: "Download: brief.png" }).click();
    expect((await download).suggestedFilename()).toBe("brief.png");
    await expectGoodScreen(pm);
    await dialog(pm).getByRole("button", { name: "Close" }).click();
    await expect(pm.getByRole("button", { name: `Files (1): Draw ${mark}` })).toBeVisible();
    await designer.reload();
    await part(designer, "Timeline");
    await expect(designer.getByRole("table", { name: "Timeline" }).getByRole("row", { name: new RegExp(`Print ${mark}`) })).toContainText(`Draw ${mark}`);
    await expectGoodScreen(designer);
    await pm.getByRole("checkbox", { name: `Draw ${mark}` }).click();
    await expect(pm.getByRole("checkbox", { name: `Print ${mark}` })).toBeEnabled();
  });

  await test.step("people write their own hours, and the project manager sees them", async () => {
    await part(designer, "Hours");
    await designer.getByRole("button", { name: "Write down hours" }).click();
    await dialog(designer).getByLabel("Hours", { exact: true }).fill("0.25");
    await dialog(designer).getByLabel("Task").selectOption({ label: `Draw ${mark}` });
    await expectGoodScreen(designer);
    await dialog(designer).getByRole("button", { name: "Write down hours" }).click();
    await expect(dialog(designer)).toBeHidden();
    await expect(designer.getByRole("table").getByText(`Draw ${mark}`)).toBeVisible();
    await pm.goBack();
    await part(pm, "Hours");
    await expect(pm.getByRole("table", { name: "Hours and estimates, all months" }).getByText(`Draw ${mark}`)).toBeVisible();
    await expectGoodScreen(pm);
    await designer.getByRole("row", { name: new RegExp(`Draw ${mark}`) }).getByRole("button", { name: /^Remove/ }).click();
    await expect(designer.getByText(`Draw ${mark}`)).toHaveCount(0);
  });

  await test.step("a second person checks a lesson, and then a search finds the copy", async () => {
    await part(designer, "Lessons");
    await designer.getByRole("button", { name: "Write a lesson" }).click();
    await dialog(designer).getByLabel("Lesson", { exact: true }).fill(`Big numbers ${mark}`);
    await dialog(designer).getByLabel("What happened").fill("Nobody could read the number at Navdhara.");
    await dialog(designer).getByLabel("What to do next time").fill("Print one page first.");
    await dialog(designer).getByRole("button", { name: "Write a lesson" }).click();
    await expect(dialog(designer)).toBeHidden();
    await part(qa, "Lessons");
    await qa.getByRole("button", { name: `Copy for everybody at Swift: Big numbers ${mark}` }).click();
    await dialog(qa).getByRole("checkbox").check();
    await dialog(qa).getByRole("button", { name: "Copy it" }).click();
    await expect(dialog(qa).getByText(/^The text contains the client's name/)).toBeVisible();
    await expectGoodScreen(qa);
    await dialog(qa).getByRole("button", { name: "Close" }).click();
    await designer.getByRole("button", { name: `Change: Big numbers ${mark}` }).click();
    await dialog(designer).getByLabel("What happened").fill("Nobody could read the number.");
    await dialog(designer).getByRole("button", { name: "Save changes" }).click();
    await expect(dialog(designer)).toBeHidden();
    await qa.reload();
    await qa.getByRole("button", { name: `Copy for everybody at Swift: Big numbers ${mark}` }).click();
    await dialog(qa).getByRole("checkbox").check();
    await dialog(qa).getByRole("button", { name: "Copy it" }).click();
    await expect(dialog(qa)).toBeHidden();
    await qa.locator('#nav a[href="/past-work"]').click();
    await qa.getByLabel("Words").fill(`numbers ${mark}`);
    await qa.getByRole("button", { name: "Search" }).click();
    await expect(qa.getByRole("listitem").filter({ hasText: `Big numbers ${mark}` })).toHaveCount(2);
    await expectGoodScreen(qa);
    await qa.getByRole("button", { name: `Withdraw: Big numbers ${mark}` }).click();
    await expect(qa.getByRole("listitem").filter({ hasText: `Big numbers ${mark}` })).toHaveCount(1);
  });
});
