import { expect, test } from "@playwright/test";
import { PASSWORD, signUpWithOrg } from "./helpers";

test("register, create an organisation, sign out and sign back in", async ({ page }) => {
  const { email } = await signUpWithOrg(page, { org: "Auth Journey Org" });
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await expect(page.getByText("Auth Journey Org").first()).toBeVisible();

  await page.getByRole("button", { name: "Account menu" }).click();
  await page.getByRole("menuitem", { name: "Sign out" }).click();
  await page.waitForURL(/\/login/);

  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill("wrong-password-123");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByText("Invalid email or password")).toBeVisible();

  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.waitForURL(/\/o\/[^/]+\/overview/);
});

test("protected pages redirect anonymous visitors to sign-in", async ({ page }) => {
  await page.goto("/o/00000000-0000-0000-0000-000000000000/incidents");
  await page.waitForURL(/\/login/);
  await expect(page.getByRole("button", { name: "Sign in" })).toBeVisible();
});
