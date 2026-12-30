// node src/preview.mjs "1.0,4.6,8.6,12.9" outdir [--html=src/scene.html]
import fs from 'node:fs';
import path from 'node:path';
import { serve, openScene, ROOT } from './render.mjs';

const times = process.argv[2].split(',').map(Number);
const outdir = path.resolve(process.argv[3] || path.join(ROOT, 'shots'));
let html = 'src/scene.html';
for (const a of process.argv.slice(4)) if (a.startsWith('--html=')) html = a.slice(7);
fs.mkdirSync(outdir, { recursive: true });
const { srv, port } = await serve();
const { browser, page } = await openScene(port, html);
console.log('meta', JSON.stringify(await page.evaluate('window.meta')));
for (const t of times) {
  const t0 = Date.now();
  await page.evaluate((t) => window.renderFrame(t), t);
  const buf = await page.screenshot({ type: 'png', clip: { x: 0, y: 0, width: 1920, height: 1080 } });
  const p = path.join(outdir, `prev_${t.toFixed(2).padStart(5, '0')}.png`);
  fs.writeFileSync(p, buf);
  console.log('saved', p, (Date.now() - t0) + 'ms');
}
await browser.close(); srv.close();
