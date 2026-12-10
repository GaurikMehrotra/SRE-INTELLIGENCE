import { expect, test } from "@playwright/test";
import { signUpWithOrg } from "./helpers";

const NAME = "E2E p95 latency guard";

test("create and delete an alert rule", async ({ page }) => {
  const { base } = await signUpWithOrg(page);
  await page.goto(`${base}/alert-rules`);
  await page.getByRole("button", { name: "New rule" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Name").fill(NAME);
  await dialog.getByLabel("Signal").selectOption("latency_p95");
  await dialog.getByLabel("Threshold").fill("0.5");
  await dialog.getByRole("button", { name: "Create rule" }).click();

  const table = page.getByRole("table", { name: "Alert rules" });
  await expect(table.getByText(NAME)).toBeVisible();

  await page.getByRole("button", { name: `Delete ${NAME}` }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Delete", exact: true }).click();
  await expect(table.getByText(NAME)).toHaveCount(0);
});
