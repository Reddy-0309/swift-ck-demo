import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page, type Response } from "@playwright/test";
import { createHmac } from "node:crypto";

function setting(name: string): string {
  const value = process.env[name];
  if (!value) throw new Error(`Set ${name}. "python -m app.cli seed-demo" prints it.`);
  return value;
}

/** RFC 6238 with the usual 30 seconds and six digits. */
function adminCode(): string {
  const alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";
  const bits = Array.from(setting("E2E_ADMIN_SECRET"), (c) => alphabet.indexOf(c).toString(2).padStart(5, "0")).join("");
  const key = Buffer.from((bits.match(/.{8}/g) ?? []).map((b) => parseInt(b, 2)));
  const counter = Buffer.alloc(8);
  counter.writeBigUInt64BE(BigInt(Math.floor(Date.now() / 30_000)));
  const mac = createHmac("sha1", key).update(counter).digest();
  const at = (mac.at(-1) ?? 0) & 15;
  return String((mac.readUInt32BE(at) & 0x7fffffff) % 1_000_000).padStart(6, "0");
}

/** A client's own address. Browsers send every name under .localhost to this computer. */
export const portal = (org: string) => `http://${org}.clients.localhost:8080`;

export async function signIn(page: Page, org: string, login: string, { atPortal = false } = {}) {
  await page.goto(atPortal ? portal(org) : "/");
  // The address says whose it is, so nobody types a code there.
  if (!atPortal) await page.locator("[name=org]").fill(org);
  await page.locator("[name=login]").fill(login);
  await page.locator("[name=password]").fill(setting("E2E_PASSWORD"));
  // All tests share one address, and the service allows 30 sign-ins a minute from one. Wait like a person would.
  for (;;) {
    const answer = page.waitForResponse((r) => r.url().endsWith("/api/auth/login"));
    await page.locator("form button[type=submit]").click();
    if ((await answer).status() !== 429) return;
    test.setTimeout(test.info().timeout + 15_000);
    await page.waitForTimeout(15_000);
  }
}

/** The administrator's second step. A code works once, so a second sign-in in the same half minute waits for the next one. */
export async function enterCode(page: Page) {
  for (;;) {
    await page.getByLabel("Code", { exact: true }).fill(adminCode());
    const answer = page.waitForResponse((r) => r.url().endsWith("/api/auth/mfa/verify"));
    await page.getByRole("button", { name: "Continue", exact: true }).click();
    if ((await answer).ok()) return;
    test.setTimeout(test.info().timeout + 31_000);
    await page.waitForTimeout(30_000 - (Date.now() % 30_000) + 500);
  }
}

/** Automated rules find only part of the problems. The README lists the manual ones. */
export async function expectAccessible(page: Page) {
  await page.evaluate(() => document.fonts.ready);
  const { violations } = await new AxeBuilder({ page })
    // What is inside an uploaded package belongs to its author. Our own frame around it is checked.
    .exclude([".package", "#content"])
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa", "best-practice"])
    .analyze();
  expect(violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`)).toEqual([]);
}

export async function expectNoSidewaysScroll(page: Page) {
  const extra = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(extra).toBeLessThanOrEqual(0);
}

/** Every screen has to pass on a computer and on the smallest phone. */
export async function expectGoodScreen(page: Page) {
  const size = page.viewportSize();
  await expectAccessible(page);
  await page.setViewportSize({ width: 320, height: 640 });
  await expectNoSidewaysScroll(page);
  await expectAccessible(page);
  if (size) await page.setViewportSize(size);
}

/** Opens everything in this person's menu. Each screen has to load without a refusal and pass the checks. */
export async function everyScreen(page: Page): Promise<string[]> {
  const refused: string[] = [];
  const watch = (r: Response) => {
    if (r.url().includes("/api/") && r.status() >= 400) refused.push(`${r.status()} ${r.request().method()} ${new URL(r.url()).pathname}`);
  };
  await page.getByRole("navigation").first().waitFor();
  const links = page.locator("#nav a");
  const paths = await links.evaluateAll((all) => all.map((a) => a.getAttribute("href") ?? ""));
  page.on("response", watch);
  for (const path of paths) {
    await page.locator(`#nav a[href="${path}"]`).click();
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await expect(page.locator(`main [role="status"]`).filter({ hasText: /^\S+(\s\S+){0,3}…$/ })).toHaveCount(0);
    await expect(page.locator('main [role="alert"]')).toHaveCount(0);
    await expectGoodScreen(page);
    expect(refused, path).toEqual([]);
  }
  page.off("response", watch);
  return paths;
}
