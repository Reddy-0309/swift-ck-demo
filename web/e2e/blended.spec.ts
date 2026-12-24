import { expect, test, type Locator, type Page } from "@playwright/test";
import { ta } from "../src/locales/ta";
import { expectGoodScreen, portal, signIn } from "./support";

const say = (key: keyof typeof ta) => ta[key] ?? key;
const button = (at: Page | Locator, name: string) => at.getByRole("button", { name, exact: true });
/** What a clock on the wall of the client shows, as the browser's date field wants it. */
const wall = (minutes: number) =>
  new Date(Date.now() + minutes * 60_000).toLocaleString("sv-SE", { timeZone: "Asia/Kolkata" }).slice(0, 16).replace(" ", "T");

test("a course with a live session: seat, code at the door, certificate, and anybody can check it", async ({ browser }) => {
  test.setTimeout(120_000);
  const mark = Array.from(String(Date.now()), (d) => "abcdefghij"[Number(d)]).join("");
  const title = `Fire drill ${mark}`;
  const [lead, worker, trainer] = await Promise.all(
    ["lead", "worker.ta", "trainer"].map(async (login) => {
      const page = await (await browser.newContext({ baseURL: portal("logistics") })).newPage();
      page.on("dialog", (d) => void d.accept());
      // Links and codes lead to the client's own address, so that is where its people sign in.
      await signIn(page, "logistics", login, { atPortal: true });
      await expect(page.getByRole("navigation").first()).toBeVisible();
      return page;
    }),
  );
  if (!lead || !worker || !trainer) throw new Error("no page");

  await test.step("the course, and what it earns", async () => {
    await lead.goto("/courses");
    await button(lead, "New course").click();
    await lead.getByLabel("Title").fill(title);
    await lead.getByLabel("Code").fill(`F-${mark}`);
    await button(lead, "Create").click();
    await button(lead.getByRole("group", { name: "Add a step" }), "Live session").click();
    const open = lead.locator("[data-step]").filter({ has: lead.getByRole("button", { expanded: true }) });
    await open.getByLabel("Title", { exact: true }).fill("At the fire point");
    await expectGoodScreen(lead);
    await button(lead, "Save draft").click();
    await expect(lead.getByText("Changes saved")).toBeVisible();
    await button(lead, "Publish").click();
    await expect(lead.getByRole("heading", { name: "Version 1, live now" })).toBeVisible();
    const earns = lead.locator("section").filter({ has: lead.getByRole("heading", { name: "What finishing this course earns" }) });
    await earns.getByLabel("Give a certificate").check();
    await earns.getByLabel("Valid for this many months").fill("12");
    await earns.getByLabel("Level for Safe pickup").selectOption({ label: "Basic" });
    await expectGoodScreen(lead);
    await button(earns, "Save changes").click();
    await expect(earns.getByText("Changes saved")).toBeVisible();
    await lead.getByRole("link", { name: /finished|people/i }).last().click();
    await button(lead, "Add people").click();
    await lead.getByRole("dialog").getByRole("checkbox", { name: /Selvi/ }).check();
    await button(lead.getByRole("dialog"), "Add").click();
    await expect(lead.getByText("1 added.")).toBeVisible();
  });

  await test.step("the date", async () => {
    await lead.getByRole("link", { name: "Live sessions" }).click();
    await expectGoodScreen(lead);
    await button(lead, "Plan a session").click();
    const form = lead.getByRole("dialog");
    const step = form.getByLabel("Course part");
    await step.selectOption({ label: `${title}: At the fire point` });
    await form.getByLabel("Title").fill(`Drill ${mark}`);
    await form.getByLabel("Starts").fill(wall(10));
    await form.getByLabel("Ends").fill(wall(70));
    await form.getByLabel("Place").fill("Yard");
    await form.getByLabel("Instructor").selectOption({ label: "Latha Instructor (demo)" });
    await expectGoodScreen(lead);
    await button(form, "Plan a session").click();
    await expect(lead.getByRole("link", { name: `Drill ${mark}` })).toBeVisible();
  });

  await test.step("the worker takes a seat", async () => {
    await worker.goto("/learn");
    await worker.getByRole("link", { name: title }).click();
    await button(worker, say("learn.start")).click();
    await expectGoodScreen(worker);
    await worker.getByRole("button", { name: say("sessions.book") }).first().click();
    await expect(worker.getByText(say("sessions.booked"))).toBeVisible();
    await expectGoodScreen(worker);
  });

  let address = "";
  await test.step("the code on the instructor's screen", async () => {
    await trainer.goto("/sessions");
    await trainer.getByRole("link", { name: `Drill ${mark}` }).click();
    await expect(trainer.getByRole("row", { name: /Selvi/ })).toBeVisible();
    await expectGoodScreen(trainer);
    const code = trainer.waitForResponse((r) => r.url().endsWith("/code") && r.request().method() === "GET" && r.url().includes("/api/"));
    await trainer.getByRole("link", { name: /code/i }).click();
    address = ((await (await code).json()) as { url: string }).url;
    await expect(trainer.getByRole("img")).toBeVisible();
    await expectGoodScreen(trainer);
  });

  await test.step("the worker checks in with it, and an invented code does nothing", async () => {
    await worker.goto(address.replace(/#.*/, "#123456"));
    await expect(worker.getByRole("alert")).toBeVisible();
    await worker.goto("/learn");
    await worker.goto(address);
    await expect(worker.getByText(say("checkin.done"))).toBeVisible();
    await expectGoodScreen(worker);
    await worker.goto("/learn");
    await expect(worker.getByRole("heading", { name: say("cert.mine") })).toBeVisible();
    await expectGoodScreen(worker);
  });

  await test.step("the certificate, and the page that anybody can open", async () => {
    await worker.locator("a[href^='/learn/certificates/']").filter({ hasText: title }).click();
    await expect(worker.getByText("Selvi Worker (demo)")).toBeVisible();
    await expectGoodScreen(worker);
    const list = worker.waitForResponse((r) => r.url().endsWith("/api/learn/certificates"));
    await worker.reload();
    const found = ((await (await list).json()) as { title: string; verify_url: string }[]).find((c) => c.title === title);
    const stranger = await (await browser.newContext()).newPage();
    await stranger.goto(found?.verify_url ?? "/");
    await expect(stranger.getByText("Valid", { exact: true })).toBeVisible();
    await expect(stranger.getByText(title)).toBeVisible();
    await expect(stranger.getByText("Selvi Worker (demo)")).toHaveCount(0);
    await expectGoodScreen(stranger);
    await lead.goto("/awards");
    await lead.getByRole("row", { name: new RegExp(title) }).getByRole("button", { name: /^Withdraw/ }).click();
    await lead.getByRole("dialog").getByLabel("Reason").selectOption({ index: 1 });
    await expectGoodScreen(lead);
    await button(lead.getByRole("dialog"), "Withdraw").click();
    await expect(lead.getByRole("dialog")).toBeHidden();
    await stranger.reload();
    await expect(stranger.getByText("Withdrawn", { exact: true })).toBeVisible();
  });

  await test.step("a question, its answer, and the refreshers", async () => {
    await worker.goto("/learn");
    // The certificate has the same name.
    await worker.locator("a[href^='/learn/']:not([href*=certificates])").filter({ hasText: title }).click();
    await worker.getByLabel(say("ask.write")).fill(`Where is the hose? ${mark}`);
    await button(worker, say("ask.send")).click();
    await expect(worker.getByText(say("ask.waiting")).first()).toBeVisible();
    await expectGoodScreen(worker);
    await lead.getByRole("link", { name: "Motivation" }).click();
    const asked = lead.getByRole("listitem").filter({ hasText: mark });
    await asked.getByLabel("Answer").fill("Behind the gate.");
    await expectGoodScreen(lead);
    await button(asked, "Answer and show to the course").click();
    await expect(asked).toBeHidden();
    await worker.reload();
    await expect(worker.getByText("Behind the gate.")).toBeVisible();
    for (const view of ["Refreshers", "What is on"]) {
      await lead.getByRole("link", { name: view }).click();
      await expect(lead.getByRole("heading", { level: 2, name: view })).toBeVisible();
      await expectGoodScreen(lead);
    }
    for (const view of ["Who can do what", "Skills"]) {
      await lead.goto("/awards");
      await lead.getByRole("link", { name: view, exact: true }).click();
      await expect(lead.getByRole("heading", { level: 2, name: view })).toBeVisible();
      await expectGoodScreen(lead);
    }
  });
});
