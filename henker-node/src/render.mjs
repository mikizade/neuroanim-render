#!/usr/bin/env node
// VB001 Henker — Node.js + ffmpeg render pipeline.
// 1) headless Chromium (puppeteer-core) renders every frame in the browser
//    compositor (three.js actor + 2D scene layers + karaoke), one PNG per frame
// 2) ffmpeg encodes the PNG sequence + VO mp3 -> H.264/AAC 1920x1080@30 mp4
// 3) ffmpeg writes QA contact sheet + full-res stills
import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { execFileSync } from 'node:child_process';
import puppeteer from 'puppeteer-core';

const HERE = path.dirname(fileURLToPath(import.meta.url));
export const ROOT = path.resolve(HERE, '..');
const MIME = {
  '.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.mjs': 'text/javascript; charset=utf-8',
  '.json': 'application/json', '.glb': 'model/gltf-binary', '.gltf': 'model/gltf+json', '.bin': 'application/octet-stream',
  '.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.ttf': 'font/ttf', '.mp3': 'audio/mpeg', '.wav': 'audio/wav',
};

export function serve(root = ROOT) {
  return new Promise((resolve) => {
    const srv = http.createServer((req, rsp) => {
      const u = new URL(req.url, 'http://x');
      let p = decodeURIComponent(u.pathname);
      let file;
      if (p.startsWith('/three/')) file = path.join(ROOT, 'node_modules/three', p.slice(7));
      else if (p.startsWith('/src/')) file = path.join(ROOT, 'src', p.slice(5));
      else if (p.startsWith('/assets/')) file = path.join(ROOT, 'assets', p.slice(8));
      else file = path.join(root, p);
      const allowed = [ROOT, path.join(ROOT, 'node_modules', 'three')];
      if (!allowed.some((a) => file.startsWith(a))) { rsp.writeHead(403); return rsp.end(); }
      fs.readFile(file, (err, data) => {
        if (err) { rsp.writeHead(404); return rsp.end('not found'); }
        rsp.writeHead(200, { 'Content-Type': MIME[path.extname(file).toLowerCase()] || 'application/octet-stream', 'Cache-Control': 'no-store' });
        rsp.end(data);
      });
    });
    srv.listen(0, '127.0.0.1', () => resolve({ srv, port: srv.address().port }));
  });
}

function findChrome() {
  if (process.env.CHROME_BIN && fs.existsSync(process.env.CHROME_BIN)) return process.env.CHROME_BIN;
  const home = process.env.HOME || '';
  const globs = [
    path.join(home, '.cache/ms-playwright'), path.join(home, '.cache/puppeteer'),
  ];
  const cands = [];
  for (const g of globs) {
    if (!fs.existsSync(g)) continue;
    if (g.endsWith('ms-playwright')) {
      for (const d of fs.readdirSync(g)) if (d.startsWith('chromium-')) cands.push(path.join(g, d, 'chrome-linux64/chrome'), path.join(g, d, 'chrome-linux/chrome'));
    } else {
      for (const d of fs.readdirSync(g)) {
        if (d !== 'chrome') continue;
        for (const v of fs.readdirSync(path.join(g, d))) cands.push(path.join(g, d, v, 'chrome-linux64/chrome'));
      }
    }
  }
  cands.push('/usr/bin/google-chrome', '/usr/bin/google-chrome-stable', '/usr/bin/chromium', '/usr/bin/chromium-browser');
  for (const c of cands) if (fs.existsSync(c)) return c;
  throw new Error('No Chrome/Chromium found; set CHROME_BIN');
}

export async function launchBrowser(w = 1920, h = 1080) {
  const chrome = findChrome();
  return puppeteer.launch({
    executablePath: chrome, headless: 'new',
    args: ['--no-sandbox', '--disable-gpu', '--use-gl=swiftshader', '--enable-unsafe-swiftshader', '--hide-scrollbars',
      '--disable-dev-shm-usage', '--mute-audio', `--window-size=${w},${h}`, '--force-device-scale-factor=1',
      '--disable-background-timer-throttling', '--disable-renderer-backgrounding', '--disable-backgrounding-occluded-windows',
      '--disable-features=CalculateNativeWinOcclusion', '--font-render-hinting=none'],
    defaultViewport: { width: w, height: h, deviceScaleFactor: 1 },
    protocolTimeout: 180000,
  });
}

export async function openScene(port, html = 'src/scene.html') {
  const browser = await launchBrowser();
  const page = await browser.newPage();
  page.on('pageerror', (e) => console.error('[pageerror]', e.message));
  page.on('console', (m) => { if (m.type() === 'error') console.error('[page console]', m.text()); });
  await page.goto(`http://127.0.0.1:${port}/${html}`, { waitUntil: 'load', timeout: 120000 });
  await page.waitForFunction('window.sceneReady === true', { timeout: 180000 });
  return { browser, page };
}

// ---------------------------------------------------------------------------
function parseArgs(argv) {
  const a = {
    out: path.join(ROOT, 'out/vb001_henker_node_test.mp4'), framesDir: path.join(ROOT, 'frames'),
    workers: 8, crf: 18, preset: 'veryfast', audio: path.join(ROOT, 'assets/vo/vb001_pose_test.mp3'),
    start: 0, end: 0, sheet: '', stills: '1.0,4.6,8.6,12.9', noEncode: false, keepFrames: true, html: 'src/scene.html',
    jpegQuality: 0, fps: 30, sheetCols: 6, sheetSamples: 18, sheetTileW: 480,
  };
  for (let i = 0; i < argv.length; i++) {
    const k = argv[i];
    const next = () => argv[++i];
    if (k === '--out') a.out = path.resolve(next());
    else if (k === '--frames-dir') a.framesDir = path.resolve(next());
    else if (k === '--workers') a.workers = parseInt(next(), 10);
    else if (k === '--crf') a.crf = parseInt(next(), 10);
    else if (k === '--preset') a.preset = next();
    else if (k === '--audio') a.audio = path.resolve(next());
    else if (k === '--start') a.start = parseInt(next(), 10);
    else if (k === '--end') a.end = parseInt(next(), 10);
    else if (k === '--sheet') { const v = next(); a.sheet = v ? path.resolve(v) : ''; }
    else if (k === '--stills') a.stills = next().trim();
    else if (k === '--html') a.html = next();
    else if (k === '--no-encode') a.noEncode = true;
    else if (k === '--jpeg') a.jpegQuality = parseInt(next(), 10);
    else if (k === '--drop-frames') a.keepFrames = false;
    else if (k === '--help' || k === '-h') { console.log(fs.readFileSync(fileURLToPath(import.meta.url), 'utf8').split('\n').slice(1, 6).join('\n')); process.exit(0); }
    else throw new Error('unknown arg ' + k);
  }
  return a;
}

const frameName = (i) => `f_${String(i).padStart(5, '0')}.png`;

async function renderFrames(a, port) {
  fs.mkdirSync(a.framesDir, { recursive: true });
  // probe meta with one throw-away page
  const probe = await openScene(port, a.html);
  const meta = await probe.page.evaluate('window.meta');
  await probe.browser.close();
  // fix meta.fps if overridden
  const fps = a.fps;
  const total = Math.round(meta.duration * fps);
  const start = Math.max(0, Math.min(total, a.start));
  const end = a.end > 0 ? Math.max(start, Math.min(total, a.end)) : total;
  const idx = [];
  for (let i = start; i < end; i++) idx.push(i);
  console.log(`meta: duration=${meta.duration}s fps=${fps} total=${total} maxPan=${meta.maxPan}px  rendering ${idx.length} frames [${start}..${end - 1}] with ${a.workers} worker(s)`);

  const t0 = Date.now();
  let done = 0;
  const workers = Math.max(1, Math.min(a.workers, idx.length));
  const per = Math.ceil(idx.length / workers);
  await Promise.all(Array.from({ length: workers }, async (_, w) => {
    const my = idx.slice(w * per, (w + 1) * per);
    if (!my.length) return;
    let { browser, page } = await openScene(port, a.html);
    for (const i of my) {
      let ok = false, tries = 0;
      while (!ok) {
        try {
          await page.evaluate((t) => window.renderFrame(t), i / fps);
          const buf = await page.screenshot({ type: 'png', clip: { x: 0, y: 0, width: 1920, height: 1080 }, captureBeyondViewport: false });
          fs.writeFileSync(path.join(a.framesDir, frameName(i)), buf);
          ok = true;
        } catch (e) {
          tries++;
          console.error(`[worker ${w}] frame ${i} failed (try ${tries}): ${e.message}`);
          try { await browser.close(); } catch {}
          if (tries >= 4) throw e;
          ({ browser, page } = await openScene(port, a.html));
        }
      }
      done++;
      if (done % 30 === 0 || done === idx.length) {
        const el = (Date.now() - t0) / 1000;
        console.log(`  ${done}/${idx.length} frames  ${(el / done * 1000).toFixed(0)} ms/frame  (${(done / el).toFixed(1)} fps)`);
      }
    }
    await browser.close();
  }));
  const el = (Date.now() - t0) / 1000;
  console.log(`frames done in ${el.toFixed(1)}s (${(idx.length / el).toFixed(1)} fps)`);
  return { meta, fps, total, start, end };
}

function encode(a, info) {
  const outDir = path.dirname(a.out);
  fs.mkdirSync(outDir, { recursive: true });
  const n = info.end - info.start;
  const args = ['-v', 'error', '-y', '-framerate', String(info.fps), '-start_number', String(info.start),
    '-i', path.join(a.framesDir, 'f_%05d.png')];
  const hasAudio = a.audio && fs.existsSync(a.audio);
  if (hasAudio) {
    if (info.start > 0) args.push('-ss', (info.start / info.fps).toFixed(6));
    args.push('-i', a.audio);
  }
  args.push('-frames:v', String(n), '-map', '0:v:0');
  if (hasAudio) args.push('-map', '1:a:0');
  args.push('-c:v', 'libx264', '-preset', a.preset, '-crf', String(a.crf), '-pix_fmt', 'yuv420p',
    '-r', String(info.fps), '-movflags', '+faststart');
  if (hasAudio) args.push('-c:a', 'aac', '-b:a', '192k', '-ar', '48000', '-ac', '2', '-shortest');
  args.push(a.out);
  execFileSync('ffmpeg', args, { stdio: 'inherit' });
  console.log(`encoded ${a.out} (${(fs.statSync(a.out).size / 1e6).toFixed(2)} MB)`);
}

function qa(a, info) {
  const outDir = path.dirname(a.out);
  const stem = path.basename(a.out).replace(/\.[^.]+$/, '');
  if (a.sheet) {
    const cols = a.sheetCols, rows = Math.ceil(a.sheetSamples / cols);
    const dur = info.end > info.start && (info.end - info.start) < info.total ? (info.end - info.start) / info.fps : (info.total / info.fps);
    const step = (info.total / info.fps) / a.sheetSamples;
    // sample at (k + 0.5) * step, like the Python contact sheet
    const vf = `select='eq(n\\,${Math.round(0.5 * step * info.fps)})',scale=${a.sheetTileW}:-2,tile=${cols}x${rows}`;
    const sel = [];
    for (let k = 0; k < a.sheetSamples; k++) sel.push(Math.round((k + 0.5) * step * info.fps));
    const expr = sel.map((n) => `eq(n\\,${n})`).join('+');
    execFileSync('ffmpeg', ['-v', 'error', '-y', '-i', a.out, '-vf', `select='${expr}',scale=${a.sheetTileW}:-2,tile=${cols}x${rows}`, '-frames:v', '1', a.sheet], { stdio: 'inherit' });
    console.log('contact sheet:', a.sheet, `(${(fs.statSync(a.sheet).size / 1e6).toFixed(2)} MB)`);
    void dur; void vf;
  }
  if (a.stills) {
    for (const ts of a.stills.split(',').filter(Boolean)) {
      const t = parseFloat(ts);
      if (t >= (info.total / info.fps)) continue;
      const sp = path.join(outDir, `${stem}_still_${t.toFixed(1).padStart(4, '0')}s.png`);
      execFileSync('ffmpeg', ['-v', 'error', '-y', '-ss', String(t), '-i', a.out, '-frames:v', '1', sp], { stdio: 'inherit' });
      console.log('still:', sp);
    }
  }
}

async function main() {
  const a = parseArgs(process.argv.slice(2));
  const { srv, port } = await serve();
  try {
    const info = await renderFrames(a, port);
    if (!a.noEncode) {
      encode(a, info);
      if (a.sheet || a.stills) qa(a, info);
    }
    if (!a.keepFrames) fs.rmSync(a.framesDir, { recursive: true, force: true });
  } finally {
    srv.close();
  }
}

if (import.meta.url === `file://${process.argv[1]}`) {
  main().catch((e) => { console.error(e); process.exit(1); });
}
