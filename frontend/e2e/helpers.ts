import { expect, type Page } from "@playwright/test";

export const PASSWORD = "correct-horse-battery-staple";

export function uniqueEmail(prefix: string) {
  return `${prefix}-${Date.now()}-${Math.floor(Math.random() * 1e6)}@example.com`;
}

/** Registers a fresh user, creates an organisation and returns its base path (/o/{id}). */
export async function signUpWithOrg(page: Page, opts: { email?: string; org?: string } = {}) {
  const email = opts.email ?? uniqueEmail("e2e");
  await page.goto("/register");
  await page.getByLabel("Full name").fill("E2E User");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Create account" }).click();
  await page.waitForURL(/\/onboarding/);
  await page.getByLabel("Name").fill(opts.org ?? "E2E Org");
  await page.getByRole("button", { name: "Create organisation" }).click();
  await page.waitForURL(/\/o\/[^/]+\/overview/);
  const base = new URL(page.url()).pathname.replace(/\/overview.*/, "");
  return { email, base, orgId: base.split("/o/")[1] };
}

/** Calls the API through the same-origin proxy with the session cookies and CSRF header. */
export async function apiPost(page: Page, path: string, body: unknown) {
  const res = await page.evaluate(
    async ({ path, body }) => {
      const csrf = document.cookie
        .split("; ")
        .find((c) => c.startsWith("sentinel_csrf="))
        ?.split("=")[1];
      const r = await fetch(`/api/v1${path}`, {
        method: "POST",
        headers: { "content-type": "application/json", "x-csrf-token": csrf ?? "" },
        body: JSON.stringify(body),
      });
      return { status: r.status, body: await r.json().catch(() => null) };
    },
    { path, body },
  );
  expect(res.status, `POST ${path}`).toBeLessThan(300);
  return res.body;
}
