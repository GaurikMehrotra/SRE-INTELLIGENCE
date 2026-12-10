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

test("telemetry pages show data, an explicit empty state or an error, never a blank panel", async ({ page }) => {
  // Without Prometheus/Loki/Tempo the pages must say the backend could not be reached; with them, a new org
  // has no telemetry yet and must say so.
  const { base } = await signUpWithOrg(page, { org: "Telemetry states" });
  for (const route of ["metrics", "logs", "traces"]) {
    await page.goto(`${base}/${route}`);
    await page.waitForLoadState("networkidle");
    const state = page
      .getByRole("alert")
      .filter({ hasText: /Could not load this/ })
      .or(page.getByText(/^(No data for this query|No log lines match|No traces match)$/))
      .or(page.getByRole("table"));
    await expect(state.first(), `${route} state`).toBeVisible();
  }
});
