// 2D overlays + karaoke subtitles, ported 1:1 from render/free-server/berufe_lang.py
// and henker3d_scene.py (title card 0..5.2 s, logo box after, amber karaoke).
import { W, H, TITLE_END } from './timeline.js';

export const PAL = {
  amber: [245, 165, 36],
  amberHi: [255, 178, 78],
  ice: [125, 211, 252],
  paper: [240, 233, 216],
};
const BOLD_FAMILY = '"DejaVuSansBold"';
const REG_FAMILY = '"DejaVuSansReg"';

export function fontSpec(kind, size) {
  return kind === 'bold' ? `700 ${size}px ${BOLD_FAMILY}` : `400 ${size}px ${REG_FAMILY}`;
}
export function ascentOf(size) { return Math.ceil(1901 * size / 2048); }
export function descentOf(size) { return Math.ceil(483 * size / 2048); }
const rgba = (c, a = 1) => `rgba(${c[0]},${c[1]},${c[2]},${a})`;

export function roundRect(ctx, x0, y0, x1, y1, r) {
  ctx.beginPath();
  ctx.roundRect(x0, y0, x1 - x0, y1 - y0, r);
}

// Pillow anchor 'la' / 'ma': y is the top of the ascender line, baseline = y + ascent.
export function drawTextTop(ctx, text, x, yTop, kind, size, fill, align = 'left') {
  ctx.font = fontSpec(kind, size);
  ctx.textAlign = align;
  ctx.textBaseline = 'alphabetic';
  ctx.fillStyle = fill;
  ctx.fillText(text, x, yTop + ascentOf(size));
}

// ---------------------------------------------------------------------------
// subtitle layout (port of berufe_lang.layout_subtitle)
// ---------------------------------------------------------------------------
const SUB_MAXW = 1620;
const SUB_TOLERANCE = 0.0;

export function layoutSubtitle(ctx, tokens) {
  const toks = tokens.map((t) => t.w);
  const spaceOf = (f) => { ctx.font = f; return ctx.measureText(' ').width + 2; };
  const lineW = (ws, f, space) => {
    ctx.font = f;
    let w = 0;
    for (const s of ws) w += ctx.measureText(s).width;
    return w + space * Math.max(0, ws.length - 1);
  };
  let chosen = null;
  for (const size of [54, 50, 46, 42, 38]) {
    const f = fontSpec('bold', size);
    const space = spaceOf(f);
    if (lineW(toks, f, space) <= SUB_MAXW) {
      chosen = [size, f, space, [toks.map((_, i) => i)]];
      break;
    }
    let best = null;
    for (let k = 1; k < toks.length; k++) {
      const w1 = lineW(toks.slice(0, k), f, space);
      const w2 = lineW(toks.slice(k), f, space);
      if (w1 <= SUB_MAXW && w2 <= SUB_MAXW) {
        const score = Math.abs(w1 - w2);
        if (best === null || score < best[0]) {
          best = [score, [
            Array.from({ length: k }, (_, i) => i),
            Array.from({ length: toks.length - k }, (_, i) => i + k),
          ]];
        }
      }
    }
    if (best) { chosen = [size, f, space, best[1]]; break; }
  }
  if (chosen === null) {
    const size = 36, f = fontSpec('bold', size), space = spaceOf(f);
    const lines = []; let cur = [], cw = 0;
    for (let i = 0; i < toks.length; i++) {
      const tw = ctx.measureText(toks[i]).width;
      if (cur.length && cw + space + tw > SUB_MAXW) { lines.push(cur); cur = [i]; cw = tw; }
      else { cw = cw + (cur.length ? space : 0) + tw; cur.push(i); }
    }
    if (cur.length) lines.push(cur);
    chosen = [size, f, space, lines];
  }
  const [size, f, space, lines] = chosen;
  const asc = ascentOf(size), desc = descentOf(size);
  const lineH = Math.floor((asc + desc) * 1.18);
  const padX = 34, padY = 20;
  const lineWidths = lines.map((ln) => lineW(ln.map((i) => toks[i]), f, space));
  const blockW = Math.floor(Math.max(...lineWidths)) + 2 * padX;
  const blockH = lineH * lines.length + 2 * padY;
  const x0 = Math.floor((W - blockW) / 2);
  const yBottom = H - 34;
  const y0 = yBottom - blockH;
  const panel = [x0, y0, x0 + blockW, yBottom];
  const layoutLines = lines.map((ln, li) => {
    let x = x0 + (blockW - lineWidths[li]) / 2;
    const y = y0 + padY + li * lineH;
    const items = ln.map((i) => {
      const tw = ctx.measureText(toks[i]).width;
      const it = [i, x, tw];
      x += tw + space;
      return it;
    });
    return [y, items];
  });
  return { size, font: f, lines: layoutLines, panel, ascent: asc };
}

export function buildSentences(words, dur) {
  let sents = [];
  for (const b of words.blocks) for (const s of b.sentences) if (s.t0 < dur) sents.push(s);
  if (sents.length) {
    const last = { ...sents[sents.length - 1] };
    if (last.t1 > dur) last.t1 = dur;
    sents[sents.length - 1] = last;
    const cut = [];
    for (let i = 0; i < sents.length; i++) {
      const s = sents[i];
      if (s.t0 >= dur) continue;
      if (i !== sents.length - 1) {
        const toks = s.tokens.filter((tk) => tk.t0 < dur);
        cut.push(toks.length !== s.tokens.length ? { ...s, tokens: toks } : s);
      } else cut.push(s);
    }
    sents = cut;
  }
  return sents;
}

export class Subtitles {
  constructor(ctx, sentences, duration) {
    this.ctx = ctx;
    this.duration = duration;
    this.items = [];
    const n = sentences.length;
    sentences.forEach((s, i) => {
      const tokens = s.tokens;
      if (!tokens.length) return;
      const nxt = i + 1 < n ? sentences[i + 1].t0 : duration;
      let v0 = Math.max(0.0, s.t0 - 0.04);
      let v1 = Math.min(s.t1 + 0.14, nxt - 0.04);
      if (i > 0) {
        const pq1 = this.items[this.items.length - 1].v1;
        if (v0 < pq1 + 0.02) v0 = pq1 + 0.02;
      }
      if (v1 <= v0) v1 = v0 + 0.01;
      const lay = layoutSubtitle(ctx, tokens);
      const frags = [];
      for (const [y, items] of lay.lines) for (const [ti, x, tw] of items) frags.push([ti, x, y, tw]);
      this.items.push({ v0, v1, tokens, lay, frags, t0: s.t0 });
    });
    for (let i = 0; i + 1 < this.items.length; i++) {
      const a = this.items[i], b = this.items[i + 1];
      if (a.v1 > b.v0 + 1e-9) throw new Error(`subtitle overlap window ${a.v1} > ${b.v0}`);
    }
  }

  active(t) {
    let lo = 0, hi = this.items.length - 1, ans = -1;
    while (lo <= hi) {
      const mid = (lo + hi) >> 1;
      if (this.items[mid].v0 <= t) { ans = mid; lo = mid + 1; } else hi = mid - 1;
    }
    if (ans < 0) return null;
    const it = this.items[ans];
    return t <= it.v1 ? it : null;
  }

  draw(t) {
    const it = this.active(t);
    if (!it) return;
    const kIn = t - it.v0 < 0.07 ? Math.min(1, (t - it.v0) / 0.07) : 1;
    const kOut = it.v1 - t < 0.09 ? Math.min(1, (it.v1 - t) / 0.09) : 1;
    const alpha = Math.max(0, Math.min(kIn, kOut));
    if (alpha <= 0.01) return;
    const ctx = this.ctx;
    const tokens = it.tokens;
    let cur = -1;
    for (let i = 0; i < tokens.length; i++) {
      if (tokens[i].t0 <= t + 1e-4) cur = i; else break;
    }
    const [x0, y0, x1, y1] = it.lay.panel;
    ctx.save();
    ctx.fillStyle = `rgba(7,9,15,${160 * alpha})`;
    roundRect(ctx, x0, y0, x1, y1, 16);
    ctx.fill();
    const size = it.lay.size;
    const stroke = Math.max(4, Math.round(size * 0.09));
    ctx.font = it.lay.font;
    ctx.textAlign = 'left';
    ctx.textBaseline = 'alphabetic';
    ctx.lineJoin = 'round';
    ctx.lineWidth = stroke * 2;
    ctx.strokeStyle = `rgba(5,7,11,${238 * alpha})`;
    const asc = it.lay.ascent;
    for (const [ti, x, y] of it.frags) {
      const col = ti < cur ? PAL.amber : (ti === cur ? PAL.amberHi : PAL.paper);
      const w = tokens[ti].w;
      ctx.strokeText(w, x, y + asc);
      ctx.fillStyle = rgba(col, alpha);
      ctx.fillText(w, x, y + asc);
    }
    ctx.restore();
  }
}

// ---------------------------------------------------------------------------
// title card (0 .. TITLE_END) + logo box after -> identical geometry to Python
// ---------------------------------------------------------------------------
export function drawBranding(ctx, t) {
  if (t < TITLE_END) {
    let k = 1.0;
    if (t < 0.45) k = t / 0.45;
    if (TITLE_END - t < 0.8) k = Math.min(k, (TITLE_END - t) / 0.8);
    if (k <= 0.01) return;
    ctx.save();
    ctx.globalAlpha = k;
    ctx.fillStyle = 'rgba(8,10,16,0.647)';
    roundRect(ctx, 410, 150, 1510, 470, 18);
    ctx.fill();
    drawTextTop(ctx, 'V E R L O R E N E   B E R U F E', 960, 205, 'bold', 34, rgba(PAL.amber), 'center');
    drawTextTop(ctx, 'HENKER / SCHARFRICHTER', 960, 258, 'bold', 74, rgba(PAL.paper), 'center');
    ctx.fillStyle = rgba(PAL.amber);
    ctx.fillRect(760, 352, 400, 5);
    drawTextTop(ctx, 'Du hättest im Mittelalter kein Henker sein wollen', 960, 372, 'reg', 34, rgba(PAL.paper, 235 / 255), 'center');
    drawTextTop(ctx, 'Episodenfilm · 1. Folge', 960, 420, 'reg', 28, rgba(PAL.ice, 235 / 255), 'center');
    ctx.restore();
  } else {
    ctx.save();
    ctx.fillStyle = 'rgba(6,8,13,0.588)';
    roundRect(ctx, 56, 36, 560, 108, 10);
    ctx.fill();
    drawTextTop(ctx, 'VERLORENE BERUFE', 80, 50, 'bold', 26, rgba(PAL.amber));
    drawTextTop(ctx, '00 · KALTSTART (Hook)', 80, 80, 'reg', 24, rgba(PAL.paper, 235 / 255));
    ctx.restore();
  }
}
