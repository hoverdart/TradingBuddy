import { test, expect } from "@playwright/test";
import { mkdtempSync, realpathSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { spawn, execFileSync, type ChildProcess } from "node:child_process";
import { join } from "node:path";
import { createServer } from "node:net";

test.use({ launchOptions: { executablePath: process.env.TB_CHROMIUM } });
let server: ChildProcess;
let home: string;
let base: string;
test.beforeAll(async () => {
  home = mkdtempSync(join(realpathSync(tmpdir()), "buddy-ui-"));
  const socket = createServer();
  const port = await new Promise<number>((resolve) => {
    socket.listen(0, "127.0.0.1", () => {
      const addr = socket.address();
      if (addr && typeof addr !== "string")
        socket.close(() => resolve(addr.port));
    });
  });
  const python = ".venv/bin/python";
  const args = ["-m", "buddy"];
  base = "http://127.0.0.1:" + port;
  execFileSync(python, [...args, "sync", "--home", home], { cwd: ".." });
  server = spawn(
    python,
    [...args, "serve", "--home", home, "--port", String(port)],
    { cwd: ".." },
  );
  await expect
    .poll(async () =>
      fetch(base + "/api/v1/status")
        .then((r) => r.ok)
        .catch(() => false),
    )
    .toBe(true);
});
test.afterAll(() => {
  server?.kill();
  if (home) rmSync(home, { recursive: true, force: true });
});

test("Review records, save a question, manage limits and pause", async ({
  page,
}) => {
  const failures: string[] = [];
  page.on("pageerror", (e) => failures.push(e.message));
  await page.goto(base);
  const navigate = async (name: string) => {
    await page.locator("nav").getByText(name, { exact: true }).click();
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(name);
  };
  await navigate("Settings");
  await page.getByText("Check public sources").click();
  await page.getByRole("spinbutton", { name: "Minutes" }).fill("3");
  await page.getByText("Save limits").click();
  await expect(page.getByText("Settings saved")).toBeVisible();
  await page.getByPlaceholder("Topic", { exact: true }).fill("Private study");
  await page.getByText("Add", { exact: true }).click();
  await expect(page.getByText(/Private study/)).toBeVisible();
  await page.getByText("Remove", { exact: true }).click();
  await expect(page.getByText(/Private study/)).toHaveCount(0);
  await page.getByText("Pause research").click();
  await expect(page.getByText("Resume research")).toBeVisible();
  await navigate("Today");
  await expect(page.getByText("Run research")).toBeDisabled();
  await navigate("Settings");
  await expect(page.getByRole("spinbutton", { name: "Minutes" })).toHaveValue(
    "3",
  );
  await expect(page.getByRole("checkbox")).not.toBeChecked();
  await page.getByText("Resume research").click();
  await expect(page.getByText("Pause research")).toBeVisible();
  await navigate("Memory");
  await page.getByText("Leads", { exact: true }).click();
  await page.getByLabel("Search").fill("C26");
  await page.locator("button.entry").filter({ hasText: "C26" }).first().click();
  await expect(page.getByRole("dialog")).toContainText("C26");
  await page.getByRole("button", { name: "Close", exact: true }).last().click();
  await navigate("Ask Buddy");
  await page
    .getByLabel("Research question")
    .fill("What is in the reading queue?");
  await page.getByRole("button", { name: "Ask", exact: true }).click();
  await expect(page.getByRole("dialog")).toContainText("insufficient");
  await page.keyboard.press("Escape");
  await page.reload();
  await navigate("Ask Buddy");
  await expect(page.locator("button.entry").first()).toContainText(
    "reading queue",
  );
  for (const name of ["Activity", "Theses", "Research", "Sources"])
    await navigate(name);
  await page.getByText("Consistency checks").click();
  expect(failures).toEqual([]);
});
test("Narrow navigation and record inspection", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 820 });
  await page.goto(base);
  await page.getByLabel("Show menu").click();
  await page.locator("nav").getByText("Memory").click();
  await page.getByText("Protocols", { exact: true }).click();
  await page.locator("button.entry").first().click();
  await expect(page.getByRole("dialog")).toContainText("Journal time");
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(
    390,
  );
});
test("A draft can be challenged, inspected and restored", async ({ page }) => {
  execFileSync(
    ".venv/bin/python",
    [
      "-c",
      `
import sys
from pathlib import Path
from checks.test_loop import Fake, seed_margin, cycle
from buddy.journal import db, put
base=Path(sys.argv[1])
seed_margin(base)
with db(base) as c:
    put(c,"settings","policy","Offline",policy={"network":False})
cycle(base,Fake())
`,
      home,
    ],
    { cwd: ".." },
  );
  await page.goto(base);
  await page.locator("nav").getByText("Theses").click();
  await page.locator("button.entry").first().click();
  const dialog = page.getByRole("dialog");
  await dialog.getByText("Challenge this draft").click();
  await dialog
    .getByLabel("Reason for challenge")
    .fill("Check the original source for the asset mix.");
  await dialog.getByText("Set aside", { exact: true }).click();
  await expect(dialog.getByText("Open objection")).toBeVisible();
  await page.reload();
  await page.locator("nav").getByText("Theses").click();
  await page
    .locator("button.entry")
    .filter({ hasText: "challenged" })
    .first()
    .click();
  await dialog.getByText("Withdraw objection").click();
  await expect(dialog.getByText("Challenge this draft")).toBeVisible();
  await expect(dialog.getByText("Open objection")).toHaveCount(0);
});
