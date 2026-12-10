import { expect, test } from "@playwright/test";
import { apiPost, signUpWithOrg } from "./helpers";

test("declare an incident, add a note and drive it to resolved", async ({ page }) => {
  const { base, orgId } = await signUpWithOrg(page);
  await apiPost(page, `/orgs/${orgId}/services`, { name: "checkout", kind: "application", tier: 1 });

  await page.goto(`${base}/incidents`);
  await page.getByRole("button", { name: "Declare incident" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Title").fill("Checkout errors spiking");
  await dialog.getByLabel("Severity").selectOption("SEV-2");
  await dialog.getByLabel("Affected services").selectOption({ label: "checkout" });
  await dialog.getByRole("button", { name: "Declare" }).click();

  await page.waitForURL(/\/incidents\/[0-9a-f-]{36}/);
  await expect(page.getByRole("heading", { level: 1 })).toContainText("Checkout errors spiking");

  const statuses = page.getByRole("group", { name: "Change status" });
  await statuses.getByRole("button", { name: "Mark investigating" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Confirm" }).click();
  await expect(statuses.getByRole("button", { name: "Mark identified" })).toBeVisible();

  await page.getByRole("tab", { name: "Timeline & notes" }).click();
  await page.getByPlaceholder("What did you observe or try?").fill("Rolled back deploy 42; errors dropping.");
  await page.getByRole("button", { name: "Add note" }).click();
  await expect(page.getByText("Rolled back deploy 42; errors dropping.").first()).toBeVisible();

  await statuses.getByRole("button", { name: "Mark resolved" }).click();
  const resolve = page.getByRole("dialog");
  await resolve.getByLabel("Resolution summary").fill("Rollback restored the error rate to baseline.");
  await resolve.getByRole("button", { name: "Confirm" }).click();
  await expect(statuses.getByRole("button", { name: "Reopen" })).toBeVisible();
});
