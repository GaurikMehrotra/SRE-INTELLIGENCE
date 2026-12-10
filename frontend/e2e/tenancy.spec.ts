import { expect, test } from "@playwright/test";
import { signUpWithOrg } from "./helpers";

test("a user cannot open another organisation's workspace", async ({ browser }) => {
  const a = await browser.newContext();
  const b = await browser.newContext();
  const pageA = await a.newPage();
  const pageB = await b.newPage();
  const orgA = await signUpWithOrg(pageA, { org: "Tenant A" });
  await signUpWithOrg(pageB, { org: "Tenant B" });

  await pageB.goto(`${orgA.base}/incidents`);
  await expect(pageB.getByText("Tenant A")).toHaveCount(0);
  await expect(pageB.getByText("Organisation not available")).toBeVisible();
  await a.close();
  await b.close();
});
