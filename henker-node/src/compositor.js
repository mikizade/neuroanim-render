// VB001 Henker — Node.js + ffmpeg pipeline, browser-side compositor.
// Each frame is a pure function of t: background pan -> branch multiply ->
// fog -> 3D actor (three.js, transparent) -> snow -> branding -> karaoke -> fade.
// ?look=1 switches to the 10 s "dark cinematic" look test: medium shot with a slow
// push-in, moon-rim lighting + PBR environment, bloom, front fog, colour grade,
// vignette, film grain and 2.0:1 letterbox.
import * as THREE from 'three';
import { ReadyActor } from './actor_ready.js';
import {
  FPS, W, H, DURATION, TITLE_END, walkPanPx, walkPhase, SEGMENTS, actorYaw,
  LOOK_DURATION, LOOK_SEGMENTS, LOOK_WALK_SEGMENTS, lookPanPx, lookWalkWeightAt, lookZoom, lookYaw,
} from './timeline.js';
import { drawBranding, Subtitles, buildSentences } from './overlays.js';

const Q = new URLSearchParams(location.search);
const ASSETS = Q.get('assets') || '/assets';
// clean animation by default: no title card, no logo box, no subtitles (?clean=0 re-enables them)
const CLEAN = Q.get('clean') !== '0';
const LOOK = Q.get('look') === '1';
const DUR = LOOK ? LOOK_DURATION : DURATION;
const SEGS = LOOK ? LOOK_SEGMENTS : SEGMENTS;
const panFn = LOOK ? lookPanPx : walkPanPx;
const yawFn = LOOK ? lookYaw : actorYaw;
const BR_H = 640, BR_PAD = 96, BR_PARALLAX = 1.35;
const FOG_Y = 790, FOG_H = 240;
const FOV = 30;
const F_PX = (H / 2) / Math.tan((FOV * Math.PI / 180) / 2);
const CAM_Z0 = 6.0;
const ACTOR_X = -0.70;
const LOOK_CX = -0.15, LOOK_CY = 1.02;
const LOOK_BARS = 60; // 2.0:1 letterbox inside 1920x1080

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
const totalFrames = Math.round(DUR * FPS);
let maxPan = 0;
for (let i = 0; i < totalFrames; i++) maxPan = Math.max(maxPan, panFn(i / FPS));
maxPan = Math.ceil(maxPan);

// --- background plate (overscanned horizontally for the walk pan) ----------
const BG_MARGIN = LOOK ? 280 : 0;
const bgCanvas = mkCanvas(W + maxPan + 2 * BG_MARGIN, 10);
{
  let bw = W + maxPan + 2 * BG_MARGIN;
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

// --- film grain tile (look mode) --------------------------------------------
const grainCanvas = mkCanvas(256, 256);
{
  const gc = grainCanvas.getContext('2d');
  const id = gc.createImageData(256, 256);
  let seed = 1234567;
  const rnd = () => { seed = (seed * 1664525 + 1013904223) >>> 0; return seed / 4294967296; };
  for (let i = 0; i < id.data.length; i += 4) {
    const v = Math.floor(88 + rnd() * 96);
    id.data[i] = v; id.data[i + 1] = v; id.data[i + 2] = v; id.data[i + 3] = 255;
  }
  gc.putImageData(id, 0, 0);
}

// --- three.js actor ---------------------------------------------------------
const renderer = new THREE.WebGLRenderer({ canvas: glCanvas, antialias: true, alpha: true, preserveDrawingBuffer: true });
renderer.setSize(W, H, false);
renderer.setPixelRatio(1);
renderer.outputColorSpace = THREE.SRGBColorSpace;
renderer.toneMapping = THREE.ACESFilmicToneMapping;
renderer.toneMappingExposure = LOOK ? 1.08 : 1.24;
renderer.shadowMap.enabled = true;
renderer.shadowMap.type = THREE.PCFSoftShadowMap;
renderer.setClearColor(0x000000, 0);

const scene = new THREE.Scene();
const camera = new THREE.PerspectiveCamera(FOV, W / H, 0.1, 40);
camera.position.set(0, LOOK_CY, CAM_Z0);
camera.lookAt(0, LOOK_CY, 0);

// procedural night environment (moon glow + warm village glow) for PBR reflections
function makeLookEnv() {
  const envScene = new THREE.Scene();
  const envMat = new THREE.ShaderMaterial({
    side: THREE.BackSide, depthWrite: false,
    vertexShader: 'varying vec3 vP; void main(){ vP = position; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }',
    fragmentShader: `varying vec3 vP;
      void main(){
        vec3 d = normalize(vP);
        float h = clamp(d.y * 0.5 + 0.5, 0.0, 1.0);
        vec3 top = vec3(0.018, 0.032, 0.070);
        vec3 hor = vec3(0.110, 0.160, 0.260);
        vec3 bot = vec3(0.030, 0.028, 0.026);
        vec3 c = mix(bot, hor, smoothstep(0.0, 0.5, h));
        c = mix(c, top, smoothstep(0.5, 1.0, h));
        vec3 moonDir = normalize(vec3(-0.38, 0.55, -0.74));
        float m = max(dot(d, moonDir), 0.0);
        c += vec3(0.82, 0.90, 1.0) * pow(m, 28.0) * 3.4;
        c += vec3(0.30, 0.46, 0.78) * pow(m, 4.0) * 0.40;
        vec3 warmDir = normalize(vec3(0.62, -0.12, 0.78));
        float w = max(dot(d, warmDir), 0.0);
        c += vec3(1.0, 0.55, 0.24) * pow(w, 5.0) * 0.50;
        gl_FragColor = vec4(c, 1.0);
      }`,
  });
  envScene.add(new THREE.Mesh(new THREE.SphereGeometry(20, 48, 24), envMat));
  const pmrem = new THREE.PMREMGenerator(renderer);
  const rt = pmrem.fromScene(envScene, 0.02);
  pmrem.dispose();
  envMat.dispose();
  return rt.texture;
}

if (LOOK) {
  scene.environment = makeLookEnv();
  scene.environmentIntensity = 0.8;
  scene.add(new THREE.HemisphereLight(0x50648c, 0x06080d, 0.30));

  // cold moon back-rim (behind-left, high) — carves the hood / shoulders / blade out of the fog
  const moonRim = new THREE.DirectionalLight(0xa4c6ff, 7.5);
  moonRim.position.set(-3.6, 4.6, -4.8); moonRim.target.position.set(ACTOR_X, 1.25, 0);
  moonRim.castShadow = true;
  moonRim.shadow.mapSize.set(1024, 1024);
  moonRim.shadow.camera.left = -2.8; moonRim.shadow.camera.right = 2.8;
  moonRim.shadow.camera.top = 3.0; moonRim.shadow.camera.bottom = -1.0;
  moonRim.shadow.camera.near = 0.5; moonRim.shadow.camera.far = 16;
  moonRim.shadow.bias = -0.0015; moonRim.shadow.radius = 5.0;
  scene.add(moonRim); scene.add(moonRim.target);

  // secondary cool rim from behind-right
  const rim2 = new THREE.DirectionalLight(0x5d86cc, 3.4);
  rim2.position.set(4.0, 2.6, -3.6); rim2.target.position.set(ACTOR_X, 1.2, 0);
  scene.add(rim2); scene.add(rim2.target);

  // warm practical (village lanterns) from front-right, low
  const warmFill = new THREE.DirectionalLight(0xff9648, 0.92);
  warmFill.position.set(3.0, 0.25, 2.2); warmFill.target.position.set(ACTOR_X, 1.0, 0);
  scene.add(warmFill); scene.add(warmFill.target);

  // faint cool front key so the face reads but stays dim
  const key = new THREE.DirectionalLight(0x8fa8cf, 0.42);
  key.position.set(-2.2, 2.4, 3.8); key.target.position.set(ACTOR_X, 1.1, 0);
  scene.add(key); scene.add(key.target);
} else {
  scene.add(new THREE.HemisphereLight(0x93a6c8, 0x0a0c12, 0.46));

  const key = new THREE.DirectionalLight(0xd6def0, 3.0);
  key.position.set(-3.2, 4.6, 3.4); key.castShadow = true;
  key.shadow.mapSize.set(1024, 1024);
  key.shadow.camera.left = -2.4; key.shadow.camera.right = 2.4;
  key.shadow.camera.top = 2.6; key.shadow.camera.bottom = -0.5;
  key.shadow.camera.near = 0.5; key.shadow.camera.far = 14;
  key.shadow.bias = -0.0012; key.shadow.radius = 3.0;
  key.target.position.set(ACTOR_X, 1.0, 0);
  scene.add(key); scene.add(key.target);

  const rim = new THREE.DirectionalLight(0xa9c8ff, 3.2);
  rim.position.set(-4.5, 3.2, -4.0); rim.target.position.set(ACTOR_X, 1.2, 0);
  scene.add(rim); scene.add(rim.target);

  const warmFill = new THREE.DirectionalLight(0xffb27a, 1.05);
  warmFill.position.set(3.2, 1.1, 3.2); warmFill.target.position.set(ACTOR_X, 1.0, 0);
  scene.add(warmFill); scene.add(warmFill.target);

  const warmRim = new THREE.DirectionalLight(0xff9a52, 0.95);
  warmRim.position.set(3.6, 1.5, -2.6); warmRim.target.position.set(ACTOR_X, 1.1, 0);
  scene.add(warmRim); scene.add(warmRim.target);
}

const groundShadow = new THREE.Mesh(
  new THREE.PlaneGeometry(14, 8),
  new THREE.ShadowMaterial({ color: 0x03050a, opacity: LOOK ? 0.55 : 0.40 })
);
groundShadow.rotation.x = -Math.PI / 2;
groundShadow.position.set(ACTOR_X, 0.004, 0);
groundShadow.receiveShadow = true;
scene.add(groundShadow);

const actor = new ReadyActor({ animBase: `${ASSETS}/anim/`, readyBase: `${ASSETS}/ready/` });
await actor.load();
actor.group.position.set(ACTOR_X, 0, 0);
if (LOOK) actor.applyLookMaterials();
scene.add(actor.group);
actor.setupTimeline(SEGS);

// --- subtitles --------------------------------------------------------------
const sentences = buildSentences(words, DUR);
const subs = sentences.length ? new Subtitles(ctx, sentences, DUR) : null;

// --- look-test camera: one continuous slow push-in with a tiny handheld drift
function camState(t) {
  const k = lookZoom(t);
  const cx = LOOK_CX + 0.018 * Math.sin(t * 0.42 + 0.3);
  return { k, cx, z: CAM_Z0 / k };
}

// --- frame ------------------------------------------------------------------
function renderFrame(tRaw) {
  const t = Math.max(0.0, Math.min(DUR - 1e-4, +tRaw));
  // 3D actor
  const cam = LOOK ? camState(t) : null;
  if (LOOK) {
    camera.position.set(cam.cx, LOOK_CY, cam.z);
    camera.lookAt(cam.cx, LOOK_CY, 0);
    camera.updateMatrixWorld(true);
  }
  actor.group.rotation.y = yawFn(t);
  actor.applyTimeline(t);
  const wp = LOOK ? { local: Math.max(0, t - LOOK_WALK_SEGMENTS[0].t0), weight: lookWalkWeightAt(t) } : walkPhase(t);
  actor.applySecondary(t, wp.local, wp.weight);
  actor.group.updateMatrixWorld(true);
  renderer.render(scene, camera);

  // 1) background crop (pan left) — inside the 2D camera transform in look mode
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.globalAlpha = 1; ctx.globalCompositeOperation = 'source-over';
  ctx.imageSmoothingEnabled = true; ctx.imageSmoothingQuality = 'high';
  const pan = panFn(t);
  ctx.save();
  if (LOOK) {
    const tx = W / 2 - cam.k * F_PX * cam.cx / CAM_Z0;
    ctx.translate(tx, H / 2);
    ctx.scale(cam.k, cam.k);
    ctx.translate(-W / 2, -H / 2);
  }
  if (LOOK) {
    // draw the whole overscanned plate (left/right margins cover the camera drift + zoom)
    ctx.drawImage(bgCanvas, 0, bgOy, bgCanvas.width, H, -BG_MARGIN - pan, 0, bgCanvas.width, H);
  } else {
    const ox = Math.max(0, Math.min(bgCanvas.width - W, Math.round(pan)));
    ctx.drawImage(bgCanvas, ox, bgOy, W, H, 0, 0, W, H);
  }

  // 1b) moon halo (look mode)
  if (LOOK) {
    ctx.save();
    ctx.globalCompositeOperation = 'screen';
    const mg = ctx.createRadialGradient(1190, 150, 30, 1190, 150, 640);
    mg.addColorStop(0.0, 'rgba(170,200,245,0.30)');
    mg.addColorStop(0.35, 'rgba(120,160,220,0.14)');
    mg.addColorStop(1.0, 'rgba(90,130,200,0)');
    ctx.fillStyle = mg;
    ctx.fillRect(0, 0, W, H);
    ctx.restore();
  }

  // 2) swaying foreground branches (parallax pan + multiply)
  const sway = 1.1 * Math.sin(t * 0.45) + 0.5 * Math.sin(t * 1.3 + 1.0);
  ctx.save();
  ctx.globalCompositeOperation = 'multiply';
  ctx.translate(W / 2, 0);
  ctx.rotate(sway * Math.PI / 180);
  const bx = Math.max(0, Math.min(branchCanvas.width - (W + 2 * BR_PAD), Math.round(pan * BR_PARALLAX)));
  ctx.drawImage(branchCanvas, bx, 0, W + 2 * BR_PAD, BR_H, -(W / 2 + BR_PAD), 0, W + 2 * BR_PAD, BR_H);
  ctx.restore();

  // 3) ground fog drift (behind the actor)
  const fox = Math.round(96 + 96 * Math.sin(t * 0.05 + 1));
  if (fox >= 0 && fox <= fogCanvas.width - W) {
    ctx.drawImage(fogCanvas, fox, 0, W, FOG_H, 0, FOG_Y, W, FOG_H);
  }
  ctx.restore(); // camera transform off

  // 3b) soft contact shadow under the boots (grounds the actor on the snow)
  {
    const cx = LOOK ? W / 2 + cam.k * F_PX * (ACTOR_X - cam.cx) / CAM_Z0 : 725;
    const cy = LOOK ? H / 2 + cam.k * F_PX * LOOK_CY / CAM_Z0 : 887;
    const rr = LOOK ? 200 * cam.k : 200;
    const g = ctx.createRadialGradient(cx, cy, 2, cx, cy, rr);
    g.addColorStop(0.0, 'rgba(2,4,9,0.82)');
    g.addColorStop(0.40, 'rgba(2,4,9,0.58)');
    g.addColorStop(0.75, 'rgba(2,4,9,0.24)');
    g.addColorStop(1.0, 'rgba(2,4,9,0.0)');
    ctx.save();
    ctx.translate(cx, cy); ctx.scale(1, 0.15); ctx.translate(-cx, -cy);
    ctx.fillStyle = g;
    ctx.beginPath(); ctx.arc(cx, cy, rr, 0, Math.PI * 2); ctx.fill();
    ctx.restore();
  }

  // 4) actor layer (transparent WebGL canvas incl. ground shadow)
  ctx.drawImage(glCanvas, 0, 0);

  // 4b) bloom: soft glow around the moon-lit edges and the blade
  if (LOOK) {
    ctx.save();
    ctx.globalCompositeOperation = 'screen';
    ctx.globalAlpha = 0.36;
    ctx.filter = 'blur(16px) brightness(1.15)';
    ctx.drawImage(glCanvas, 0, 0);
    ctx.restore();

    // 4c) low front fog drifting across the boots (in camera space)
    ctx.save();
    const tx = W / 2 - cam.k * F_PX * cam.cx / CAM_Z0;
    ctx.translate(tx, H / 2);
    ctx.scale(cam.k, cam.k);
    ctx.translate(-W / 2, -H / 2);
    const fx2 = Math.round(260 + 180 * Math.sin(t * 0.08 + 2.2));
    if (fx2 >= 0 && fx2 <= fogCanvas.width - W) {
      ctx.globalAlpha = 0.62;
      ctx.drawImage(fogCanvas, fx2, 0, W, FOG_H, 0, 870, W, FOG_H);
    }
    ctx.restore();
  }

  // 5) falling snow
  for (const [x0, y0, vy, vx, r, a, ph] of snow) {
    const yy = ((y0 + vy * t) % (H + 20) + (H + 20)) % (H + 20) - 10;
    const xx = ((x0 + vx * t + 12 * Math.sin(t * 0.7 + ph)) % (W + 20) + (W + 20)) % (W + 20) - 10;
    ctx.fillStyle = `rgba(232,238,248,${a / 255})`;
    ctx.beginPath(); ctx.ellipse(xx, yy, r, r, 0, 0, Math.PI * 2); ctx.fill();
  }

  // 5b) out-of-focus foreground flakes (look mode depth)
  if (LOOK) {
    for (let i = 0; i < 9; i++) {
      const h1 = hash01(i * 7.3 + 2), h2 = hash01(i * 3.1 + 5), h3 = hash01(i * 11.7 + 1);
      const r = 9 + 17 * h3;
      const yy = ((h1 * (H + 140) + (32 + 48 * h2) * t) % (H + 140) + (H + 140)) % (H + 140) - 70;
      const xx = ((h2 * (W + 180) + (16 + 26 * h3) * t + 42 * Math.sin(t * 0.35 + i)) % (W + 180) + (W + 180)) % (W + 180) - 90;
      const g = ctx.createRadialGradient(xx, yy, 0, xx, yy, r);
      g.addColorStop(0, `rgba(228,238,252,${0.10 + 0.12 * h3})`);
      g.addColorStop(0.55, `rgba(210,225,245,${0.04 + 0.06 * h3})`);
      g.addColorStop(1, 'rgba(200,220,245,0)');
      ctx.fillStyle = g;
      ctx.beginPath(); ctx.arc(xx, yy, r, 0, Math.PI * 2); ctx.fill();
    }
  }

  // 5c) dark-cinematic grade: cool shadows / amber highlights, vignette, grain, letterbox
  if (LOOK) {
    ctx.save();
    ctx.globalCompositeOperation = 'soft-light';
    const g = ctx.createLinearGradient(0, 0, 0, H);
    g.addColorStop(0.0, 'rgba(72,112,190,0.55)');
    g.addColorStop(0.45, 'rgba(110,135,175,0.18)');
    g.addColorStop(0.70, 'rgba(170,140,110,0.12)');
    g.addColorStop(1.0, 'rgba(255,150,66,0.42)');
    ctx.fillStyle = g; ctx.fillRect(0, 0, W, H);
    ctx.restore();

    // lift the blacks toward deep teal-blue
    ctx.save();
    ctx.globalCompositeOperation = 'screen';
    ctx.fillStyle = 'rgba(14,26,48,0.34)';
    ctx.fillRect(0, 0, W, H);
    ctx.restore();

    // vignette
    const vg = ctx.createRadialGradient(W / 2, 500, 300, W / 2, 540, 1180);
    vg.addColorStop(0.0, 'rgba(2,4,9,0)');
    vg.addColorStop(0.55, 'rgba(2,4,9,0.12)');
    vg.addColorStop(0.82, 'rgba(2,4,9,0.44)');
    vg.addColorStop(1.0, 'rgba(1,2,6,0.74)');
    ctx.fillStyle = vg; ctx.fillRect(0, 0, W, H);

    // film grain (deterministic per frame)
    ctx.save();
    ctx.globalCompositeOperation = 'overlay';
    ctx.globalAlpha = 0.085;
    const fi = Math.round(t * FPS);
    const gx = Math.floor(hash01(fi * 1.37) * 256), gy = Math.floor(hash01(fi * 2.11 + 5) * 256);
    ctx.translate(-gx, -gy);
    ctx.fillStyle = ctx.createPattern(grainCanvas, 'repeat');
    ctx.fillRect(gx, gy, W, H);
    ctx.restore();

    // 2.0:1 letterbox bars
    ctx.fillStyle = '#000';
    ctx.fillRect(0, 0, W, LOOK_BARS);
    ctx.fillRect(0, H - LOOK_BARS, W, LOOK_BARS);
  }

  // 6) optional overlays: title card / logo box + karaoke subtitles
  if (!CLEAN) {
    drawBranding(ctx, t);
    if (subs) subs.draw(t);
  }

  // 7) fade in and fade out
  let fade = 1.0;
  if (LOOK) {
    const fin = 1.0, fout = 1.4;
    if (t < fin) fade = Math.min(fade, Math.pow(Math.min(1, t / fin), 2.0));
    if (t > DUR - fout) fade = Math.min(fade, Math.max(0.0, (DUR - t) / fout));
  } else {
    if (t < 0.45) fade = Math.min(fade, 1 - Math.pow(1 - t / 0.45, 2));
    if (t > DUR - 1.0) fade = Math.min(fade, Math.max(0.0, (DUR - t) / 1.0));
  }
  if (fade < 0.999) { ctx.fillStyle = `rgba(0,0,0,${1 - Math.max(0, fade)})`; ctx.fillRect(0, 0, W, H); }
  return true;
}

window.renderFrame = renderFrame;
window.meta = { duration: DUR, fps: FPS, frames: totalFrames, maxPan, titleEnd: TITLE_END, look: LOOK };
window.sceneReady = true;
