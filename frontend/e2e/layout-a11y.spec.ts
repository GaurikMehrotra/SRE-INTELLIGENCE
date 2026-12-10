import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import { apiPost, signUpWithOrg } from "./helpers";

/**
 * Every console page, at desktop, tablet and phone widths, in light and dark themes:
 * it renders a heading, never scrolls sideways, throws no uncaught errors and has no
 * serious or critical WCAG 2.1 A/AA violations (axe-core).
 */
const ROUTES = [
  "overview", "services", "topology", "metrics", "logs", "traces", "alerts", "alert-rules", "incidents",
  "assistant", "actions", "postmortems", "follow-ups", "runbooks", "integrations", "members", "settings",
  "usage", "audit", "evaluation",
];
const VIEWPORTS = {
  desktop: { width: 1440, height: 900 },
  tablet: { width: 820, height: 1180 },
  mobile: { width: 390, height: 844 },
};

for (const [device, viewport] of Object.entries(VIEWPORTS)) {
  for (const theme of ["light", "dark"] as const) {
    test(`all pages render accessibly on ${device} in ${theme} theme`, async ({ page }) => {
      test.setTimeout(240_000);
      await page.setViewportSize(viewport);
      await page.addInitScript((t) => localStorage.setItem("theme", t), theme);
      const { base, orgId } = await signUpWithOrg(page, { org: `Layout ${device} ${theme}` });
      await apiPost(page, `/orgs/${orgId}/services`, { name: "checkout", kind: "application", tier: 1 });

      const uncaught: string[] = [];
      page.on("pageerror", (e) => uncaught.push(e.message));

      for (const route of ROUTES) {
        await test.step(route, async () => {
          await page.goto(`${base}/${route}`);
          await page.waitForLoadState("networkidle");
          await expect(page.getByRole("heading", { level: 1 }).first()).toBeVisible();
          await expect(page.locator("html")).toHaveClass(new RegExp(`\\b${theme}\\b`));

          const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
          expect(overflow, `${route} scrolls horizontally`).toBeLessThanOrEqual(1);

          const { violations } = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze();
          const serious = violations
            .filter((v) => v.impact === "serious" || v.impact === "critical")
            .map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).slice(0, 3).join(", ")}`);
          expect(serious, `${route} accessibility`).toEqual([]);
        });
      }
      expect(uncaught).toEqual([]);
    });
  }
}

test("telemetry pages explain an unreachable backend instead of showing empty data", async ({ page }) => {
  // The e2e stack runs without Prometheus/Loki/Tempo unless they are started explicitly.
  const { base } = await signUpWithOrg(page, { org: "Telemetry states" });
  for (const route of ["metrics", "logs", "traces"]) {
    await page.goto(`${base}/${route}`);
    await page.waitForLoadState("networkidle");
    const alert = page.getByRole("alert").filter({ hasText: /Could not load this/ });
    const hasData = await page.getByRole("table").count();
    if (!hasData) await expect(alert.first(), `${route} error state`).toBeVisible();
  }
});
