import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { createHmac } from "node:crypto";

function setting(name: string): string {
  const value = process.env[name];
  if (!value) throw new Error(`Set ${name}. "python -m app.cli seed-demo" prints it.`);
  return value;
}

/** RFC 6238 with the usual 30 seconds and six digits. */
export function adminCode(): string {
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
