import { expect, test, type FrameLocator, type Locator, type Page } from "@playwright/test";
import { kn } from "../src/locales/kn";
import { expectGoodScreen, signIn } from "./support";

function say(key: keyof typeof kn, values: Record<string, number> = {}): string {
  const text = kn[key];
  if (!text) throw new Error(`No Kannada text for ${key}`);
  return Object.entries(values).reduce((out, [name, value]) => out.replace(`{${name}}`, String(value)), text);
}
const button = (at: Page | Locator | FrameLocator, name: string) => at.getByRole("button", { name, exact: true });

test("a course is made, taken in Kannada, graded and finished", async ({ browser }) => {
  test.setTimeout(150_000);
  const mark = Array.from(String(Date.now()), (d) => "abcdefghij"[Number(d)]).join("");
  const title = `Night shift ${mark}`;
  const [lead, worker, trainer] = await Promise.all(
    ["lead", "worker.kn", "trainer"].map(async (login) => {
      const page = await (await browser.newContext()).newPage();
      await signIn(page, "logistics", login);
      await expect(page.getByRole("navigation").first()).toBeVisible();
      return page;
    }),
  );
  if (!lead || !worker || !trainer) throw new Error("no page");
  lead.on("dialog", (d) => void d.accept());

  await test.step("questions", async () => {
    await lead.getByRole("link", { name: "Courses", exact: true }).click();
    await expect(lead.getByRole("table")).toContainText("DL-START");
    await expectGoodScreen(lead);
    await lead.getByRole("link", { name: "Questions" }).click();
    await button(lead, "New set of questions").click();
    await lead.getByRole("dialog").getByLabel("Title").fill(`Lamps ${mark}`);
    await button(lead, "Create").click();
    await button(lead, "Add a question").click();
    await lead.getByLabel("Question", { exact: true }).fill("Which lamp do you check first?");
    await lead.getByLabel("Choice 1", { exact: true }).fill("The front lamp");
    await lead.getByLabel("Choice 2", { exact: true }).fill("No lamp");
    await expectGoodScreen(lead);
    await button(lead, "Save changes").click();
    await expect(lead.getByText("Changes saved")).toBeVisible();
    await lead.getByRole("link", { name: "All courses" }).click();
  });

  await test.step("the course", async () => {
    await lead.getByRole("link", { name: "Courses", exact: true }).last().click();
    await button(lead, "New course").click();
    await lead.getByLabel("Title").fill(title);
    await lead.getByLabel("Code").fill(`N-${mark}`);
    await expectGoodScreen(lead);
    await button(lead, "Create").click();
    await expect(lead.getByText("Add at least one step")).toBeVisible();
    const steps = lead.getByRole("region").or(lead.locator("section"));
    const open = steps.locator("[data-step]").filter({ has: lead.getByRole("button", { expanded: true }) });
    const add = async (kind: string, name: string) => {
      await button(lead.getByRole("group", { name: "Add a step" }), kind).click();
      await open.getByLabel("Title", { exact: true }).fill(name);
    };
    await add("Reading", "Lamps at night");
    await button(open, "Add a part").click();
    await open.getByLabel("Text", { exact: true }).fill("Switch on every lamp before you ride.");
    await open.getByRole("checkbox", { name: /Standard parcel pickup/ }).check();
    await expectGoodScreen(lead);
    await add("Interactive lesson", "Parcels");
    await open.getByRole("combobox", { name: "Interactive lesson" }).selectOption({ label: "Handling parcels (demo) (Ready)" });
    await add("Video", "Look at the vehicle");
    await open.getByRole("combobox", { name: "Video" }).selectOption({ index: 1 });
    await open.getByLabel("Percent that must be watched").fill("10");
    await button(open, "Add a question to the video").click();
    await open.getByLabel("Question 1: seconds from the start").fill("1");
    await open.getByLabel("Question", { exact: true }).fill("Is the tyre hard?");
    await open.getByLabel("Choice 1", { exact: true }).fill("Yes");
    await open.getByLabel("Choice 2", { exact: true }).fill("Nobody looks");
    await expectGoodScreen(lead);
    await add("Questions", "What you know");
    await open.getByRole("combobox", { name: "Set of questions" }).selectOption({ label: `Lamps ${mark} (1)` });
    await add("Task to hand in", "Your own route");
    await open.getByLabel("What to do and hand in").fill("Write which street is darkest.");
    await button(open, "Add a line").click();
    await open.getByLabel("What counts, line 1", { exact: true }).fill("Names the street");
    await expectGoodScreen(lead);
    await expect(button(lead, "Publish")).toBeDisabled();
    await button(lead, "Save draft").click();
    await expect(lead.getByText("Changes saved")).toBeVisible();
    await button(lead, "Publish").click();
    await expect(lead.getByRole("heading", { name: "Version 1, live now" })).toBeVisible();
    await expectGoodScreen(lead);
  });

  await test.step("a group, and its course", async () => {
    await lead.getByRole("link", { name: "Enrolment" }).click();
    await button(lead, "New group").click();
    const form = lead.getByRole("dialog");
    await form.getByLabel("Title").fill(`Night ${mark}`);
    await form.getByRole("group", { name: "Members" }).getByRole("checkbox", { name: /Manjunath/ }).check();
    await form.getByRole("group", { name: "Instructors" }).getByRole("checkbox", { name: /Latha/ }).check();
    await expectGoodScreen(lead);
    await button(form, "Save changes").click();
    await expect(lead.getByRole("heading", { name: `Night ${mark}` })).toBeVisible();
    await expectGoodScreen(lead);
    for (const view of ["Paths", "Rules", "Import"]) {
      await lead.getByRole("link", { name: view, exact: true }).click();
      await expect(lead.getByRole("heading", { level: 2, name: view })).toBeVisible();
      await expectGoodScreen(lead);
    }
    await lead.getByLabel("File").setInputFiles({ name: "a.csv", mimeType: "text/csv", buffer: Buffer.from("login,course\nnobody.here,DL-START\n") });
    await button(lead, "Check the file").click();
    await expect(lead.getByRole("alert")).toContainText("Row 2: nobody has this sign-in name");
    await lead.getByRole("link", { name: "Courses", exact: true }).click();
    await lead.getByRole("row", { name: new RegExp(title) }).getByRole("link", { name: /finished/ }).click();
    await button(lead, "Add people").click();
    await lead.getByRole("group", { name: "Groups" }).getByRole("checkbox", { name: `Night ${mark}` }).check();
    await expectGoodScreen(lead);
    await button(lead.getByRole("dialog"), "Add").click();
    await expect(lead.getByText("1 added.")).toBeVisible();
    await expect(lead.getByRole("row", { name: /Manjunath/ })).toContainText("Not started");
    await expectGoodScreen(lead);
  });

  const next = worker.getByRole("link", { name: say("learn.next") });
  await test.step("the worker reads, and opens the guide of the lesson", async () => {
    await worker.getByRole("link", { name: say("nav.learn") }).first().click();
    await expectGoodScreen(worker);
    await worker.getByRole("link", { name: title }).click();
    await expect(worker.getByRole("heading", { level: 1, name: title })).toHaveAttribute("lang", "en");
    await expectGoodScreen(worker);
    await button(worker, say("learn.start")).click();
    await expect(worker.getByText("Switch on every lamp")).toBeVisible();
    await expect(worker.locator("a[href^='/field/']")).toBeVisible();
    await expectGoodScreen(worker);
    await button(worker, say("learn.read")).click();
    await next.click();
  });

  await test.step("an uploaded package runs on its own origin and reports", async () => {
    await expectGoodScreen(worker);
    await button(worker, say("package.open")).click();
    const frame = worker.frameLocator("iframe");
    const inner = frame.frameLocator("iframe");
    await button(inner, "I have read this").click();
    const address = await worker.locator("iframe").getAttribute("src");
    expect(new URL(address ?? "").origin).not.toBe(new URL(worker.url()).origin);
    await expectGoodScreen(worker);
    await frame.getByRole("combobox").selectOption({ label: "Which parcel do you refuse?" });
    await button(inner, "A box with a wet corner and a sharp smell").click();
    await expect(next).toBeVisible({ timeout: 15_000 });
    await next.click();
  });

  await test.step("a video asks its question, and can be searched", async () => {
    await button(worker, say("video.open")).click();
    const video = worker.locator("video");
    await expect(video).toHaveJSProperty("readyState", 4, { timeout: 15_000 });
    await expect(worker.locator("video + p")).toContainText("Manjunath");
    await expectGoodScreen(worker);
    await worker.getByLabel(say("video.search")).fill("brakes");
    await expect(worker.getByRole("button", { name: /Roll forward/ })).toBeVisible();
    await expect(worker.getByRole("button", { name: /Load\./ })).toBeHidden();
    await video.evaluate((v: HTMLVideoElement) => {
      v.muted = true;
      return v.play();
    });
    await worker.getByLabel("Yes").check();
    await expect(video).toHaveJSProperty("paused", true);
    await expectGoodScreen(worker);
    await button(worker, say("video.check")).click();
    await button(worker, say("video.goOn")).click();
    await expect.poll(() => video.evaluate((v: HTMLVideoElement) => v.currentTime), { timeout: 15_000 }).toBeGreaterThan(4);
    await video.evaluate((v: HTMLVideoElement) => v.pause());
    await next.click();
  });

  await test.step("questions, and work to hand in", async () => {
    await button(worker, say("quiz.start")).click();
    await button(worker, say("quiz.submit")).click();
    await expect(worker.getByRole("alert")).toContainText(say("quiz.missing"));
    await expectGoodScreen(worker);
    await worker.getByLabel("The front lamp").check();
    await button(worker, say("quiz.submit")).click();
    await expect(worker.getByText(say("quiz.passed", { percent: 100 }))).toBeVisible();
    await expectGoodScreen(worker);
    await next.click();
    await worker.getByLabel(say("work.text")).fill("The lane behind the hub.");
    await worker.getByLabel(say("work.file")).setInputFiles({ name: "street.png", mimeType: "image/png", buffer: Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==", "base64") });
    await button(worker, say("work.send")).click();
    await expect(worker.getByText(say("work.waiting"))).toBeVisible({ timeout: 20_000 });
    await expectGoodScreen(worker);
  });

  await test.step("the instructor marks it, and the course is finished", async () => {
    await trainer.goto("/grading");
    const work = trainer.locator("section").filter({ hasText: title });
    await work.getByLabel("Names the street").fill("5");
    await work.getByLabel("Feedback to the learner").fill("Good. Take a lamp with you.");
    await expectGoodScreen(trainer);
    await button(work, "Send result").click();
    await expect(work).toBeHidden();
    await worker.reload();
    await expect(worker.getByText("Good. Take a lamp with you.")).toBeVisible();
    await expect(worker.getByText(say("learn.courseDone"))).toBeVisible();
    await expectGoodScreen(worker);
    await lead.reload();
    await expect(lead.getByRole("row", { name: /Manjunath/ })).toContainText("Finished on");
  });
});

test("staff see packages, videos and their captions", async ({ page }) => {
  await signIn(page, "logistics", "lead");
  await page.getByRole("link", { name: "Courses", exact: true }).click();
  await page.getByRole("link", { name: "Interactive lessons" }).click();
  await expect(page.getByText("SCORM 1.2")).toBeVisible();
  await expectGoodScreen(page);
  await page.getByRole("button", { name: /^Preview Handling parcels/ }).click();
  await expect(page.frameLocator("iframe").frameLocator("iframe").getByRole("heading", { name: "Lift without injury" })).toBeVisible();
  // What a hostile package would try, run with the package's own rights in a real browser.
  const inside = page.frames().at(-1);
  const reached = await inside?.evaluate(async (app) => {
    const tries: Record<string, () => unknown> = {
      page: () => window.top?.document.body.innerHTML,
      cookie: () => document.cookie || Promise.reject(new Error("nothing")),
      api: () => fetch(`${app}/api/me`, { credentials: "include" }),
      refresh: () => fetch(`${app}/api/auth/refresh`, { method: "POST", credentials: "include", mode: "no-cors" }),
      leave: () => {
        if (window.top) window.top.location.href = "about:blank";
      },
    };
    const got: string[] = [];
    for (const [name, attempt] of Object.entries(tries)) {
      try {
        await attempt();
        got.push(name);
      } catch {
        // Refused, as it should be.
      }
    }
    return { got, origin: location.origin };
  }, new URL(page.url()).origin);
  expect(reached?.origin).toContain(".content.");
  expect(reached?.got).toEqual([]);
  await expectGoodScreen(page);
  await button(page, "Close").click();
  await page.getByRole("link", { name: "Videos" }).click();
  await expect(page.getByRole("heading", { name: "Before you ride" })).toBeVisible();
  await expectGoodScreen(page);
  await page.getByRole("button", { name: /^Captions of/ }).click();
  await page.getByLabel("Or paste the captions here").fill("WEBVTT\n\n00:00.000 --> 00:90.000\nHello");
  await button(page, "Save changes").click();
  await expect(page.getByRole("alert")).toContainText("Line");
  await expectGoodScreen(page);
});
