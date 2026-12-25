/** An application goes to a test address, a test run finds a defect, and only a newer version closes it. */
import { expect, test, type Page } from "@playwright/test";
import { expectGoodScreen, signIn } from "./support";

test("a defect is found in a test run and closed on a newer version", async ({ browser }) => {
  test.setTimeout(240_000);
  const name = `Test app ${String(Date.now())}`;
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
  const [pm, designer, qa] = await Promise.all([visit("pm"), visit("designer"), visit("qa")]);
  const dialog = (page: Page) => page.getByRole("dialog");
  const build = async (version: string) => {
    await designer.getByRole("button", { name: "Add build" }).click();
    const form = dialog(designer);
    await form.getByLabel("Test address", { exact: true }).fill("https://parcels.example.com/test");
    await form.getByLabel("Version", { exact: true }).fill(version);
    await expectGoodScreen(designer);
    await form.locator("button[type=submit]").click();
    await expect(form).toBeHidden();
  };

  await test.step("the application gets a build", async () => {
    await pm.getByRole("button", { name: "Add deliverable" }).click();
    await dialog(pm).getByLabel("Title").fill(name);
    await dialog(pm).getByLabel("Kind", { exact: true }).selectOption("application");
    await dialog(pm).locator("button[type=submit]").click();
    await expect(dialog(pm)).toBeHidden();
    await designer.reload();
    await designer.getByRole("link", { name }).click();
    await build("1.0.0");
  });

  await test.step("QA tests it and finds a defect", async () => {
    await qa.reload();
    await qa.getByRole("link", { name }).click();
    await qa.getByRole("link", { name: "Tests and defects" }).click();
    await expect(qa.getByText("Write the test cases first.")).toBeVisible();
    await qa.getByRole("button", { name: "Add a test case" }).click();
    await dialog(qa).getByLabel("What is tested").fill("Send a report without a connection");
    await dialog(qa).getByLabel("Steps").fill("1. Switch the connection off\n2. Send a report");
    await dialog(qa).getByLabel("What should happen").fill("It is kept and sent later.");
    await expectGoodScreen(qa);
    await dialog(qa).getByRole("button", { name: "Add a test case" }).click();
    await qa.getByRole("button", { name: "Start a test run" }).click();
    await dialog(qa).getByLabel("Device and browser").fill("Low-cost phone, Chrome");
    await dialog(qa).getByRole("button", { name: "Start a test run" }).click();
    await qa.getByLabel("Result of test case 1").selectOption("failed");
    await qa.getByLabel("What happened").fill("The report is gone.");
    await qa.getByLabel("What is wrong").fill("Report is lost without a connection");
    await qa.getByLabel("How to see it").fill("Switch the connection off and send.");
    await qa.getByLabel("Severity").selectOption("critical");
    const picture = await qa.screenshot();
    await qa.getByLabel("Pictures").setInputFiles({ name: "screen.png", mimeType: "image/png", buffer: picture });
    await expectGoodScreen(qa);
    await qa.getByRole("button", { name: /^Save the result/ }).click();
    await expect(qa.getByText("0 left")).toBeVisible({ timeout: 60_000 });
    await qa.getByRole("button", { name: "Finish the run" }).click();
    await expect(qa.getByText(/Nothing in it changes any more/)).toBeVisible();
    await expectGoodScreen(qa);
  });

  await test.step("the project manager plans it, and the designer fixes it", async () => {
    await qa.getByRole("link", { name: /^Tests and defects/ }).click();
    await qa.getByRole("link", { name: "Report is lost without a connection" }).click();
    await expect(qa.getByRole("img", { name: "Picture 1 of the defect" })).toBeVisible();
    const address = qa.url();
    for (const page of [pm, designer]) {
      const path = new URL(address).pathname;
      if (page === pm) await page.getByRole("link", { name }).click();
      await page.getByRole("link", { name: "Tests and defects" }).click();
      await page.locator(`a[href="${path}"]`).click();
    }
    await pm.getByRole("button", { name: "Make it a task" }).click();
    await expectGoodScreen(pm);
    await dialog(pm).getByRole("button", { name: "Make it a task" }).click();
    await expect(pm.getByText("Task not done yet")).toBeVisible();
    await designer.reload();
    await designer.getByRole("button", { name: "It is fixed" }).click();
    await expect(designer.getByText("Fixed, waits for its retest")).toBeVisible();
    await expect(designer.getByRole("button", { name: "Tested again, it is gone" })).toBeHidden();
    await qa.reload();
    await expect(qa.getByText("It can be tested again on a build that is newer than build 1.")).toBeVisible();
  });

  await test.step("a newer version closes it", async () => {
    await designer.getByRole("link", { name: /^Tests and defects/ }).click();
    await designer.getByRole("link", { name, exact: true }).click();
    await build("1.1.0");
    await qa.reload();
    await qa.getByRole("button", { name: "Tested again, it is gone" }).click();
    await expect(qa.getByText("Tested again and closed")).toBeVisible();
    await expectGoodScreen(qa);
    await qa.getByRole("link", { name: /^Tests and defects/ }).click();
    await expect(qa.getByText("No open defects.")).toBeVisible();
    // The result of the first version does not count for this one.
    await expect(qa.getByText("Not tested on this build")).toBeVisible();
    await expectGoodScreen(qa);
  });
});
