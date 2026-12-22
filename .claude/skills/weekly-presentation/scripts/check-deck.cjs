// Walk every slide at two viewports; report overflow, navigation, loading and console errors, save screenshots.
// Usage: node check-deck.cjs <deck URL> [screenshot dir]. CHROME overrides the browser binary.
const fs = require('fs');
const os = require('os');
const path = require('path');

const [url, outDir = '/data/tmp/deck-qa'] = process.argv.slice(2);
if (!url) { console.error('usage: check-deck.cjs <deck URL> [screenshot dir]'); process.exit(2); }

// Global packages stay with the Node version that installed them, so look through all nvm versions.
function findPlaywright() {
  const root = path.join(os.homedir(), '.nvm/versions/node');
  const versions = fs.existsSync(root) ? fs.readdirSync(root) : [];
  const dirs = versions.map(v => path.join(root, v, 'lib/node_modules/playwright'));
  return dirs.reverse().find(fs.existsSync) || 'playwright';
}
const { chromium } = require(findPlaywright());

function findChrome() {
  const root = path.join(os.homedir(), '.cache/ms-playwright');
  const builds = fs.existsSync(root) ? fs.readdirSync(root).filter(d => /^chromium-\d+$/.test(d)) : [];
  builds.sort((a, b) => b.split('-')[1] - a.split('-')[1]);
  return builds.map(d => path.join(root, d, 'chrome-linux64/chrome')).find(fs.existsSync);
}

// Runs in the page: which slides are active, and what on them is cut off or not loaded.
function inspect([vw, vh]) {
  const slides = [...document.querySelectorAll('.slide')];
  const active = slides.flatMap((s, i) => (s.classList.contains('active') ? [i + 1] : []));
  const counter = document.getElementById('counter').textContent;
  const bad = new Set();
  for (const el of active.length ? slides[active[0] - 1].querySelectorAll('.slide-inner *') : []) {
    // Inside a figure only the text matters; shapes may bleed over the edge.
    if (el.closest('svg') && !['svg', 'text'].includes(el.tagName.toLowerCase())) continue;
    if (el.tagName === 'IMG' && !el.naturalWidth) bad.add(`image not loaded: ${el.alt}`);
    const clips = getComputedStyle(el).overflow !== 'visible' && !el.closest('svg');
    if (clips && (el.scrollWidth > el.clientWidth + 2 || el.scrollHeight > el.clientHeight + 2)) bad.add(`clipped: ${el.textContent.trim().slice(0, 40)}`);
    const b = el.getBoundingClientRect();
    if (b.width && b.height && (b.bottom > vh - 40 || b.right > vw - 4 || b.left < 0 || b.top < 0)) {
      bad.add(`${el.tagName}.${el.getAttribute('class') || ''} bottom=${Math.round(b.bottom)} right=${Math.round(b.right)}`);
    }
  }
  return { active: active.join(','), counter, bad: [...bad].slice(0, 6) };
}

(async () => {
  fs.mkdirSync(outDir, { recursive: true });
  const browser = await chromium.launch({ executablePath: process.env.CHROME || findChrome() });
  let problems = 0;
  const report = msg => { console.log(msg); problems++; };
  for (const [width, height] of [[1920, 1080], [1280, 720]]) {
    const page = await browser.newPage({ viewport: { width, height } });
    page.on('pageerror', e => report(`${width}: ${e}`));
    page.on('response', r => { if (r.status() >= 400 && !r.url().endsWith('/favicon.ico')) report(`${width}: HTTP ${r.status()} ${r.url()}`); });
    page.on('requestfailed', r => report(`${width}: request failed ${r.url()}`));
    page.on('console', m => { if (m.type() === 'error' && !/Failed to load resource/.test(m.text())) report(`${width}: ${m.text()}`); });
    await page.goto(url);
    await page.waitForTimeout(600);
    const count = await page.locator('.slide').count();
    if (!count) report(`${width}: no slides found`);
    for (let i = 0; i < count; i++) {
      const { active, counter, bad } = await page.evaluate(inspect, [width, height]);
      if (active !== `${i + 1}` || counter !== `${i + 1} / ${count}`) report(`${width}: expected slide ${i + 1}, active: ${active || 'none'}, counter: ${counter}`);
      if (bad.length) report(`${width} slide ${i + 1}: ${bad.join(' | ')}`);
      await page.screenshot({ path: path.join(outDir, `${width}-${String(i + 1).padStart(2, '0')}.png`) });
      await page.keyboard.press('ArrowRight');
      await page.waitForTimeout(650);
    }
    if (count > 1) {
      await page.keyboard.press('ArrowLeft');
      await page.waitForTimeout(650);
      const { active } = await page.evaluate(inspect, [width, height]);
      if (active !== `${count - 1}`) report(`${width}: ArrowLeft from the last slide leads to: ${active || 'none'}`);
    }
    await page.close();
  }
  await browser.close();
  console.log(problems ? `PROBLEMS: ${problems}` : 'QA OK');
  process.exit(problems ? 1 : 0);
})();
