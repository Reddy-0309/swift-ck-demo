import { expect, test, type Browser, type Locator, type Page } from "@playwright/test";
import { enterCode, expectGoodScreen, signIn } from "./support";

const button = (at: Page | Locator, name: string) => at.getByRole("button", { name, exact: true });
const link = (page: Page, name: string) => page.getByRole("navigation").first().getByRole("link", { name, exact: true });

/** Each person has a browser of their own, as at work. */
async function person(browser: Browser, login: string, client: RegExp | string): Promise<Page> {
  const page = await (await browser.newContext()).newPage();
  if (typeof client === "string") {
    await signIn(page, client, login);
    await expect(page.getByRole("navigation").first()).toBeVisible();
  } else {
    await signIn(page, "swift", login);
    await link(page, "Clients").click();
    await page.getByRole("button", { name: client }).click();
    await expect(page.getByText("Working in a client")).toBeVisible();
  }
  page.on("dialog", (d) => void d.accept());
  return page;
}

test("a client project goes from the first form to gold", async ({ browser }) => {
  test.setTimeout(180_000);
  const title = `Counter closing ${String(Date.now())}`;
  const bank = /^Open Kaveri/;
  const [pm, designer, reviewer, qa] = await Promise.all([
    person(browser, "pm", bank),
    person(browser, "designer", bank),
    person(browser, "reviewer", "bank"),
    person(browser, "qa", bank),
  ]);
  const openItem = async (page: Page) => {
    await link(page, "Projects").click();
    await page.getByRole("link", { name: title }).click();
    await page.getByRole("link", { name: "Closing card" }).click();
    await expect(page.getByRole("heading", { name: "Closing card", level: 1 })).toBeVisible();
  };
  const finishTasks = async (stage: string) => {
    const tasks = pm.locator("details").filter({ has: pm.locator("summary", { hasText: stage }) });
    await expect(tasks).toBeVisible();
    for (const box of await tasks.getByRole("checkbox").all()) {
      await box.click();
      await expect(box).toBeChecked();
    }
  };
  const moveTo = async (stage: string) => {
    await button(pm, "Move").click();
    const form = pm.getByRole("dialog");
    await expect(form.getByLabel("Move to")).toContainText(stage);
    await button(form, "Move").click();
    await expect(form).toBeHidden();
    await expect(pm.locator("main strong").filter({ hasText: stage })).toBeVisible();
  };

  await test.step("the form is interrupted and goes on", async () => {
    await link(pm, "Projects").click();
    await expectGoodScreen(pm);
    await button(pm, "New project").click();
    await pm.getByLabel("Title").fill(title);
    await pm.getByLabel("What should change at work?").fill("No till is left open.");
    await expectGoodScreen(pm);
    await button(pm, "Save and continue").click();
    await expect(pm.getByRole("heading", { name: "The learners" })).toBeVisible();
    // Somebody closes the tab here.
    await pm.goto("/projects");
    await pm.getByRole("link", { name: title }).click();
    await expect(pm.getByLabel("What should change at work?")).toHaveValue("No till is left open.");
    await pm.getByRole("button", { name: /The learners/ }).click();
    await pm.getByLabel("Who learns with it?").fill("Tellers");
    await pm.getByLabel("Computer").check();
    await pm.getByLabel("English").check();
    await expectGoodScreen(pm);
    await button(pm, "Save and continue").click();
    await pm.getByLabel("Format").selectOption({ label: "Job guide" });
    await pm.getByLabel("Authoring tool").selectOption({ label: "Swift Platform" });
    await button(pm, "Add another").click();
    await pm.getByLabel("Deliverable 1", { exact: true }).fill("Closing card");
    await expectGoodScreen(pm);
    await button(pm, "Save and continue").click();
    await pm.getByLabel("Time zone of the project").selectOption("Asia/Kolkata");
    await pm.getByLabel("Holidays").fill("2030-01-26");
    await expectGoodScreen(pm);
    await button(pm, "Save and continue").click();
    await expectGoodScreen(pm);
    await button(pm, "Create project").click();
    await expect(pm.getByText(/^BANK-P\d+$/)).toBeVisible();
  });

  await test.step("the board, the list and the plan", async () => {
    await expect(pm.getByRole("region", { name: "Board" })).toBeVisible();
    await expectGoodScreen(pm);
    for (const view of ["List", "Change requests", "Plan and settings", "History"]) {
      await pm.getByRole("link", { name: view, exact: true }).click();
      await expect(pm.getByRole("link", { name: view, exact: true })).toHaveAttribute("aria-current", "page");
      await expectGoodScreen(pm);
    }
    await pm.getByRole("link", { name: "Board", exact: true }).click();
    // Open tasks hold it back.
    await pm.getByRole("button", { name: "Move Closing card" }).click();
    await expect(pm.getByRole("dialog").getByText("Finish the required tasks")).toBeVisible();
    await expect(button(pm.getByRole("dialog"), "Move")).toBeDisabled();
    await pm.getByRole("dialog").getByRole("button", { name: "Close" }).click();
    await pm.getByRole("link", { name: "Closing card" }).click();
    await finishTasks("Discovery");
    // The bank signed no agreement and ordered nothing. Only an administrator can let this go on.
    await expect(pm.getByText("Link a purchase order that finance has checked").first()).toBeVisible();
    const admin = await (await browser.newContext()).newPage();
    await signIn(admin, "swift", "admin");
    await enterCode(admin);
    await link(admin, "Clients").click();
    await admin.getByRole("button", { name: bank }).click();
    await expect(admin.getByText("Working in a client")).toBeVisible();
    await link(admin, "Projects").click();
    await admin.getByRole("link", { name: title }).click();
    await expectGoodScreen(admin);
    await admin.getByLabel("Why it may start without them").fill("The order is promised for Monday.");
    await button(admin, "Let work go on").click();
    await expect(admin.getByText(/let work go on without all papers.*promised for Monday/)).toBeVisible();
    await expectGoodScreen(admin);
    await admin.context().close();
    await pm.reload();
    await moveTo("Draft");
    await finishTasks("Draft");
    await moveTo("Client review");
    await expectGoodScreen(pm);
  });

  const pdf = await test.step("a page to look at", async () => {
    const paper = await browser.newPage();
    await paper.setContent("<h1>Closing the counter</h1><p>1. Count the till.</p><p>2. Lock drawer C-7.</p>");
    const data = await paper.pdf({ format: "A5", landscape: true });
    await paper.close();
    return data;
  });
  const addBuild = async () => {
    await button(designer, "Add build").click();
    const form = designer.getByRole("dialog");
    await form.getByLabel("What it is").selectOption({ label: "PDF or slides" });
    await form.getByLabel("File").setInputFiles({ name: "card.pdf", mimeType: "application/pdf", buffer: pdf });
    await form.getByLabel("Note for the team").fill("Internal: the drawer code is from the old card.");
    await button(form, "Add build").click();
    await expect(designer.getByRole("img", { name: "Page 1" })).toBeVisible({ timeout: 30_000 });
  };

  await test.step("the designer adds a build and the project manager shares it", async () => {
    await openItem(designer);
    await addBuild();
    await expectGoodScreen(designer);
    await expect(button(designer, "Share with the client")).toHaveCount(0);
    await pm.goto(designer.url());
    await button(pm, "Share with the client").click();
    await expect(button(pm, "Share with the client")).toHaveCount(0);
  });

  await test.step("the client places a comment that stays where it is", async () => {
    await link(reviewer, "Work to review").click();
    await expectGoodScreen(reviewer);
    await reviewer.getByRole("row", { name: new RegExp(title) }).getByRole("link", { name: "Closing card" }).click();
    await expect(reviewer.getByText("Internal:")).toHaveCount(0);
    await expect(button(reviewer, "Share with the client")).toHaveCount(0);
    const page = reviewer.getByRole("img", { name: "Page 1" });
    const size = await page.boundingBox();
    if (!size) throw new Error("no page");
    await reviewer.getByTestId("surface").click({ position: { x: size.width * 0.3, y: size.height * 0.4 } });
    await reviewer.getByLabel("Your comment").fill("Drawer C-9, not C-7.");
    await button(reviewer, "Add comment").click();
    const pin = reviewer.getByRole("button", { name: "Comment 1: Drawer C-9, not C-7." });
    const place = async () => {
      const [a, b] = [await page.boundingBox(), await pin.boundingBox()];
      if (!a || !b) throw new Error("not on the page");
      return [(b.x + b.width / 2 - a.x) / a.width, (b.y + b.height / 2 - a.y) / a.height];
    };
    await expect(pin).toBeVisible();
    const before = await place();
    expect(before[0]).toBeCloseTo(0.3, 1);
    await reviewer.setViewportSize({ width: 360, height: 700 });
    const after = await place();
    expect(after[0]).toBeCloseTo(before[0] ?? 0, 1);
    expect(after[1]).toBeCloseTo(before[1] ?? 0, 1);
    await reviewer.setViewportSize({ width: 1280, height: 720 });
    await expectGoodScreen(reviewer);
    await reviewer.getByLabel(/^Note/).fill("Please correct the drawer.");
    await button(reviewer, "Ask for changes").click();
    await expect(reviewer.getByText("Client asked for changes")).toBeVisible();
  });

  await test.step("a second build, and the client signs it off", async () => {
    await designer.reload();
    await button(designer, "Mark as solved").click();
    await expect(designer.getByText("Solved, to be confirmed")).toBeVisible();
    await openItem(designer);
    await addBuild();
    await pm.goto(designer.url());
    await button(pm, "Share with the client").click();
    await expect(button(pm, "Share with the client")).toHaveCount(0);
    await link(reviewer, "Work to review").click();
    await reviewer.getByRole("row", { name: /Closing card Build 2/ }).filter({ hasText: title }).getByRole("link").click();
    await expect(reviewer.getByText("Build 2", { exact: true })).toBeVisible();
    await button(reviewer, "Confirm it is solved").click();
    await expect(reviewer.getByText("No open comments.")).toBeVisible();
    await button(reviewer, "Sign off this build").click();
    await expect(reviewer.getByText("Client signed off")).toBeVisible();
  });

  await test.step("a change on top waits for the client", async () => {
    await link(reviewer, "Work to review").click();
    await reviewer.getByRole("listitem").getByRole("link", { name: title }).click();
    await button(reviewer, "Ask for a change").click();
    const ask = reviewer.getByRole("dialog");
    await ask.getByLabel("What should change?").fill("A large print");
    await ask.getByLabel("Describe it, and why it is needed").fill("For the wall.");
    await button(ask, "Send request").click();
    await expect(reviewer.getByText("Waits for an estimate")).toBeVisible();

    await openItem(pm);
    await pm.getByRole("link", { name: title }).click();
    await pm.getByRole("link", { name: "Change requests", exact: true }).click();
    await pm.getByRole("button", { name: "Estimate A large print" }).click();
    const cost = pm.getByRole("dialog");
    await cost.getByLabel("Who pays").selectOption({ label: "Billed on top" });
    await cost.getByLabel("Hours", { exact: true }).fill("4");
    await cost.getByLabel("Working days later").fill("1");
    await button(cost, "Save estimate").click();
    await expect(pm.getByText("Waits for the client")).toBeVisible();
    await expect(pm.getByRole("button", { name: /^Start work/ })).toHaveCount(0);

    await reviewer.reload();
    await reviewer.getByRole("button", { name: "Decide about A large print" }).click();
    await button(reviewer.getByRole("dialog"), "Approve the estimate").click();
    await expect(reviewer.getByText("Approved", { exact: true })).toBeVisible();
    await expectGoodScreen(reviewer);
    await pm.reload();
    await pm.getByRole("button", { name: "Start work on A large print" }).click();
    await expect(pm.getByText("In progress", { exact: true })).toBeVisible();
  });

  await test.step("QA releases it, and nobody who made it can", async () => {
    await openItem(pm);
    await moveTo("QA and accessibility audit");
    await finishTasks("QA and accessibility audit");
    await designer.getByRole("link", { name: "Release check" }).click();
    await expect(designer.getByRole("heading", { name: "Checklist" })).toBeVisible();
    await expect(button(designer, "Release this build")).toHaveCount(0);

    await qa.goto(designer.url());
    await expect(button(qa, "Release this build")).toBeDisabled();
    const open = qa.getByRole("button", { name: /^Fill in / });
    await expect(open.first()).toBeVisible();
    for (let left = await open.count(); left > 0; left--) {
      await open.first().click();
      const form = qa.getByRole("dialog");
      await form.getByLabel("Result").selectOption({ label: "Passed" });
      await form.getByLabel("How it was checked").fill("Read on a phone and a computer.");
      await button(form, "Save changes").click();
      await expect(form).toBeHidden();
      await expect(open).toHaveCount(left - 1);
    }
    await expectGoodScreen(qa);
    await button(qa, "Release this build").click();
    await expect(qa.getByText(/^Released by QA/)).toBeVisible();
    await pm.reload();
    await moveTo("Gold");
    await finishTasks("Gold");
    await moveTo("Published");
    await expect(pm.getByText("Finished").first()).toBeVisible();
  });
});

test("a document becomes proposals, and texts are translated with four eyes", async ({ browser }) => {
  test.setTimeout(120_000);
  const demo = /^Open Navdhara/;
  const [designer, bilingual, media] = await Promise.all([
    person(browser, "designer", demo),
    person(browser, "bilingual", demo),
    person(browser, "media", demo),
  ]);

  await test.step("the workbench", async () => {
    await link(designer, "Conversion").click();
    await expectGoodScreen(designer);
    await button(designer, "Convert a document").click();
    const form = designer.getByRole("dialog");
    await form.getByLabel("Document", { exact: true }).selectOption({ label: "Safety on the road" });
    await button(form, "Convert a document").click();
    await expect(designer.getByRole("button", { name: /^Accept: / }).first()).toBeVisible({ timeout: 30_000 });
    await expect(button(designer, "Make drafts")).toBeDisabled();
    await expectGoodScreen(designer);

    // Something written by hand has no passage yet, so it cannot be accepted.
    await button(designer, "Add: Objective").first().click();
    const own = designer.getByRole("dialog");
    await own.getByLabel("Text").fill("Call the hub from a safe place");
    await button(own, "Add").click();
    await expect(designer.getByRole("button", { name: "Accept: Call the hub from a safe place" })).toBeDisabled();
    await designer.getByRole("button", { name: "Reject: Call the hub from a safe place" }).click();
    const all = designer.getByRole("button", { name: /^Accept the \d+ that are open in/ });
    await expect(all.first()).toBeVisible();
    for (let left = await all.count(); left > 0; left--) {
      await all.first().click();
      await expect(all).toHaveCount(left - 1);
    }
    await expect(designer.getByRole("status").filter({ hasText: /^0 of/ })).toBeVisible();
    await button(designer, "Make drafts").click();
    const out = designer.getByRole("dialog");
    await out.getByLabel("Code").fill(`ROAD-${String(Date.now())}`);
    await button(out, "Make drafts").click();
    await expect(designer.getByRole("heading", { name: "Drafts made from this" })).toBeVisible();
    await designer.locator("section").filter({ hasText: "Drafts made from this" }).getByRole("link").first().click();
    // It is a draft. Nothing went out to learners.
    await expect(designer.getByText("Not published").or(designer.getByText("Draft")).first()).toBeVisible();
  });

  await test.step("translation", async () => {
    await link(designer, "Translation").click();
    await button(designer, "Translate something").click();
    const form = designer.getByRole("dialog");
    const name = `Dock signs ${String(Date.now())}`;
    await form.getByLabel("Title").fill(name);
    await form.getByLabel("What to translate").selectOption({ label: "Texts from a file" });
    await form.getByLabel("File").setInputFiles({ name: "signs.csv", mimeType: "text/csv", buffer: Buffer.from("key,context,text\na,Sign,Wear gloves at gate D-14\n") });
    await form.getByLabel("हिन्दी").check();
    await form.getByLabel("العربية").check();
    await button(form, "Translate something").click();
    await expect(designer.getByRole("heading", { name })).toBeVisible();
    await expectGoodScreen(designer);

    const card = designer.locator("section").filter({ hasText: name });
    await card.getByRole("link", { name: "العربية" }).click();
    await expect(designer.getByRole("textbox", { name: /Wear gloves/ })).toHaveAttribute("dir", "rtl");
    await expectGoodScreen(designer);
    for (const view of ["Cultural check", "Files"]) {
      await designer.getByRole("link", { name: view }).click();
      await expect(designer.getByRole("heading", { name: view })).toBeVisible();
      await expectGoodScreen(designer);
    }
    const [file] = await Promise.all([designer.waitForEvent("download"), button(designer, "Download XLIFF").click()]);
    expect(file.suggestedFilename()).toMatch(/\.xlf$/);

    await designer.goto("/localisation");
    await designer.locator("section").filter({ hasText: name }).getByRole("link", { name: "हिन्दी" }).click();
    const text = designer.getByRole("textbox", { name: /Wear gloves/ });
    await text.fill("गेट पर दस्ताने पहनें");
    await button(designer, "Save changes").click();
    // The code is a locked term, and it is missing.
    await expect(designer.getByText("A term from the glossary is missing.")).toBeVisible();
    await button(designer, "Send 1 for review").click();
    await expect(designer.getByText("In review", { exact: true }).first()).toBeVisible();
    await expect(button(designer, "Approve")).toHaveCount(0);

    await bilingual.goto(designer.url());
    await button(bilingual, "Approve").click();
    await expect(bilingual.getByText("The text breaks the glossary or changes a value")).toBeVisible();
    await expect(bilingual.getByRole("button", { name: /^Approve all/ })).toHaveCount(0);
    await bilingual.goto(designer.url().replace(/localisation.*/, "localisation?view=glossary"));
    await expect(bilingual.getByRole("table")).toContainText("D-14");
    await expectGoodScreen(bilingual);
    await bilingual.goto(designer.url().replace(/localisation.*/, "localisation?view=voice"));
    await expect(bilingual.getByRole("heading", { name: "Voice-over" })).toBeVisible();
    await expectGoodScreen(bilingual);
  });

  await test.step("assets and rights", async () => {
    await link(media, "Assets").click();
    await expect(media.getByRole("heading", { name: "Navdhara brand kit (demo)" })).toBeVisible();
    await expectGoodScreen(media);
    await media.getByRole("link", { name: "Where rights are used" }).click();
    await expect(media.getByText(/^Ends soon:/)).toBeVisible();
    await expectGoodScreen(media);
    await link(media, "Rights").click();
    await expectGoodScreen(media);
  });
});

test("a task goes to its reviewer and is approved by them", async ({ browser }) => {
  test.setTimeout(120_000);
  const demo = /^Open Navdhara/;
  const [pm, media, designer] = await Promise.all([person(browser, "pm", demo), person(browser, "media", demo), person(browser, "designer", demo)]);
  const title = `Check the captions ${String(Date.now())}`;

  await link(pm, "Projects").click();
  await pm.getByRole("link", { name: "Damaged parcels: see it, show it, say it" }).click();
  await expect(pm.getByText(/^Progress: \d+% of the estimated hours$/)).toBeVisible();
  await pm.getByRole("link", { name: "Three short units" }).click();
  await button(pm, "Add task").click();
  const form = pm.getByRole("dialog");
  await form.getByLabel("Task").fill(title);
  await form.getByLabel("Owner").selectOption({ label: "Leela Media (demo)" });
  await form.getByLabel(/^Reviewer/).selectOption({ label: "Asha Designer (demo)" });
  await form.getByLabel("Estimated hours").fill("2");
  await expectGoodScreen(pm);
  await button(form, "Add task").click();
  await expect(form).toBeHidden();
  await expect(button(pm, `Update ${title}`)).toBeVisible();
  // Only the reviewer can finish it, so there is nothing to tick.
  await expect(pm.getByRole("checkbox", { name: title })).toHaveCount(0);
  await expectGoodScreen(pm);

  const step = async (page: Page, name: string, note = "") => {
    await link(page, "Tasks").click();
    await button(page, `Update ${title}`).click();
    const open = page.getByRole("dialog");
    if (note) await open.getByLabel(/^Note/).fill(note);
    await button(open, name).click();
    await expect(open).toBeHidden();
  };
  const row = (page: Page) => page.getByRole("row").filter({ hasText: title });
  await step(media, "Send for review");
  await expect(row(media)).toContainText("In review");
  await expectGoodScreen(media);
  await step(designer, "Send back", "The second line is too long.");
  // It is not theirs any more until it comes back.
  await expect(row(designer)).toHaveCount(0);
  await media.reload();
  await expect(row(media)).toContainText("In rework");
  await step(media, "Send for review");
  await designer.reload();
  await step(designer, "Approve");
  await media.reload();
  await expect(media.getByRole("heading", { name: "My tasks" })).toBeVisible();
  await expect(row(media)).toHaveCount(0);

  await link(pm, "Tasks").click();
  await pm.getByRole("link", { name: "All open tasks" }).click();
  for (const status of ["Overdue", "At risk", "In review", "In progress", "Not started"]) await expect(pm.getByRole("table")).toContainText(status);
  await expectGoodScreen(pm);
  await pm.getByRole("link", { name: "Workload" }).click();
  await expect(pm.getByRole("table")).toContainText("Leela Media (demo)");
  await expectGoodScreen(pm);
});
