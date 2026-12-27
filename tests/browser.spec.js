const { test, expect } = require("@playwright/test");
const AxeBuilder = require("@axe-core/playwright").default;
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");

const source = "자료를 분류하는 기준은 다시 찾기 쉬운 제목과 폴더를 정하는 것이다. 원문과 초안을 분리해서 보관하면 내용을 검토하기 쉽다. 사용자는 검토를 마친 뒤 직접 승인한다. 기존 노트는 변경하지 않고 새 마크다운 파일로 저장한다.";
let vault;
let errors;
const nav = (page, name) => page.locator("#nav").getByRole("button", { name, exact: true }).click();
async function capture(page, title) {
  await nav(page, "새 노트");
  await page.locator("#rawText").fill(source);
  await page.locator("#titleHint").fill(title);
  await page.getByRole("button", { name: "정리하기", exact: true }).click();
  await expect(page.locator("#nameIn")).toBeVisible();
}
async function noOverflow(page) {
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
}

test.beforeEach(async ({ page }) => {
  errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  vault = fs.mkdtempSync(path.join(os.tmpdir(), "ko_browser_vault_"));
  fs.mkdirSync(path.join(vault, "자료"));
  fs.writeFileSync(path.join(vault, "자료", "기존.md"), "기존 노트, 변경 금지", "utf8");
  await page.goto("/");
  await nav(page, "보관함");
  await page.locator("#vMore").evaluate((el) => { el.open = true; });
  await page.locator("#vName").fill("나의 서재");
  await page.locator("#vPath").fill(vault);
  await page.getByRole("button", { name: "이 폴더 쓰기", exact: true }).click();
  await expect(page.locator("#vMsg")).toContainText("연결했어요");
});
test.afterEach(async () => {
  fs.rmSync(vault, { recursive: true, force: true });
  expect(errors).toEqual([]);
});

test("capture, edit and approve without changing existing notes", async ({ page }) => {
  await capture(page, "검토 카드");
  expect(fs.readdirSync(path.join(vault, "자료"))).toEqual(["기존.md"]);
  await page.locator("#btnEdit").click();
  await page.locator("#mdIn").fill("# 내가 고친 노트\n\n승인한 내용만 보관해요.");
  await page.locator("#nameIn").fill("승인 카드");
  await page.locator("#btnApprove").click();
  await expect(page.getByRole("heading", { name: "보관함에 저장했어요" })).toBeVisible();
  expect(fs.readFileSync(path.join(vault, "자료", "승인 카드.md"), "utf8")).toContain("승인한 내용만");
  expect(fs.readFileSync(path.join(vault, "자료", "기존.md"), "utf8")).toBe("기존 노트, 변경 금지");
  await noOverflow(page);
});

test("same-name conflict never overwrites a note", async ({ page }) => {
  await capture(page, "기존");
  await page.locator("#btnApprove").click();
  await expect(page.locator("#rvMsg")).not.toBeEmpty();
  expect(fs.readFileSync(path.join(vault, "자료", "기존.md"), "utf8")).toBe("기존 노트, 변경 금지");
  expect(fs.readdirSync(path.join(vault, "자료"))).toEqual(["기존.md"]);
});

test("TXT upload, defer, catalog search and resume", async ({ page }) => {
  await nav(page, "새 노트");
  await page.locator("#txtFile").setInputFiles({ name: "파일 카드.txt", mimeType: "text/plain", buffer: Buffer.from(source) });
  await expect(page.locator("#nameIn")).toBeVisible();
  await page.locator("#btnDefer").click();
  await expect(page.locator("#queueList .item").first()).toBeVisible();
  await page.locator("#queueSearch").fill("파일 카드");
  await page.locator("#queueFilter").selectOption("ON_HOLD");
  await expect(page.locator("#queueList .item")).toHaveCount(1);
  await page.locator("#queueList").getByRole("button", { name: "보기", exact: true }).click();
  await expect(page.locator("#btnResume")).toBeVisible();
  await page.locator("#btnResume").click();
  await expect(page.locator("#btnApprove")).toBeEnabled();
  await nav(page, "정리한 것");
  await page.locator("#queueSearch").fill("없는 카드 제목");
  await expect(page.getByRole("heading", { name: "맞는 카드가 없어요" })).toBeVisible();
});

test("theme preference, reduced motion and keyboard navigation", async ({ page }) => {
  await page.locator("#themeToggle").click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await expect(page.locator("#themeToggle")).toHaveAttribute("aria-pressed", "true");
  await page.reload();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await page.emulateMedia({ reducedMotion: "reduce" });
  await nav(page, "새 노트");
  expect(await page.locator("#rawText").evaluate((el) => getComputedStyle(el).transitionDuration)).toBe("0s");
  await page.locator(".skip-link").focus();
  await page.keyboard.press("Enter");
  await expect(page.locator("#main")).toBeFocused();
});

test("all screens fit 320, 390, 700, 768, 1024 and 1440px", async ({ page }, testInfo) => {
  for (const width of [320, 390, 700, 768, 1024, 1440]) {
    await page.setViewportSize({ width, height: 960 });
    for (const view of ["보관함", "새 노트", "정리한 것", "설정"]) {
      await nav(page, view);
      await expect(page.locator("#main h1")).toBeVisible();
      await noOverflow(page);
    }
  }
  await capture(page, "반응형 카드");
  for (const width of [320, 390, 700, 768, 1024, 1440]) {
    await page.setViewportSize({ width, height: 960 });
    await noOverflow(page);
  }
  await page.screenshot({ path: testInfo.outputPath("archive-review.png"), fullPage: true });
  await nav(page, "새 노트");
  await page.screenshot({ path: testInfo.outputPath("archive-capture.png"), fullPage: true });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.screenshot({ path: testInfo.outputPath("archive-phone.png"), fullPage: true });
  await page.locator("#themeToggle").click();
  await page.screenshot({ path: testInfo.outputPath("archive-dark.png"), fullPage: true });
});

test("light and dark screens pass WCAG AA automated checks", async ({ page }) => {
  test.setTimeout(90000);
  for (const theme of ["light", "dark"]) {
    if (theme === "dark") await page.locator("#themeToggle").click();
    for (const view of ["보관함", "새 노트", "정리한 것", "설정"]) {
      await nav(page, view);
      await expect(page.locator("#main h1")).toBeVisible();
      const result = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze();
      expect(result.violations).toEqual([]);
    }
  }
});

test("results finishing between two API reads are polled again", async ({ page }) => {
  let first = true;
  await page.route("**/api/jobs/*/results", async (route) => {
    if (first) { first = false; await route.fulfill({ json: { results: [] } }); }
    else await route.continue();
  });
  await page.route(/\/api\/jobs\/[^/?]+$/, async (route) => {
    if (route.request().method() === "GET") await route.fulfill({ json: { status: "AWAITING_APPROVAL", progress: 100 } });
    else await route.continue();
  });
  await capture(page, "조회 경합 카드");
  await expect(page.locator("#btnApprove")).toBeEnabled();
});

test("backup and recovery screens remain usable", async ({ page }) => {
  await nav(page, "설정");
  await page.getByRole("button", { name: "지금 백업하기", exact: true }).click();
  await expect(page.locator("#bkMsg")).toContainText("백업했어요");
  await page.getByRole("button", { name: "살펴보기", exact: true }).click();
  await expect(page.getByRole("heading", { name: "저장하다 멈춘 노트", exact: true })).toBeVisible();
  await expect(page.locator("#recList")).toContainText("멈춘 것이 없어요");
  await noOverflow(page);
});
