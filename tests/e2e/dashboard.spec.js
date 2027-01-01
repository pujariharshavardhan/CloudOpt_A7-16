#!/usr/bin/env node
/*
 * End-to-end smoke test of the dashboard (AC-7.3, T7.3).
 *
 *   cd dashboard && npm run build && npm run test:e2e
 *   (or from the repo root: node tests/e2e/dashboard.spec.js)
 *
 * What it does
 *   1. starts `python -m cloudopt demo --fast-forward 3 --start 2026-11-15 --port $E2E_PORT` against a
 *      throw-away SQLite DB (CLOUDOPT_DB__URL), so the run is repeatable and never touches cloudopt.db;
 *      FastAPI serves the built dashboard (dashboard/dist) and the API from that one process;
 *   2. waits for /api/health, then visits Overview, Resources (+ the 14-day chart drawer),
 *      Recommendations, History and Model, asserting that numbers and charts render;
 *   3. runs approve -> execute -> undo on the stop_instance recommendation of i-sim-85 through the UI
 *      and checks History and the resource state;
 *   4. checks the design rules of spec AC-7.2 / decision F23 on the built page: every async region
 *      shows a skeleton first (API answers held back by 500 ms in a route handler), no element has a
 *      shadow, backdrop filter, gradient, transition or pure white background, every focusable
 *      button / link / input gets a visible 2px focus outline, and no request leaves the host
 *      (fonts are bundled); the static half of the rules is scripts/ui_audit.mjs (`npm run audit`);
 *   5. opens the Terms of use and Privacy pages from the footer;
 *   6. checks the display currency (decision F24): every KPI shows the API's rupee amount formatted
 *      en-IN (₹1,57,286 style, no decimals from ₹1 lakh up), tables and Table D use rupees, and the
 *      rupee sign U+20B9 is drawn from the bundled latin-ext font faces (no fallback font);
 *   7. saves a screenshot of every page, the drawer, both legal pages and a loading state to
 *      docs/screenshots/*.png (1440 wide, deviceScaleFactor 1).
 *
 * Needs: Python env with the project installed, dashboard/dist built, Bitbrains data downloaded,
 * and the `playwright` npm package with Chromium (`npm i -g playwright && npx playwright install chromium`).
 * Env: E2E_PORT (default 8765), PYTHON (default python3 or python), E2E_KEEP_DB=1 keeps the tmp folder.
 */
const { spawn } = require("node:child_process");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const assert = require("node:assert/strict");

let chromium;
try {
  ({ chromium } = require("playwright"));
} catch (e) {
  console.error("playwright is not installed: npm i -g playwright && npx playwright install chromium");
  process.exit(2);
}

const ROOT = path.resolve(__dirname, "..", "..");
const SHOTS = path.join(ROOT, "docs", "screenshots");
const PORT = Number(process.env.E2E_PORT || 8765);
const BASE = `http://127.0.0.1:${PORT}`;
const PY = process.env.PYTHON || (process.platform === "win32" ? "python" : "python3");
const OPERATOR = "e2e-tester";

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
// Display money (F24): the API sends rupees; the dashboard formats them en-IN. The headline
// figures drop the paise from ₹1 lakh up (dashboard/src/money.js moneyHead).
const RUPEE = "\u20b9";
const inr = (x, digits = 2) =>
  new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", minimumFractionDigits: digits, maximumFractionDigits: digits }).format(x);
const inrHead = (x) => inr(x, Math.abs(x) >= 1e5 ? 0 : 2);
const money = /^\u20b9(\d{1,3}|\d{1,2}(,\d{2})*,\d{3})(\.\d{2})?$/;

// Runs in the page: the bundled font faces that cover U+20B9 and have been loaded.
function rupeeFaces() {
  const covers = (range) =>
    range.split(",").some((r) => {
      const [a, b] = r.trim().replace(/^U\+/i, "").split("-").map((h) => parseInt(h, 16));
      return 0x20b9 >= a && 0x20b9 <= (b ?? a);
    });
  return [...document.fonts].filter((f) => f.status === "loaded" && f.unicodeRange !== "U+0-10FFFF" && covers(f.unicodeRange))
    .map((f) => `${f.family.replace(/"/g, "")} ${f.weight}`);
}
let failures = 0;
const results = [];

async function step(name, fn) {
  const t0 = Date.now();
  try {
    await fn();
    results.push(`  ok   ${name} (${Date.now() - t0} ms)`);
  } catch (e) {
    failures++;
    results.push(`  FAIL ${name}: ${e.message.split("\n")[0]}`);
    console.error(e);
  }
}

async function getJSON(p) {
  const r = await fetch(BASE + p);
  if (!r.ok) throw new Error(`${p} -> ${r.status}`);
  return r.json();
}

async function waitForHealth(server, timeoutMs = 180000) {
  const t0 = Date.now();
  while (Date.now() - t0 < timeoutMs) {
    if (server.exitCode != null) throw new Error(`server exited early with code ${server.exitCode}`);
    try {
      const h = await getJSON("/api/health");
      if (h.status === "ok") return h;
    } catch (_) {
      /* not up yet */
    }
    await sleep(500);
  }
  throw new Error("timed out waiting for /api/health");
}

async function shot(page, name, opts = {}) {
  // grow the viewport to the page height so fixed backgrounds and the sticky sidebar span the
  // whole image (a fullPage screenshot would leave them viewport-tall), then restore it
  const full = opts.fullPage !== false;
  const h = full ? await page.evaluate(() => document.documentElement.scrollHeight) : 900;
  if (full) await page.setViewportSize({ width: 1440, height: Math.max(900, h) });
  await page.waitForTimeout(350);
  await page.screenshot({ path: path.join(SHOTS, `${name}.png`), fullPage: false });
  if (full) await page.setViewportSize({ width: 1440, height: 900 });
}


// ---------------------------------------------------------------- design rules on the built page
// Runs in the page: returns a list of violations of the flat, light design (spec AC-7.2, F23).
function styleViolations() {
  const out = [];
  const name = (el) => `${el.tagName.toLowerCase()}${el.id ? "#" + el.id : ""}${el.className && typeof el.className === "string" ? "." + el.className.trim().split(/\s+/).join(".") : ""}`;
  const bodyBg = getComputedStyle(document.body).backgroundColor;
  if (bodyBg === "rgb(255, 255, 255)" || bodyBg === "rgba(0, 0, 0, 0)") out.push(`body background ${bodyBg}`);
  for (const el of document.querySelectorAll("body *")) {
    const cs = getComputedStyle(el);
    if (cs.boxShadow && cs.boxShadow !== "none") out.push(`${name(el)} box-shadow ${cs.boxShadow}`);
    if (cs.textShadow && cs.textShadow !== "none") out.push(`${name(el)} text-shadow`);
    if (cs.backdropFilter && cs.backdropFilter !== "none") out.push(`${name(el)} backdrop-filter`);
    if (cs.filter && cs.filter !== "none") out.push(`${name(el)} filter ${cs.filter}`);
    if (/gradient/.test(cs.backgroundImage)) out.push(`${name(el)} gradient background`);
    if (cs.backgroundColor === "rgb(255, 255, 255)") out.push(`${name(el)} pure white background`);
    if (cs.transitionDuration.split(",").some((d) => parseFloat(d) > 0)) out.push(`${name(el)} transition ${cs.transitionProperty}`);
    if (cs.animationName !== "none" && cs.animationName !== "skel-pulse") out.push(`${name(el)} animation ${cs.animationName}`);
    for (const c of ["borderTopLeftRadius", "borderTopRightRadius", "borderBottomLeftRadius", "borderBottomRightRadius"])
      if (cs[c].endsWith("px") && parseFloat(cs[c]) > 4) out.push(`${name(el)} ${c} ${cs[c]}`);
  }
  return [...new Set(out)].slice(0, 20);
}

// Tab through the page; every focused button / link / input must show a 2px solid outline.
async function focusViolations(page, max = 160) {
  await page.evaluate(() => { document.activeElement && document.activeElement.blur(); window.scrollTo(0, 0); });
  await page.mouse.click(2, 2);
  const seen = new Set();
  const bad = [];
  for (let i = 0; i < max; i++) {
    await page.keyboard.press("Tab");
    const f = await page.evaluate(() => {
      const el = document.activeElement;
      if (!el || el === document.body) return null;
      const cs = getComputedStyle(el);
      const key = el.tagName + "|" + (el.getAttribute("data-testid") || el.id || el.textContent.trim().slice(0, 40)) + "|" + Array.from(el.parentNode?.children || []).indexOf(el);
      return { key, tag: el.tagName, style: cs.outlineStyle, width: parseFloat(cs.outlineWidth), text: (el.textContent || el.value || "").trim().slice(0, 30) };
    });
    if (!f) continue;
    if (seen.has(f.key)) break;
    seen.add(f.key);
    if (["A", "BUTTON", "INPUT"].includes(f.tag) && (f.style === "none" || f.width < 2)) bad.push(`${f.tag} "${f.text}" outline ${f.style} ${f.width}px`);
  }
  return { count: seen.size, bad };
}

async function checkDesign(page, label) {
  const v = await page.evaluate(styleViolations);
  assert.deepEqual(v, [], `${label}: flat-design violations`);
  const f = await focusViolations(page);
  assert.ok(f.count >= 5, `${label}: only ${f.count} focusable elements reached by Tab`);
  assert.deepEqual(f.bad, [], `${label}: focus outline missing`);
}

(async () => {
  if (!fs.existsSync(path.join(ROOT, "dashboard", "dist", "index.html"))) {
    console.error("dashboard/dist is missing: run `npm run build` in dashboard/ first");
    process.exit(2);
  }
  fs.mkdirSync(SHOTS, { recursive: true });
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "cloudopt-e2e-"));
  const dbUrl = "sqlite:///" + path.join(tmp, "e2e.db").replace(/\\/g, "/");
  const log = fs.openSync(path.join(tmp, "server.log"), "w");
  const server = spawn(PY, ["-m", "cloudopt", "demo", "--fast-forward", "3", "--start", "2026-11-15", "--port", String(PORT)], {
    cwd: ROOT,
    env: { ...process.env, CLOUDOPT_DB__URL: dbUrl, PYTHONUNBUFFERED: "1" },
    stdio: ["ignore", log, log],
    detached: process.platform !== "win32",
  });
  const stop = () => {
    try {
      if (process.platform !== "win32") process.kill(-server.pid, "SIGTERM");
      else server.kill();
    } catch (_) {
      /* already gone */
    }
  };
  process.on("exit", stop);

  let browser;
  try {
    const health = await waitForHealth(server);
    assert.equal(health.dashboard_built, true, "FastAPI should serve dashboard/dist");
    assert.equal(health.clock, "2026-11-18T00:00:00");
    browser = await chromium.launch();
    const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 1 });
    await ctx.addInitScript((op) => localStorage.setItem("cloudopt.operator", op), OPERATOR);
    const external = [];
    ctx.on("request", (r) => {
      const u = new URL(r.url());
      if (/^(data|blob):/.test(r.url())) return;
      if (u.host !== `127.0.0.1:${PORT}`) external.push(r.url());
    });
    const page = await ctx.newPage();
    const consoleErrors = [];
    page.on("pageerror", (e) => consoleErrors.push(String(e)));
    page.on("console", (m) => m.type() === "error" && consoleErrors.push(m.text()));

    await step("Skeletons: every page shows a skeleton while the API is slow (500 ms)", async () => {
      const slow = await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 1 });
      await slow.addInitScript((op) => localStorage.setItem("cloudopt.operator", op), OPERATOR);
      let hold = null;                                    // set to a promise to hold answers for the loading screenshot
      await slow.route("**/api/**", async (route) => {
        if (route.request().method() !== "GET") return route.continue();
        await sleep(500);
        if (hold) await hold;
        await route.continue();
      });
      const p = await slow.newPage();
      // loading screenshot: hold the Overview's answers until the shot is taken
      let release;
      hold = new Promise((r) => (release = r));
      await p.goto(BASE + "/");
      await p.getByTestId("skeleton").first().waitFor({ timeout: 5000 });
      await p.waitForTimeout(700);
      await shot(p, "loading", { fullPage: false });
      release();
      hold = null;
      await p.getByTestId("kpi-cost-value").filter({ hasText: RUPEE }).waitFor({ timeout: 15000 });
      for (const [path, ready] of [
        ["/resources", "resources-table"],
        ["/recommendations", "recs-table"],
        ["/history", "hist-count"],
        ["/model", "table-a"],
      ]) {
        await p.goto(BASE + path);
        await p.getByTestId("skeleton").first().waitFor({ timeout: 5000 });
        assert.equal(await p.getByTestId(ready).count(), 0, `${path}: data shown before the skeleton`);
        await p.getByTestId(ready).waitFor({ timeout: 15000 });
        assert.equal(await p.getByTestId("skeleton").count(), 0, `${path}: skeleton left after data`);
      }
      // the drawer's charts have their own skeleton
      await p.goto(BASE + "/resources");
      await p.getByTestId("res-i-sim-85").click();
      await p.getByTestId("drawer-skeleton").waitFor({ timeout: 5000 });
      await p.getByTestId("resource-drawer").getByText("CPU utilisation").waitFor({ timeout: 15000 });
      await slow.close();
    });

    await step("Overview: KPI cards show the API's rupee amounts (en-IN), donut and cost line render", async () => {
      await page.goto(BASE + "/");
      const s = await getJSON("/api/summary");
      assert.equal(s.currency, "INR");
      assert.equal(s.symbol, RUPEE);
      for (const [k, field] of [["kpi-cost", "monthly_cost"], ["kpi-waste", "waste_cost"], ["kpi-potential", "potential_saving"], ["kpi-realised", "realised_saving"]]) {
        const el = page.getByTestId(`${k}-value`);
        await el.filter({ hasText: RUPEE }).waitFor({ timeout: 15000 });
        const v = (await el.innerText()).trim();
        assert.match(v, money, `${k} = ${v}`);
        assert.equal(v, inrHead(s[field]), `${k}: shown ${v}, API ${s[field]}`);
      }
      assert.ok(s.monthly_cost >= 1e5, "the demo bill is above one lakh, so the headline has no paise");
      assert.ok(!/\./.test(await page.getByTestId("kpi-cost-value").innerText()));
      assert.ok(s.waste_cost > 0);
      const how = await page.getByTestId("how-cost").innerText();
      assert.match(how, new RegExp(`US dollars, converted at the configured rate, ${RUPEE}${s.usd_to_inr} per dollar\\) times 730 hours`));
      // the cost chart's y axis uses Indian compact ticks (k, L, Cr), never K / M / B or $
      const ticks = await page.getByTestId("cost-chart").locator(".recharts-yAxis .recharts-cartesian-axis-tick-value").allTextContents();
      assert.ok(ticks.length >= 3 && ticks.every((t) => new RegExp(`^${RUPEE}\\d+(\\.\\d)?(k|L|Cr)?$`).test(t)), `ticks ${ticks}`);
      assert.ok(ticks.some((t) => /L$/.test(t)), `a lakh tick: ${ticks}`);
      // the rupee sign is drawn from the bundled latin-ext faces, not a fallback font
      await page.evaluate(() => document.fonts.ready);
      const faces = await page.evaluate(rupeeFaces);
      assert.ok(faces.some((f) => f.startsWith("Source Serif 4 Variable")), `serif rupee face loaded: ${faces}`);
      assert.ok(faces.some((f) => f.startsWith("IBM Plex Sans")), `sans rupee face loaded: ${faces}`);
      await page.locator(".recharts-pie-sector").first().waitFor();
      assert.ok((await page.locator(".recharts-pie-sector").count()) >= 2, "donut has sectors");
      await page.getByTestId("cost-chart").locator(".recharts-line-curve").first().waitFor({ state: "attached" });
      assert.equal(await page.getByTestId("cost-chart").locator(".recharts-line-curve").count(), 2);
      assert.match(await page.getByTestId("clock").innerText(), /2026-11-18 00:00/);
      await shot(page, "overview");
      await checkDesign(page, "Overview");
    });

    await step("Resources: table, sorting, drawer with CPU / memory / network charts", async () => {
      await page.getByTestId("nav-resources").click();
      const table = page.getByTestId("resources-table");
      await table.locator("tbody tr").first().waitFor();
      assert.equal(await table.locator("tbody tr").count(), 17);
      await page.getByTestId("res-i-sim-101").getByText("protected").waitFor();
      const res = await getJSON("/api/resources");
      const i85 = res.find((r) => r.id === "i-sim-85");
      assert.equal(i85.currency, "INR");
      assert.match(await page.getByTestId("res-i-sim-85").innerText(), new RegExp(inr(i85.monthly_cost).replace(/[.$]/g, "\\$&")));
      await shot(page, "resources");
      await checkDesign(page, "Resources");
      await page.getByTestId("res-i-sim-85").click();
      const drawer = page.getByTestId("resource-drawer");
      await drawer.getByText("CPU utilisation").waitFor();
      await drawer.locator(".recharts-line-curve").nth(3).waitFor({ state: "attached" });     // cpu avg, cpu max, memory, network
      assert.equal(await drawer.locator(".recharts-line-curve").count(), 4);
      await shot(page, "resource-drawer", { fullPage: false });
      assert.deepEqual(await page.evaluate(styleViolations), [], "drawer: flat-design violations");
      await page.keyboard.press("Escape");
    });

    await step("Recommendations: approve -> execute stop_instance on i-sim-85", async () => {
      await page.getByTestId("nav-recommendations").click();
      const row = page.getByTestId("rec-i-sim-85-stop_instance");
      await row.waitFor();
      const recs = await getJSON("/api/recommendations");
      const r85 = recs.find((r) => r.resource_id === "i-sim-85" && r.action === "stop_instance");
      assert.ok((await row.innerText()).includes(inr(r85.est_monthly_saving)), "saving shown in rupees");
      const pending = recs.filter((r) => r.status === "open" && r.action !== "monitor").reduce((a, r) => a + r.est_monthly_saving, 0);
      assert.equal(await page.getByTestId("pending-saving").innerText(), inr(pending));
      await shot(page, "recommendations");
      await checkDesign(page, "Recommendations");
      await row.getByRole("button", { name: "Approve" }).click();
      await row.locator('[data-status="approved"]').waitFor();
      await page.getByTestId("toast-ok").filter({ hasText: "Approved" }).waitFor();
      await row.getByRole("button", { name: "Execute" }).click();
      await row.locator('[data-status="done"]').waitFor({ timeout: 30000 });
      await page.getByTestId("toast-ok").filter({ hasText: "Executed" }).waitFor();
      assert.match(await row.innerText(), new RegExp(OPERATOR));
      const r = await getJSON("/api/resources/i-sim-85");
      assert.equal(r.state, "stopped");
    });

    await step("History: action logged with approver, then undo restores the instance", async () => {
      await page.getByTestId("nav-history").click();
      const row = page.getByTestId("act-i-sim-85-stop_instance");
      await row.waitFor();
      const text = await row.innerText();
      assert.match(text, /success/);
      assert.ok(text.includes(RUPEE), "saving per month in rupees");
      assert.ok(text.split(OPERATOR).length - 1 >= 2, "approved by and executed by the operator");
      await row.getByRole("button", { name: /Undo/ }).click();
      await row.locator(".badge.status-undone").waitFor();
      await page.getByTestId("toast-ok").filter({ hasText: "Undone" }).waitFor();
      const r = await getJSON("/api/resources/i-sim-85");
      assert.equal(r.state, "running");
      const recs = await getJSON("/api/recommendations?status=undone");
      assert.ok(recs.some((x) => x.resource_id === "i-sim-85"));
      await page.waitForTimeout(4500);                                  // let the toasts fade for the screenshot
      await shot(page, "history");
      await checkDesign(page, "History");
    });

    await step("Overview after undo: cost back to the original, actions visible", async () => {
      await page.getByTestId("nav-overview").click();
      const s = await getJSON("/api/summary");
      await page.getByTestId("kpi-cost-value").filter({ hasText: RUPEE }).waitFor();
      assert.equal(await page.getByTestId("kpi-cost-value").innerText(), inrHead(s.monthly_cost));
    });

    await step("Model: Tables A-D, per-class, coverage chart, figures, interpretation", async () => {
      await page.getByTestId("nav-model").click();
      await page.getByTestId("table-a").waitFor();
      assert.ok((await page.getByTestId("table-a").locator("tbody tr").count()) >= 4);
      assert.equal(await page.getByTestId("table-c").locator("tbody tr").count(), 7);
      assert.equal(await page.getByTestId("table-d").locator("tbody tr").count(), 3);
      const mm = await getJSON("/api/model");
      const tdText = await page.getByTestId("table-d").innerText();
      assert.ok(tdText.includes(inr(mm.tables.D[0].bill_inr)), "Table D bill in rupees");
      assert.ok(!tdText.includes("$"), "Table D shows no dollar amounts");
      assert.match(await page.getByTestId("table-d-note").innerText(),
        new RegExp(`Computed in US dollars from the assumed price of \\$0\\.048 per vCPU-hour, shown here at ${RUPEE}${mm.money.usd_to_inr} per dollar\\.`));
      assert.ok((await page.getByTestId("table-b").locator("tbody tr").count()) >= 5);
      assert.equal(await page.getByTestId("per-class").locator("tbody tr").count(), 4);
      assert.equal(await page.getByTestId("coverage-chart").locator(".recharts-line-curve").count(), 2);
      assert.equal(await page.getByTestId("interpretation").locator("li").count(), 4);
      for (const k of ["fig1", "fig2", "fig3"]) {
        const img = page.getByTestId(`img-${k}`);
        await img.scrollIntoViewIfNeeded();
        await page.waitForFunction((el) => el.complete && el.naturalWidth > 0, await img.elementHandle());
      }
      await page.getByTestId("about-build").getByText("Bitbrains").waitFor();
      await page.evaluate(() => window.scrollTo(0, 0));
      await shot(page, "model");
      await checkDesign(page, "Model");
    });

    await step("Advance 1 day from the Overview moves the simulated clock", async () => {
      await page.getByTestId("nav-overview").click();
      await page.getByTestId("job-advance").click();
      await page.getByTestId("toast-ok").filter({ hasText: "Advance 1 day done" }).waitFor({ timeout: 60000 });
      await page.getByTestId("clock").filter({ hasText: "2026-11-19 00:00" }).waitFor();
      const s = await getJSON("/api/summary");
      assert.equal(s.cost_history.at(-1).day, "2026-11-19");
    });

    await step("Terms of use and Privacy pages are linked from the footer", async () => {
      for (const [link, id, words] of [["link-terms", "terms", /provided as is/], ["link-privacy", "privacy", /no personal data/]]) {
        for (const b of await page.locator(".toast-close").all()) await b.click();   // clear old toasts for the screenshot
        await page.getByTestId(link).click();
        const art = page.getByTestId(id);
        await art.waitFor();
        const text = await art.innerText();
        assert.match(text, words);
        assert.match(text, /19 November 2026/);
        assert.match(await page.locator("main").innerText(), /Batch A7-16, Mohan Babu University/);
        const n = text.split(/\s+/).filter(Boolean).length;
        assert.ok(n <= 360, `${id}: ${n} words`);
        await shot(page, id);
        await checkDesign(page, id);
      }
    });

    await step("No request leaves the host (fonts are bundled)", async () => {
      assert.deepEqual(external, []);
    });

    await step("No uncaught page errors", async () => {
      assert.deepEqual(consoleErrors, []);
    });
  } catch (e) {
    failures++;
    results.push(`  FAIL setup: ${e.message}`);
    console.error(e);
    try {
      console.error(fs.readFileSync(path.join(tmp, "server.log"), "utf8").slice(-3000));
    } catch (_) {}
  } finally {
    if (browser) await browser.close();
    stop();
    await sleep(300);
    if (!process.env.E2E_KEEP_DB) fs.rmSync(tmp, { recursive: true, force: true });
  }
  console.log(`dashboard e2e against ${BASE}\n${results.join("\n")}`);
  console.log(failures ? `\n${failures} step(s) failed` : `\nall ${results.length} steps passed · screenshots in docs/screenshots/`);
  process.exit(failures ? 1 : 0);
})();
