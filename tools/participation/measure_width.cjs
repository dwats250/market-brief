// Real-layout width check for the participation section (offline). Loads each page at each viewport width with device
// emulation (a 390 px viewport lays out at 390 px, unlike `chrome --headless --window-size`, which lays out at 500 px
// and crops), once with every disclosure closed and once with every disclosure open, and prints
// document.documentElement.scrollWidth beside the configured viewport width (not innerWidth, which a mobile
// emulation grows to fit overflowing content). Any page whose scrollWidth differs fails the run.
//
//   PLAYWRIGHT_MODULE=/path/to/playwright-core node tools/participation/measure_width.cjs SITE_DIR route [route ...]
//
// SITE_DIR is served from a local loopback server started here; every other origin is blocked.
const http = require('node:http');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require(process.env.PLAYWRIGHT_MODULE);

const [site, ...routes] = process.argv.slice(2);
const WIDTHS = [320, 390, 412, 800, 1140];
const TYPES = { '.html': 'text/html', '.css': 'text/css', '.js': 'text/javascript', '.svg': 'image/svg+xml',
  '.woff2': 'font/woff2', '.png': 'image/png', '.ico': 'image/x-icon' };

const server = http.createServer((req, res) => {
  let file = path.join(site, decodeURIComponent(new URL(req.url, 'http://x').pathname));
  if (!file.startsWith(path.resolve(site))) { res.writeHead(403); return res.end(); }
  if (fs.existsSync(file) && fs.statSync(file).isDirectory()) file = path.join(file, 'index.html');
  if (!fs.existsSync(file)) { res.writeHead(404); return res.end(); }
  res.writeHead(200, { 'content-type': TYPES[path.extname(file)] || 'application/octet-stream' });
  fs.createReadStream(file).pipe(res);
});

(async () => {
  await new Promise(done => server.listen(0, '127.0.0.1', done));
  const origin = `http://127.0.0.1:${server.address().port}`;
  const browser = await chromium.launch({ executablePath: '/usr/bin/google-chrome', args: ['--no-sandbox'] });
  let bad = 0;
  try {
    for (const route of routes) {
      for (const width of WIDTHS) {
        const context = await browser.newContext({ viewport: { width, height: 900 }, isMobile: width < 600,
          hasTouch: width < 600 });
        const page = await context.newPage();
        await page.route('**/*', r => new URL(r.request().url()).origin === origin ? r.continue() : r.abort());
        await page.goto(`${origin}/${route.replace(/^\//, '')}`);
        const measure = () => page.evaluate(w => ({ scroll: document.documentElement.scrollWidth, view: w }), width);
        const closed = await measure();
        const sections = await page.locator('#participation, #participation-reference').count();
        await page.evaluate(() => document.querySelectorAll('details').forEach(d => { d.open = true; }));
        const open = await measure();
        const wide = await page.evaluate(w => {
          const out = [];
          for (const el of document.querySelectorAll('#participation *, #participation-reference *')) {
            const r = el.getBoundingClientRect();
            if (r.right > w + 0.5) out.push(el.tagName.toLowerCase() + (el.className ? '.' + el.className : '')
              + ' ' + Math.round(r.right));
          }
          return out.slice(0, 4);
        }, width);
        const ok = closed.scroll === closed.view && open.scroll === open.view;
        bad += ok ? 0 : 1;
        console.log(`${ok ? 'ok ' : 'BAD'} ${route} @${width}: closed ${closed.scroll}/${closed.view}  open ${open.scroll}/${open.view}`
          + `  participation blocks ${sections}${wide.length ? '  overflowing: ' + wide.join('; ') : ''}`);
        await context.close();
      }
    }
  } finally {
    await browser.close();
    server.close();
  }
  process.exit(bad ? 1 : 0);
})();
