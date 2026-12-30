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

function panFor(t, windows, speed) {
  let px = 0;
  for (const [a, b] of windows) {
    px += speed * (panRamp(Math.max(0, t - a)) - panRamp(Math.max(0, t - b)));
  }
  return px;
}

export function walkPanPx(t) {
  return panFor(t, [[1.0, 4.0], [12.0, 15.0]], WALK_SPEED_PX);
}

// --- 10 s dark-cinematic LOOK TEST timeline (?look=1) -----------------------
// One continuous slow push-in on a medium shot; idle -> walk profile -> idle ->
// slow-motion sword beat -> idle. Pure function of t, deterministic.
export const LOOK_DURATION = 10.0;
export const LOOK_WALK_SPEED_PX = 325.0; // Walk_Loop stride at the z=0 plane (px/s at zoom 1)
export const LOOK_SEGMENTS = [
  { clip: 'Idle_Loop', t0: 0.0, t1: 2.6, offset: 0.25, fadeIn: 0 },
  { clip: 'Walk_Loop', t0: 2.6, t1: 5.0, offset: 0.0, fadeIn: 0.34 },
  { clip: 'Idle_Loop', t0: 5.0, t1: 6.45, offset: 0.55, fadeIn: 0.34 },
  { clip: 'Sword_Attack', t0: 6.45, t1: 8.37, offset: 0.0, fadeIn: 0.28, once: true, speed: 0.80 },
  { clip: 'Idle_Loop', t0: 8.37, t1: 10.6, offset: 0.95, fadeIn: 0.38 },
];
export const LOOK_WALK_SEGMENTS = [
  { t0: 2.6, t1: 5.0, clip: 'Walk_Loop', offset: 0.0, fadeIn: 0.30 },
];

export function lookPanPx(t) {
  return panFor(t, [[2.6, 5.0]], LOOK_WALK_SPEED_PX);
}

export function lookWalkWeightAt(t) {
  let w = 0;
  for (const s of LOOK_WALK_SEGMENTS) {
    if (t >= s.t0 && t <= s.t1 + 0.3) {
      const fin = Math.min(1, (t - s.t0) / 0.2);
      const fout = t > s.t1 ? Math.max(0, 1 - (t - s.t1) / 0.3) : 1;
      w = Math.max(w, Math.min(fin, fout));
    }
  }
  return w;
}

// slow push-in zoom factor k (camera z = CAM_Z0 / k), monotonic with a soft start/end
export function lookZoom(t) {
  const x = Math.max(0, Math.min(1, t / LOOK_DURATION));
  const s = x * x * (3 - 2 * x);
  return 1.0 + 0.26 * (0.45 * x + 0.55 * s);
}

const smooth2 = (x) => { x = Math.max(0, Math.min(1, x)); return x * x * (3 - 2 * x); };

// actor body yaw (radians) for the look test: profile walk, slight square-up for the sword beat
export function lookYaw(t) {
  const sw = (a, b) => smooth2((t - a) / (b - a));
  const walk = (Math.PI / 2) * (sw(2.30, 2.72) - sw(4.86, 5.28));
  const sword = 0.42 * (sw(5.95, 6.45) - sw(8.25, 8.80));
  return walk + sword;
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
