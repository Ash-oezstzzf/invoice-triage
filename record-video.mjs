// Records report.html as a ~1:50 walkthrough video (webm) with Playwright.
// Usage: node record-video.mjs   (uses Playwright from ../pinwall/node_modules and the installed Edge)
import { createRequire } from 'node:module';
import { pathToFileURL, fileURLToPath } from 'node:url';
import path from 'node:path';
import fs from 'node:fs';

const here = path.dirname(fileURLToPath(import.meta.url));
const require = createRequire(path.join(here, '..', 'pinwall', 'package.json'));
const { chromium } = require('playwright');

const outDir = path.join(here, 'video');
fs.rmSync(outDir, { recursive: true, force: true });

const browser = await chromium.launch({ channel: 'msedge' });
const context = await browser.newContext({
  viewport: { width: 1280, height: 720 },
  recordVideo: { dir: outDir, size: { width: 1280, height: 720 } },
});
const page = await context.newPage();
await page.goto(pathToFileURL(path.join(here, 'report.html')).href);
// Plain page: scroll down in steps, pausing so each part can be read (~1:50 total).
const height = await page.evaluate(() => document.body.scrollHeight - innerHeight);
const steps = 9;
await page.waitForTimeout(12000);
for (let i = 1; i <= steps; i++) {
  await page.evaluate((y) => window.scrollTo({ top: y, behavior: 'smooth' }), Math.round((height * i) / steps));
  await page.waitForTimeout(i === steps ? 14000 : 10500);
}
const video = page.video();
await context.close();
await browser.close();
const target = path.join(here, 'invoice-triage-demo.webm');
fs.renameSync(await video.path(), target);
fs.rmSync(outDir, { recursive: true, force: true });
console.log(target);
