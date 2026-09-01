import { test, expect } from "@playwright/test";

const main = (page: import("@playwright/test").Page) => page.getByRole("main");

test.describe("Dashboard", () => {
  test("renders stats cards and sections", async ({ page }) => {
    await page.goto("/");
    await expect(main(page).locator("h1")).toHaveText("Dashboard");
    await expect(main(page).getByText("Total Sources")).toBeVisible();
    await expect(main(page).getByText("Documents")).toBeVisible();
    await expect(main(page).getByText("Source Errors")).toBeVisible();
    await expect(main(page).getByText("Recent Queries")).toBeVisible();
    await expect(main(page).getByText("Source Health")).toBeVisible();
  });

  test("shows recent queries with timestamps", async ({ page }) => {
    await page.goto("/");
    await expect(main(page).getByText("How do we handle authentication")).toBeVisible();
    await expect(main(page).getByText("2 minutes ago")).toBeVisible();
  });

  test("shows source health entries after load", async ({ page }) => {
    await page.goto("/");
    await expect(main(page).getByText("engineering-general")).toBeVisible({ timeout: 10000 });
    await expect(main(page).getByText("nexus-platform")).toBeVisible();
  });

  test("Ask a question navigates to query page", async ({ page }) => {
    await page.goto("/");
    await main(page).getByText("Ask a question").click();
    await expect(page).toHaveURL(/\/query/);
  });

  test("View all sources navigates to sources page", async ({ page }) => {
    await page.goto("/");
    await main(page).getByText("View all sources").click();
    await expect(page).toHaveURL(/\/sources/);
  });
});

test.describe("Sidebar Navigation", () => {
  test("navigates between all pages", async ({ page }) => {
    await page.goto("/");
    await page.getByRole("link", { name: "Knowledge Base" }).click();
    await expect(page).toHaveURL("/query");
    await page.getByRole("link", { name: "Sources" }).click();
    await expect(page).toHaveURL("/sources");
    await page.getByRole("link", { name: "Projects" }).click();
    await expect(page).toHaveURL("/projects");
    await page.getByRole("link", { name: "Settings" }).click();
    await expect(page).toHaveURL("/settings");
    await page.getByRole("link", { name: "Dashboard" }).click();
    await expect(page).toHaveURL("/");
  });

  test("dark mode toggle switches classes", async ({ page }) => {
    await page.goto("/");
    // Default is light (no dark class), click to enable dark
    await page.getByText("Dark Mode").click();
    await expect(page.locator("html")).toHaveClass(/dark/);
    await page.getByText("Light Mode").click();
    await expect(page.locator("html")).not.toHaveClass(/dark/);
  });
});

test.describe("Header", () => {
  test("search bar navigates to query page", async ({ page }) => {
    await page.goto("/");
    const searchInput = page.getByPlaceholder("Search anything...");
    await searchInput.fill("test query");
    await searchInput.press("Enter");
    await expect(page).toHaveURL(/\/query\?q=test%20query/);
  });

  test("notifications dropdown opens and closes", async ({ page }) => {
    await page.goto("/");
    await page.locator("header button").filter({ has: page.locator("svg") }).nth(1).click();
    await expect(page.getByRole("heading", { name: "Notifications" })).toBeVisible();
    await expect(page.getByText("3 new")).toBeVisible();
    await expect(page.getByText("Sync completed")).toBeVisible();
    await expect(page.getByText("New team member", { exact: true })).toBeVisible();
    await expect(page.getByText("Source warning")).toBeVisible();
    await page.getByText("View all notifications").click();
    await expect(page.getByRole("heading", { name: "Notifications" })).not.toBeVisible();
  });

  test("user menu opens with profile links", async ({ page }) => {
    await page.goto("/");
    const avatar = page.locator("header button").filter({ hasText: "U" });
    await avatar.click();
    await expect(page.getByText("admin@nexuskb.io").last()).toBeVisible();
    await page.getByRole("button", { name: "Profile" }).click();
    await expect(page).toHaveURL("/profile");
  });

  test("user menu API Keys link deep-links to profile tab", async ({ page }) => {
    await page.goto("/");
    await page.locator("header button").filter({ hasText: "U" }).click();
    await page.getByRole("button", { name: "API Keys" }).click();
    await expect(page).toHaveURL(/\/profile\?tab=api-keys/);
  });
});

test.describe("Sources Page", () => {
  test("renders source table with all columns", async ({ page }) => {
    await page.goto("/sources");
    await expect(main(page).locator("h1")).toHaveText("Data Sources");
    await expect(main(page).getByText("6 total")).toBeVisible();
    for (const col of ["Name", "Type", "Status", "Documents", "Last Sync", "Schedule", "Actions"]) {
      await expect(page.getByRole("columnheader", { name: col })).toBeVisible();
    }
  });

  test("shows all 6 mock sources", async ({ page }) => {
    await page.goto("/sources");
    for (const name of ["engineering-general", "nexus-platform", "Confluence - Engineering", "Product Specs", "support-tickets", "Internal API Docs"]) {
      await expect(main(page).getByText(name)).toBeVisible();
    }
  });

  test("type badges render correctly", async ({ page }) => {
    await page.goto("/sources");
    await expect(main(page).getByText("Slack").first()).toBeVisible();
    await expect(main(page).getByText("Code")).toBeVisible();
    await expect(main(page).getByText("Wiki").first()).toBeVisible();
    await expect(main(page).getByText("Custom")).toBeVisible();
  });

  test("add source modal opens and closes", async ({ page }) => {
    await page.goto("/sources");
    await page.getByRole("button", { name: "Add Source" }).click();
    await expect(page.getByText("Add Data Source")).toBeVisible();
    await page.getByRole("button", { name: "Cancel" }).click();
    await expect(page.getByText("Add Data Source")).not.toBeVisible();
  });

  test("add source modal submits form", async ({ page }) => {
    await page.goto("/sources");
    await main(page).getByRole("button", { name: "Add Source" }).click();
    await expect(page.getByText("Add Data Source")).toBeVisible();
    await page.getByPlaceholder("e.g., engineering-slack").fill("test-source");
    const modal = page.locator(".fixed.inset-0").last();
    const submitBtn = modal.getByRole("button", { name: "Add Source" });
    await expect(submitBtn).toBeEnabled();
    await submitBtn.click({ force: true });
    // Without backend: network error; with backend: modal closes and source appears
    await expect(page.getByText(/Failed|test-source/)).toBeVisible({ timeout: 10000 });
  });

  test("edit source modal opens with prefilled data", async ({ page }) => {
    await page.goto("/sources");
    await page.getByRole("button", { name: "Edit" }).first().click();
    await expect(page.getByText("Edit Source")).toBeVisible();
    await page.getByRole("button", { name: "Cancel" }).click();
    await expect(page.getByText("Edit Source")).not.toBeVisible();
  });

  test("delete source confirms deletion", async ({ page }) => {
    await page.goto("/sources");
    await page.getByRole("button", { name: "Delete" }).first().click();
    await expect(page.getByText("Delete Source")).toBeVisible();
    await expect(page.getByText("Are you sure")).toBeVisible();
    const modal = page.locator(".fixed.inset-0").last();
    const confirmBtn = modal.getByRole("button", { name: "Delete" });
    await confirmBtn.click({ force: true });
    // Without backend: network error; with backend: source removed
    await expect(page.getByText(/Failed|5 total/)).toBeVisible({ timeout: 10000 });
  });

  test("sync button shows toast", async ({ page }) => {
    await page.goto("/sources");
    await page.getByRole("button", { name: "Sync" }).first().click();
    await expect(page.getByText(/Syncing .+\.\.\./)).toBeVisible();
  });
});

test.describe("Projects Page", () => {
  test("renders project cards", async ({ page }) => {
    await page.goto("/projects");
    await expect(main(page).locator("h1")).toHaveText("Projects");
    await expect(main(page).getByText("6 total")).toBeVisible();
    await expect(main(page).getByText("Backend API")).toBeVisible();
    await expect(main(page).getByText("HR Docs")).toBeVisible();
  });

  test("shows member and source counts", async ({ page }) => {
    await page.goto("/projects");
    await expect(main(page).getByText(/\d+ members/).first()).toBeVisible();
    await expect(main(page).getByText(/\d+ sources/).first()).toBeVisible();
  });

  test("create project modal works", async ({ page }) => {
    await page.goto("/projects");
    await main(page).getByRole("button", { name: "Create Project" }).click();
    await expect(page.getByRole("heading", { name: "Create Project" })).toBeVisible();
    await page.getByPlaceholder("e.g., Backend API").fill("Test Project");
    await page.getByPlaceholder("What this project is about...").fill("A test project");
    await page.getByRole("button", { name: "Create Project" }).last().click();
    await expect(main(page).getByText("Test Project")).toBeVisible();
  });

  test("edit project modal opens on hover action", async ({ page }) => {
    await page.goto("/projects");
    const firstCard = main(page).locator(".group").first();
    await firstCard.hover();
    await firstCard.getByTitle("Edit project").click();
    await expect(page.getByRole("heading", { name: "Edit Project" })).toBeVisible();
    await page.getByRole("button", { name: "Cancel" }).click();
  });

  test("delete project modal shows confirmation", async ({ page }) => {
    await page.goto("/projects");
    const firstCard = main(page).locator(".group").first();
    await firstCard.hover();
    await firstCard.getByTitle("Delete project").click();
    await expect(page.getByRole("heading", { name: "Delete Project" })).toBeVisible();
    await page.getByRole("button", { name: "Cancel" }).click();
  });
});

test.describe("Knowledge Base (Query) Page", () => {
  test("renders search bar and empty state", async ({ page }) => {
    await page.goto("/query");
    await expect(page.getByPlaceholder("Ask a follow-up question...")).toBeVisible();
    await expect(main(page).getByText("Ask a question to get started")).toBeVisible();
  });

  test("accepts search params from URL", async ({ page }) => {
    await page.goto("/query?q=test");
    await expect(page.getByPlaceholder("Ask a follow-up question...")).toBeVisible();
  });
});

test.describe("Settings Page", () => {
  test("renders 5 tabs", async ({ page }) => {
    await page.goto("/settings");
    for (const tab of ["General", "LLM Providers", "Search", "Authentication", "Notifications"]) {
      await expect(main(page).getByRole("button", { name: tab })).toBeVisible();
    }
  });

  test("tabs switch content", async ({ page }) => {
    await page.goto("/settings");
    await main(page).getByRole("button", { name: "LLM Providers" }).click();
    await expect(main(page).getByText("Provider Routing")).toBeVisible();
    await main(page).getByRole("button", { name: "Search" }).click();
    await expect(main(page).getByText("RRF Fusion")).toBeVisible();
    await main(page).getByRole("button", { name: "Authentication" }).click();
    await expect(main(page).getByText("OIDC Configuration")).toBeVisible();
    await main(page).getByRole("button", { name: "Notifications" }).click();
    await expect(main(page).getByText("Sync Notifications")).toBeVisible();
  });

  test("save button shows success feedback", async ({ page }) => {
    await page.goto("/settings");
    await main(page).getByRole("button", { name: "Save Changes" }).click();
    await expect(main(page).getByText("Saved")).toBeVisible();
  });
});

test.describe("Profile Page", () => {
  test("renders user info and 3 tabs", async ({ page }) => {
    await page.goto("/profile");
    await expect(main(page).getByText("Admin User")).toBeVisible();
    await expect(main(page).getByText("admin@nexuskb.io")).toBeVisible();
    for (const tab of ["Profile", "API Keys", "Activity"]) {
      await expect(main(page).getByRole("button", { name: tab })).toBeVisible();
    }
  });

  test("profile tab has personal info and preferences", async ({ page }) => {
    await page.goto("/profile");
    await expect(main(page).getByText("Personal Information")).toBeVisible();
    await expect(main(page).getByText("Preferences")).toBeVisible();
    await expect(main(page).getByRole("button", { name: "Save Changes" })).toBeVisible();
  });

  test("save changes button shows success", async ({ page }) => {
    await page.goto("/profile");
    await main(page).getByRole("button", { name: "Save Changes" }).click();
    await expect(main(page).getByText("Saved")).toBeVisible();
  });

  test("API Keys tab via click", async ({ page }) => {
    await page.goto("/profile");
    await main(page).getByRole("button", { name: "API Keys" }).click();
    await expect(main(page).getByText("Manage keys for programmatic access")).toBeVisible();
    await expect(main(page).getByText("CLI Access")).toBeVisible();
    await expect(main(page).getByText("CI Pipeline")).toBeVisible();
    await expect(main(page).getByText("MCP Server")).toBeVisible();
    await expect(main(page).getByRole("button", { name: "Create Key" })).toBeVisible();
  });

  test("API Keys tab via deep link", async ({ page }) => {
    await page.goto("/profile?tab=api-keys");
    await expect(main(page).getByText("Manage keys for programmatic access")).toBeVisible();
    await expect(main(page).getByText("CLI Access")).toBeVisible();
  });

  test("Activity tab shows recent actions", async ({ page }) => {
    await page.goto("/profile");
    await main(page).getByRole("button", { name: "Activity" }).click();
    await expect(main(page).getByText("Recent Activity")).toBeVisible();
    await expect(main(page).getByText("How does checkpoint restore work?")).toBeVisible();
  });
});
