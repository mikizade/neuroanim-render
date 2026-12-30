// VB001 Henker — Node.js + ffmpeg pipeline, browser-side compositor.
// Each frame is a pure function of t: background pan -> branch multiply ->
// fog -> 3D actor (three.js, transparent) -> snow -> branding -> karaoke -> fade.
import * as THREE from 'three';
import { ReadyActor } from './actor_ready.js';
import { FPS, W, H, DURATION, TITLE_END, walkPanPx, walkPhase, SEGMENTS, actorYaw } from './timeline.js';
import { drawBranding, Subtitles, buildSentences } from './overlays.js';

const Q = new URLSearchParams(location.search);
const ASSETS = Q.get('assets') || '/assets';
// clean animation by default: no title card, no logo box, no subtitles (?clean=0 re-enables them)
const CLEAN = Q.get('clean') !== '0';
const BR_H = 640, BR_PAD = 24, BR_PARALLAX = 1.35;
const FOG_Y = 790, FOG_H = 240;

const out = document.getElementById('out');
const glCanvas = document.getElementById('gl');
const ctx = out.getContext('2d');

function loadImg(src) {
  return new Promise((res, rej) => {
    const im = new Image();
    im.onload = () => res(im);
    im.onerror = () => rej(new Error('image load failed: ' + src));
    im.src = src;
  });
}
function mkCanvas(w, h) {
  const c = document.createElement('canvas');
  c.width = Math.max(1, Math.round(w)); c.height = Math.max(1, Math.round(h));
  return c;
}

// --- fonts, data and images -------------------------------------------------
await Promise.all([
  document.fonts.load('700 54px DejaVuSansBold'),
  document.fonts.load('400 24px DejaVuSansReg'),
  document.fonts.load('700 34px DejaVuSansBold'),
  document.fonts.load('400 34px DejaVuSansReg'),
]);
await document.fonts.ready;
const [bgImg, brImg, words, snow] = await Promise.all([
  loadImg(`${ASSETS}/layered_bg.jpg`),
  loadImg(`${ASSETS}/layered_branches.jpg`),
  fetch(`${ASSETS}/vo/words.json`).then((r) => r.json()),
  fetch(`${ASSETS}/snow.json`).then((r) => r.json()),
]);

// --- timeline facts ---------------------------------------------------------
const totalFrames = Math.round(DURATION * FPS);
let maxPan = 0;
for (let i = 0; i < totalFrames; i++) maxPan = Math.max(maxPan, walkPanPx(i / FPS));
maxPan = Math.ceil(maxPan);

// --- background plate (overscanned horizontally for the walk pan) ----------
const bgCanvas = mkCanvas(W + maxPan, 10);
{
  let bw = W + maxPan;
  let bh = Math.round(bw * bgImg.height / bgImg.width);
  if (bh < H) { bh = H; bw = Math.max(bw, Math.round(bh * bgImg.width / bgImg.height)); }
  bgCanvas.width = bw; bgCanvas.height = bh;
  const c = bgCanvas.getContext('2d');
  c.imageSmoothingEnabled = true; c.imageSmoothingQuality = 'high';
  c.drawImage(bgImg, 0, 0, bw, bh);
}
const bgOy = Math.max(0, Math.floor((bgCanvas.height - H) / 2));

// --- foreground branches: darkness factor band (multiply) -------------------
const branchCanvas = mkCanvas(W + 2 * BR_PAD + Math.ceil(maxPan * BR_PARALLAX), BR_H);
{
  const br_bw = branchCanvas.width;
  const br_bh = Math.max(BR_H, Math.round(br_bw * brImg.height / brImg.width));
  const tmp = mkCanvas(br_bw, br_bh);
  const tc = tmp.getContext('2d');
  tc.imageSmoothingQuality = 'high';
  tc.drawImage(brImg, 0, 0, br_bw, br_bh);
  const src = tc.getImageData(0, 0, br_bw, BR_H).data;
  const raw = mkCanvas(br_bw, BR_H);
  const rc = raw.getContext('2d');
  const im = rc.createImageData(br_bw, BR_H);
  const outD = im.data;
  for (let y = 0; y < BR_H; y++) {
    const taper = y < 520 ? 1.0 : 1.0 - (y - 520) / (BR_H - 520);
    for (let x = 0; x < br_bw; x++) {
      const i = (y * br_bw + x) * 4;
      const lum = (src[i] + src[i + 1] + src[i + 2]) / 3;
      let fac = Math.min(1, Math.max(0, lum / 30.0));
      fac = 1.0 - (1.0 - fac) * taper;
      const v = Math.round(fac * 255);
      outD[i] = v; outD[i + 1] = v; outD[i + 2] = v; outD[i + 3] = 255;
    }
  }
  rc.putImageData(im, 0, 0);
  // blur 1.2px then bake the 0.9 strength: mix = 1 - (1-f)*0.9
  const bc = branchCanvas.getContext('2d');
  bc.filter = 'blur(1.2px)';
  bc.drawImage(raw, 0, 0);
  bc.filter = 'none';
  const bd = bc.getImageData(0, 0, br_bw, BR_H);
  const d = bd.data;
  for (let i = 0; i < d.length; i += 4) {
    const f = d[i] / 255;
    const mix = 1.0 - (1.0 - f) * 0.9;
    const v = Math.round(Math.min(1, Math.max(0, mix)) * 255);
    d[i] = v; d[i + 1] = v; d[i + 2] = v; d[i + 3] = 255;
  }
  bc.putImageData(bd, 0, 0);
}

// --- ground fog sprite (port of berufe_lang._make_fog_sprite) ---------------
const hash01 = (n) => { const x = Math.sin(n * 12.9898) * 43758.5453; return x - Math.floor(x); };
const fogCanvas = mkCanvas(2112, FOG_H);
{
  const raw = mkCanvas(2112, FOG_H);
  const rc = raw.getContext('2d');
  for (let i = 0; i < 30; i++) {
    const cx = hash01(i * 3.7 + 11) * 2112;
    const cy = FOG_H * (0.35 + 0.5 * hash01(i * 9.1 + 4));
    const rx = 220 + 420 * hash01(i * 5.3 + 2);
    const ry = 26 + 44 * hash01(i * 7.9 + 6);
    const a = Math.floor(16 + 30 * hash01(i * 13.7 + 1));
    rc.fillStyle = `rgba(190,205,225,${a / 255})`;
    rc.beginPath(); rc.ellipse(cx, cy, rx, ry, 0, 0, Math.PI * 2); rc.fill();
  }
  const fc = fogCanvas.getContext('2d');
  fc.filter = 'blur(16px)';
  fc.drawImage(raw, 0, 0);
  fc.filter = 'none';
}

// --- three.js actor ---------------------------------------------------------
const renderer = new THREE.WebGLRenderer({ canvas: glCanvas, antialias: true, alpha: true, preserveDrawingBuffer: true });
renderer.setSize(W, H, false);
renderer.setPixelRatio(1);
renderer.outputColorSpace = THREE.SRGBColorSpace;
renderer.toneMapping = THREE.ACESFilmicToneMapping;
renderer.toneMappingExposure = 1.24;
renderer.shadowMap.enabled = true;
renderer.shadowMap.type = THREE.PCFSoftShadowMap;
renderer.setClearColor(0x000000, 0);

const scene = new THREE.Scene();
const camera = new THREE.PerspectiveCamera(30, W / H, 0.1, 40);
camera.position.set(0, 1.02, 6.0);
camera.lookAt(0, 1.02, 0);

scene.add(new THREE.HemisphereLight(0x93a6c8, 0x0a0c12, 0.46));

const key = new THREE.DirectionalLight(0xd6def0, 3.0);
key.position.set(-3.2, 4.6, 3.4); key.castShadow = true;
key.shadow.mapSize.set(1024, 1024);
key.shadow.camera.left = -2.4; key.shadow.camera.right = 2.4;
key.shadow.camera.top = 2.6; key.shadow.camera.bottom = -0.5;
key.shadow.camera.near = 0.5; key.shadow.camera.far = 14;
key.shadow.bias = -0.0012; key.shadow.radius = 3.0;
key.target.position.set(-0.70, 1.0, 0);
scene.add(key); scene.add(key.target);

const rim = new THREE.DirectionalLight(0xa9c8ff, 3.2);
rim.position.set(-4.5, 3.2, -4.0); rim.target.position.set(-0.70, 1.2, 0);
scene.add(rim); scene.add(rim.target);

const warmFill = new THREE.DirectionalLight(0xffb27a, 1.05);
warmFill.position.set(3.2, 1.1, 3.2); warmFill.target.position.set(-0.70, 1.0, 0);
scene.add(warmFill); scene.add(warmFill.target);

const warmRim = new THREE.DirectionalLight(0xff9a52, 0.95);
warmRim.position.set(3.6, 1.5, -2.6); warmRim.target.position.set(-0.70, 1.1, 0);
scene.add(warmRim); scene.add(warmRim.target);

const groundShadow = new THREE.Mesh(
  new THREE.PlaneGeometry(14, 8),
  new THREE.ShadowMaterial({ color: 0x03050a, opacity: 0.40 })
);
groundShadow.rotation.x = -Math.PI / 2;
groundShadow.position.set(-0.70, 0.004, 0);
groundShadow.receiveShadow = true;
scene.add(groundShadow);

const actor = new ReadyActor({ animBase: `${ASSETS}/anim/`, readyBase: `${ASSETS}/ready/` });
await actor.load();
actor.group.position.set(-0.70, 0, 0);
scene.add(actor.group);
actor.setupTimeline(SEGMENTS);

// --- subtitles --------------------------------------------------------------
const sentences = buildSentences(words, DURATION);
const subs = sentences.length ? new Subtitles(ctx, sentences, DURATION) : null;

// --- frame ------------------------------------------------------------------
function renderFrame(tRaw) {
  const t = Math.max(0.0, Math.min(DURATION - 1e-4, +tRaw));
  // 3D actor
  actor.group.rotation.y = actorYaw(t);
  actor.applyTimeline(t);
  const wp = walkPhase(t);
  actor.applySecondary(t, wp.local, wp.weight);
  actor.group.updateMatrixWorld(true);
  renderer.render(scene, camera);

  // 1) background crop (pan left)
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.globalAlpha = 1; ctx.globalCompositeOperation = 'source-over';
  ctx.imageSmoothingEnabled = true; ctx.imageSmoothingQuality = 'high';
  const pan = walkPanPx(t);
  const ox = Math.max(0, Math.min(bgCanvas.width - W, Math.round(pan)));
  ctx.drawImage(bgCanvas, ox, bgOy, W, H, 0, 0, W, H);

  // 2) swaying foreground branches (parallax pan + multiply)
  const sway = 1.1 * Math.sin(t * 0.45) + 0.5 * Math.sin(t * 1.3 + 1.0);
  ctx.save();
  ctx.globalCompositeOperation = 'multiply';
  ctx.translate(W / 2, 0);
  ctx.rotate(sway * Math.PI / 180);
  const bx = Math.max(0, Math.min(branchCanvas.width - (W + 2 * BR_PAD), Math.round(pan * BR_PARALLAX)));
  ctx.drawImage(branchCanvas, bx, 0, W + 2 * BR_PAD, BR_H, -(W / 2 + BR_PAD), 0, W + 2 * BR_PAD, BR_H);
  ctx.restore();

  // 3) ground fog drift
  const fox = Math.round(96 + 96 * Math.sin(t * 0.05 + 1));
  if (fox >= 0 && fox <= fogCanvas.width - W) {
    ctx.drawImage(fogCanvas, fox, 0, W, FOG_H, 0, FOG_Y, W, FOG_H);
  }

  // 3b) soft contact shadow under the boots (grounds the actor on the snow)
  {
    const cx = 725, cy = 887;
    const g = ctx.createRadialGradient(cx, cy, 2, cx, cy, 200);
    g.addColorStop(0.0, 'rgba(2,4,9,0.78)');
    g.addColorStop(0.40, 'rgba(2,4,9,0.55)');
    g.addColorStop(0.75, 'rgba(2,4,9,0.22)');
    g.addColorStop(1.0, 'rgba(2,4,9,0.0)');
    ctx.save();
    ctx.translate(cx, cy); ctx.scale(1, 0.15); ctx.translate(-cx, -cy);
    ctx.fillStyle = g;
    ctx.beginPath(); ctx.arc(cx, cy, 200, 0, Math.PI * 2); ctx.fill();
    ctx.restore();
  }

  // 4) actor layer (transparent WebGL canvas incl. ground shadow)
  ctx.drawImage(glCanvas, 0, 0);

  // 5) falling snow
  for (const [x0, y0, vy, vx, r, a, ph] of snow) {
    const yy = ((y0 + vy * t) % (H + 20) + (H + 20)) % (H + 20) - 10;
    const xx = ((x0 + vx * t + 12 * Math.sin(t * 0.7 + ph)) % (W + 20) + (W + 20)) % (W + 20) - 10;
    ctx.fillStyle = `rgba(232,238,248,${a / 255})`;
    ctx.beginPath(); ctx.ellipse(xx, yy, r, r, 0, 0, Math.PI * 2); ctx.fill();
  }

  // 6) optional overlays: title card / logo box + karaoke subtitles
  if (!CLEAN) {
    drawBranding(ctx, t);
    if (subs) subs.draw(t);
  }

  // 7) fade in (0.45 s) and fade out (last second)
  let fade = 1.0;
  if (t < 0.45) fade = Math.min(fade, 1 - Math.pow(1 - t / 0.45, 2));
  if (t > DURATION - 1.0) fade = Math.min(fade, Math.max(0.0, (DURATION - t) / 1.0));
  if (fade < 0.999) { ctx.fillStyle = `rgba(0,0,0,${1 - Math.max(0, fade)})`; ctx.fillRect(0, 0, W, H); }
  return true;
}

window.renderFrame = renderFrame;
window.meta = { duration: DURATION, fps: FPS, frames: totalFrames, maxPan, titleEnd: TITLE_END };
window.sceneReady = true;
