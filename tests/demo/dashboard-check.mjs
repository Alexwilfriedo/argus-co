// Opens a built dashboard in a real browser and reports what a reader gets: screens, links, video playback, captures, live updates.
// Usage, from a folder holding node_modules: node dashboard-check.mjs INDEX_URL [--watch STOP_FILE --case SLUG]
import { existsSync } from 'node:fs';
import { createRequire } from 'node:module';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const { chromium } = createRequire(path.join(process.cwd(), 'argus.js'))('@playwright/test');
const [index, ...options] = process.argv.slice(2);
const option = (name) => (options.includes(name) ? options[options.indexOf(name) + 1] : '');
const local = index.startsWith('file:');
const report = { external: [], console: [], broken: [], pages: 0 };

const browser = await chromium.launch();
const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
if (local) await context.setOffline(true);
await context.route('**/*', (route) => {
  const url = route.request().url();
  if (local ? url.startsWith('file:') : new URL(url).origin === new URL(index).origin) return route.continue();
  report.external.push(url);
  return route.abort();
});

async function open(url) {
  const page = await context.newPage();
  page.on('console', (message) => { if (message.type() === 'error') report.console.push(`${url} · ${message.text()}`); });
  page.on('pageerror', (error) => report.console.push(`${url} · ${error.message}`));
  await page.goto(url);
  await page.waitForSelector('h1');
  report.pages += 1;
  return page;
}
async function links(page) {
  const found = await page.$$eval('a[href]', (nodes) => nodes.map((node) => new URL(node.getAttribute('href'),
        document.baseURI).href.split('#')[0]));
  for (const url of new Set(found)) {
    const ok = local ? existsSync(fileURLToPath(url)) : (await context.request.head(url)).ok();
    if (!ok) report.broken.push(`${page.url()} -> ${url}`);
  }
  return found;
}
/** Plays every video of the page and says whether images really decoded. */
async function media(page) {
  return page.evaluate(async () => {
    const videos = [];
    for (const video of document.querySelectorAll('video')) {
      video.muted = true;
      await video.play().catch(() => {});
      await new Promise((done) => { const until = Date.now() + 5000; const tick = () => (video.currentTime > 0.15 || Date.now() > until
              ? done() : setTimeout(tick, 50)); tick(); });
      videos.push({ played: video.currentTime > 0.15, width: video.videoWidth, error: video.error ? video.error.code : 0,
          clock: document.querySelector('.tc').textContent });
      video.pause();
    }
    const images = [...document.querySelectorAll('.capt img')];
    await Promise.all(images.map((image) => image.decode().catch(() => {})));
    return { videos, images: images.map((image) => image.naturalWidth) };
  });
}
/** How far a page spills past the window, and the words a too narrow column cuts in two (commands and code apart). */
function fit() {
  const wide = Math.max(document.documentElement.scrollWidth, document.body.scrollWidth);
  const cut = [];
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    const host = node.parentElement;
    if (!host || host.closest('.cmd, pre, script, style, svg') || !host.getClientRects().length) continue;
    for (const word of node.data.matchAll(/[\p{L}\p{N}]{2,}/gu)) {
      const range = document.createRange();
      range.setStart(node, word.index);
      range.setEnd(node, word.index + word[0].length);
      const lines = new Set([...range.getClientRects()].filter((box) => box.width > 0).map((box) => Math.round(box.top)));
      if (lines.size > 1) cut.push(word[0]);
    }
  }
  return { overflow: Math.max(0, wide - window.innerWidth), cut };
}
const WIDTHS = [390, 639, 640, 768, 900, 1024, 1100, 1440];
/** Every width a reader may have, phone to desktop: nothing to scroll sideways, no word cut. */
async function widths(urls) {
  const result = { checked: 0, problems: [] };
  for (const url of urls) {
    const page = await open(url);
    for (const width of WIDTHS) {
      await page.setViewportSize({ width, height: 900 });
      const found = await page.evaluate(fit);
      result.checked += 1;
      if (found.overflow) result.problems.push(`${path.basename(url)} ${width} px : dépasse de ${found.overflow} px`);
      if (found.cut.length) result.problems.push(`${path.basename(url)} ${width} px : ${found.cut.length} mot(s) coupé(s), dont ${found.cut[0]}`);
    }
    await page.close();
  }
  return result;
}
/** What the reader sees first: which screen, its headline, its buttons, and whether the font really loaded. */
const screen = (page) => page.evaluate(async () => {
  await document.fonts.ready;
  return { stage: window.ARGUS_DATA.stage, h1: document.querySelector('h1').innerText.replace(/\s+/g, ' '),
    nav: [...document.querySelectorAll('.navl a')].map((node) => node.textContent),
    buttons: [...document.querySelectorAll('button.button, a.button')].map((node) => node.textContent),
      text: document.getElementById('contenu').innerText,
    font: document.fonts.check('700 15px "JetBrains Mono"') && [...document.fonts].some((font) => font.status === 'loaded'),
    towers: document.querySelectorAll('.city svg a').length, ghosts: document.querySelectorAll('.city svg .gh').length };
});

if (option('--watch')) {
  // Live: the campaign page and one case page stay open while a real run writes results.
  const board = await open(index);
  const one = await open(new URL(`cas/${option('--case')}.html`, index).href);
  await board.evaluate(() => { window.argusKept = true; });
  await one.evaluate(() => { const video = document.querySelector('video'); video.muted = true; video.loop = true; video.argusKept = true; return video.play(); });
  const seen = { running: false, progress: false, passed: [], revisions: new Set() };
  console.log('ready');
  while (!existsSync(option('--watch'))) {
    const now = await board.evaluate(() => ({ running: document.querySelector('.quiz')?.innerText ?? '',
          passed: window.ARGUS_DATA.totals.passed, revision: window.ARGUS_DATA.revision }));
    seen.running ||= now.running.length > 0;
    seen.progress ||= /étape \d+ sur \d+/.test(now.running);
    seen.revisions.add(now.revision);
    if (seen.passed.at(-1) !== now.passed) seen.passed.push(now.passed);
    await board.waitForTimeout(150);
  }
  await board.waitForTimeout(2500);
  const shown = await board.evaluate(() => ({ kept: window.argusKept === true, passed: window.ARGUS_DATA.totals.passed,
        h1: document.querySelector('h1').innerText }));
  const video = await one.evaluate(() => { const node = document.querySelector('video'); return { kept: node.argusKept === true,
        paused: node.paused, time: node.currentTime }; });
  Object.assign(report, { live: { ...seen, revisions: seen.revisions.size, shown, video } });
} else {
  const board = await open(index);
  Object.assign(report, await screen(board), { title: await board.title() });
  const cases = [...new Set((await links(board)).filter((url) => url.includes('/cas/')))];
  if (report.stage === 'campaign') {
    report.rows = await board.locator('.cas a.row').count();
    await board.goto(`${index}#statut=failed`);
    await board.reload();
    report.failedRows = await board.locator('.cas a.row').count();
    await board.locator('#filtre-q').pressSequentially('double');
    report.search = { focused: await board.evaluate(() => document.activeElement.id), rows: await board.locator('.cas a.row').count() };
  }
  for (const name of ['plan.html', 'inventaire.html']) {
    const page = await open(new URL(name, index).href);
    cases.push(...(await links(page)).filter((url) => url.includes('/cas/')));
    report[name] = await screen(page);
    if (name === 'plan.html') report.scenarios = await page.locator('details.bloc').count();
    await page.close();
  }
  report.cases = [];
  for (const url of new Set(cases)) {
    const page = await open(url);
    await links(page);
    const found = { slug: path.basename(new URL(url).pathname, '.html'), status: await page.locator('.tags .pill').first().innerText(),
      ...(await media(page)) };
    const jump = page.getByRole('button', { name: 'Voir dans la vidéo l’étape 3', exact: true });
    if (await jump.count()) { await jump.click(); found.seek = await page.evaluate(() => document.querySelector('video').currentTime); }
    found.text = await page.locator('main').innerText();
    found.noMedia = await page.locator('.sansmedia').count();
    report.cases.push(found);
    if (report.cases.length === 1) {
      // Phone layout under 640 px: the proof comes before the steps, and the menu gives way.
      const layout = async (width) => { await page.setViewportSize({ width,
            height: 900 }); return page.evaluate(() => ({ nav: getComputedStyle(document.querySelector('.navl')).display,
        proofFirst: document.querySelector('.lecteur, .sansmedia').getBoundingClientRect().top < document.querySelector('.etape').getBoundingClientRect().top,
        overflow: document.documentElement.scrollWidth > window.innerWidth })); };
      report.phone = { 390: await layout(390), 639: await layout(639), 640: await layout(640) };
    }
    await page.close();
  }
  report.fit = await widths([index, new URL('plan.html', index).href, ...[...new Set(cases)].slice(0, 1)]);
  if (!local) {
    const video = await board.evaluate(() => window.ARGUS_DATA.cases.flatMap((item) => item.attempts.map((attempt) => attempt.video)).find(Boolean));
    if (video) {
      const part = await context.request.get(new URL(`../${video}`, index).href, { headers: { Range: 'bytes=0-99' } });
      report.range = { status: part.status(), length: (await part.body()).length, header: part.headers()['content-range'] ?? '' };
    }
  }
}
await browser.close();
console.log(JSON.stringify(report));
