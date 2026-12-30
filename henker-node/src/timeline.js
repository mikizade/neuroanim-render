export const FPS = 30;
export const W = 1920;
export const H = 1080;
export const DURATION = 18.0;
export const TITLE_END = 5.2;

// --- walk pan: background moves LEFT while the actor walks in place -------
export const WALK_RAMP = 0.28;
export const WALK_SPEED_PX = 355.0; // matches Walk_Loop stride: ~1.29 m per 1.333 s cycle at 366 px/m

// clip segments (must match SEGMENTS in src/timeline.js)
export const WALK_SEGMENTS = [
  { t0: 1.0, t1: 4.0, clip: 'Walk_Loop', offset: 0.0, fadeIn: 0.30 },
  { t0: 12.0, t1: 15.0, clip: 'Walk_Loop', offset: 0.35, fadeIn: 0.30 },
];

function panRamp(x) {
  if (x <= 0) return 0;
  if (x < WALK_RAMP) return 0.5 * x * (x / WALK_RAMP);
  return 0.5 * WALK_RAMP + (x - WALK_RAMP);
}

export function walkPanPx(t) {
  let px = 0;
  for (const [a, b] of [[1.0, 4.0], [12.0, 15.0]]) {
    px += WALK_SPEED_PX * (panRamp(Math.max(0, t - a)) - panRamp(Math.max(0, t - b)));
  }
  return px;
}

export function walkWeightAt(t) {
  let w = 0;
  for (const s of WALK_SEGMENTS) {
    if (t >= s.t0 && t <= s.t1 + 0.3) {
      const fin = Math.min(1, (t - s.t0) / 0.2);
      const fout = t > s.t1 ? Math.max(0, 1 - (t - s.t1) / 0.3) : 1;
      w = Math.max(w, Math.min(fin, fout));
    }
  }
  return w;
}

// clip segments: Idle -> Walk -> Idle -> Sword_Heavy_Combo -> Idle -> Walk -> Idle
// (fadeIn on a segment = crossfade duration; stateless, pure function of t)
export const SEGMENTS = [
  { clip: 'Idle_Loop', t0: 0.0, t1: 1.0, offset: 0.0, fadeIn: 0 },
  { clip: 'Walk_Loop', t0: 1.0, t1: 4.0, offset: 0.0, fadeIn: 0.30 },
  { clip: 'Idle_Loop', t0: 4.0, t1: 7.1, offset: 0.35, fadeIn: 0.30 },
  { clip: 'Sword_Attack', t0: 7.1, t1: 8.64, offset: 0.0, fadeIn: 0.26, once: true },
  { clip: 'Idle_Loop', t0: 8.64, t1: 12.0, offset: 0.90, fadeIn: 0.34 },
  { clip: 'Walk_Loop', t0: 12.0, t1: 15.0, offset: 0.35, fadeIn: 0.30 },
  { clip: 'Idle_Loop', t0: 15.0, t1: 18.6, offset: 0.60, fadeIn: 0.30 },
];

// deterministic matryoshka: which WALK segment are we inside (for stride phase)
export function walkPhase(t) {
  for (const s of WALK_SEGMENTS) {
    if (t >= s.t0 - 0.2 && t <= s.t1 + 0.3) {
      return { local: t - s.t0, weight: walkWeightAt(t) };
    }
  }
  return { local: 0, weight: 0 };
}

// actor body yaw (radians): square up to the camera for the sword beat
const smooth = (x) => { x = Math.max(0, Math.min(1, x)); return x * x * (3 - 2 * x); };
export function actorYaw(t) {
  const sw = (a, b) => smooth((t - a) / (b - a));
  // turn into a side-on walking profile (facing screen-right, the direction of travel)
  const walk = (Math.PI / 2) * (sw(0.80, 1.15) - sw(3.90, 4.30) + sw(11.72, 12.10) - sw(14.85, 15.30));
  // square up slightly for the sword beat
  const sword = 0.50 * (sw(6.65, 7.15) - sw(8.35, 9.00));
  return walk + sword;
}
