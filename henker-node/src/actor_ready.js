// Ready-made Henker actor for the VB001 Node.js + ffmpeg test.
// Uses Quaternius CC0 assets instead of procedural garments:
//   - Universal Base Characters  : Superhero_Male_FullBody (head / face / eyes)
//   - Modular Character Outfits  : Male_Ranger, dark palette (hood, tunic, belts, bracers, boots)
//   - Universal Animation Library: UAL1_Standard.glb (mocap clips, same 65-joint skeleton)
// Both ready models are skinned to the identical UAL skeleton, so each one gets its own
// AnimationMixer and the same clip is driven on both; a simple sword prop is parented to
// the outfit's right hand.
import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';

const CLIP_FILE = 'UAL1_Standard.glb';
const PARTS = [
  { key: 'base', file: 'Superhero_Male_FullBody.gltf' },
  { key: 'outfit', file: 'Male_Ranger.gltf' },
];

// dark, cold "Henker" tint applied on top of the dark ranger texture (multiplies the albedo)
const TINT = {
  outfit: new THREE.Color(0x8f97ab),
  base: new THREE.Color(0xdfe4ee),
};

// keep only the face skin island of the base head: the base texture paints hair on the
// scalp and two hair shells sit around the face UV island, which pokes through the hood
// when the head tilts back (Sword_Attack). The ranger hood covers everything but the face.
const FACE_UV = { cu: 0.19, cv: 0.20, ru: 0.135, rv: 0.142, pow: 2.5 };
function pruneHeadToFace(mesh) {
  const g = mesh.geometry, pos = g.attributes.position, si = g.attributes.skinIndex, sw = g.attributes.skinWeight, uv = g.attributes.uv;
  const bones = mesh.skeleton.bones, keep = new Uint8Array(pos.count);
  for (let i = 0; i < pos.count; i++) {
    let bi = 0, bw = -1;
    for (let j = 0; j < 4; j++) {
      const w = sw.getComponent(i, j);
      if (w > bw) { bw = w; bi = si.getComponent(i, j); }
    }
    const bn = bones[bi] && bones[bi].name;
    if (bn !== 'Head' && bn !== 'neck_01') continue;
    const du = Math.abs((uv.getX(i) - FACE_UV.cu) / FACE_UV.ru);
    const dv = Math.abs((uv.getY(i) - FACE_UV.cv) / FACE_UV.rv);
    if (Math.pow(du, FACE_UV.pow) + Math.pow(dv, FACE_UV.pow) <= 1) keep[i] = 1;
  }
  const src = g.index ? g.index.array : null;
  const triCount = src ? src.length / 3 : pos.count / 3;
  const out = [];
  for (let t = 0; t < triCount; t++) {
    const a = src ? src[t * 3] : t * 3, b = src ? src[t * 3 + 1] : t * 3 + 1, c = src ? src[t * 3 + 2] : t * 3 + 2;
    if (keep[a] && keep[b] && keep[c]) out.push(a, b, c);
  }
  g.setIndex(out);
  g.clearGroups();
  mesh.material = mesh.material.clone();
}

function mat(color, rough = 0.85, metal = 0.0) {
  return new THREE.MeshStandardMaterial({ color, roughness: rough, metalness: metal });
}

export class ReadyActor {
  constructor(opts = {}) {
    this.animBase = opts.animBase || '/assets/anim/';
    this.readyBase = opts.readyBase || '/assets/ready/';
    this.group = new THREE.Group();
    this.clips = {};
    this.parts = [];
    this.handR = null;
    this.sword = null;
    this.ready = false;
  }

  async load() {
    const loader = new GLTFLoader();
    const ual = await loader.loadAsync(this.animBase + CLIP_FILE);
    for (const c of ual.animations) this.clips[c.name] = c;

    for (const { key, file } of PARTS) {
      const g = await loader.loadAsync(this.readyBase + file);
      const root = g.scene;
      const tint = TINT[key];
      root.traverse((o) => {
        if (o.isMesh || o.isSkinnedMesh) {
          o.frustumCulled = false;
          o.castShadow = true;
          o.receiveShadow = false;
          if (o.material && tint) {
            o.material.color.multiply(tint);
            o.material.needsUpdate = true;
          }
        }
        if (o.isBone && key === 'outfit' && o.name === 'hand_r') this.handR = o;
      });
      if (key === 'base') {
        // the base kit is a full body; the outfit covers everything but the face, so keep only
        // the face triangles of the base head (prevents skin/hair poking through hood or tunic)
        const drop = [];
        root.traverse((o) => {
          if (o.isSkinnedMesh && o.name === 'SuperHero_Male') pruneHeadToFace(o);
          // white hair-card eyebrows read as cartoonish and glow under the rim light
          if (o.name === 'Eyebrows' || (o.material && o.material.name === 'MI_Hair_1')) drop.push(o);
        });
        for (const o of drop) o.parent.remove(o);
      }
      const mixer = new THREE.AnimationMixer(root);
      this.group.add(root);
      this.parts.push({ key, root, mixer, actions: {}, current: null });
    }
    this._buildSword();
    this.ready = true;
    return this;
  }

  // sword prop (same proportions as before): grip at the palm, blade down/forward
  _buildSword() {
    const steel = mat(0x9fb0c8, 0.30, 0.55);
    steel.envMapIntensity = 1.15;
    const steelDk = mat(0x6f7c92, 0.36, 0.55);
    steelDk.envMapIntensity = 1.0;
    const leatherDk = mat(0x1b1410, 0.92, 0.0);
    const sword = new THREE.Group();

    // blade with a real pointed tip (extruded profile, beveled edges catch the rim light)
    const shape = new THREE.Shape();
    shape.moveTo(-0.027, 0.06);
    shape.lineTo(0.027, 0.06);
    shape.lineTo(0.027, 0.795);
    shape.lineTo(0.0, 0.925);
    shape.lineTo(-0.027, 0.795);
    shape.closePath();
    const bladeGeo = new THREE.ExtrudeGeometry(shape, {
      depth: 0.010, bevelEnabled: true, bevelThickness: 0.004, bevelSize: 0.0045, bevelSegments: 1, steps: 1,
    });
    bladeGeo.translate(0, 0, -0.005);
    const blade = new THREE.Mesh(bladeGeo, steel);
    const fuller = new THREE.Mesh(new THREE.BoxGeometry(0.011, 0.62, 0.018), steelDk);
    fuller.position.y = 0.40;
    const guard = new THREE.Mesh(new THREE.BoxGeometry(0.235, 0.030, 0.034), steelDk);
    guard.position.y = 0.062;
    const guardC = new THREE.Mesh(new THREE.SphereGeometry(0.026, 10, 8), steelDk);
    guardC.position.y = 0.062;
    const grip = new THREE.Mesh(new THREE.CylinderGeometry(0.021, 0.023, 0.15, 12), leatherDk);
    grip.position.y = -0.028;
    const pommel = new THREE.Mesh(new THREE.SphereGeometry(0.032, 12, 10), steelDk);
    pommel.position.y = -0.118;
    for (const m of [blade, fuller, guard, guardC, grip, pommel]) { m.castShadow = true; sword.add(m); }
    this.sword = sword;

    // anchor at the Idle_Loop t=0 pose so the grip sits in the palm
    this.play('Idle_Loop', 0);
    this.group.updateMatrixWorld(true);
    const hand = this.handR;
    const hp = new THREE.Vector3(); hand.getWorldPosition(hp);
    const bladeDir = new THREE.Vector3(0.10, -0.94, 0.30).normalize();
    const q = new THREE.Quaternion().setFromUnitVectors(new THREE.Vector3(0, 1, 0), bladeDir);
    const desired = new THREE.Matrix4().compose(hp.clone().addScaledVector(bladeDir, -0.075), q, new THREE.Vector3(1, 1, 1));
    const local = new THREE.Matrix4().copy(hand.matrixWorld).invert().multiply(desired);
    local.decompose(sword.position, sword.quaternion, sword.scale);
    hand.add(sword);
  }

  // dark-cinematic look pass: cooler / less saturated base, controlled env reflections
  applyLookMaterials() {
    this.group.traverse((o) => {
      if (!o.material) return;
      const m = o.material;
      if (m.name === 'MI_Superhero_Male') {
        m.color.set(0x747f93);          // cool, desaturated skin so the face sits in shadow
        m.roughness = 0.94;
        m.metalness = 0.0;
        m.envMapIntensity = 0.35;
        m.needsUpdate = true;
      } else if (m.name === 'MI_Eyes') {
        m.roughness = 0.35;
        m.envMapIntensity = 0.6;
        m.needsUpdate = true;
      } else if (m.name === 'MI_Ranger') {
        m.color.set(0x7d8598);
        m.roughness = Math.min(1.0, (m.roughness ?? 0.8) + 0.08);
        m.envMapIntensity = 0.55;
        m.needsUpdate = true;
      }
    });
  }

  play(name, t = 0) {
    const clip = this.clips[name];
    if (!clip) throw new Error('missing clip ' + name);
    for (const p of this.parts) {
      if (p.current) p.current.stop();
      const a = p.mixer.clipAction(clip);
      a.reset(); a.play();
      p.current = a;
      p.mixer.setTime(t);
    }
    return clip.duration;
  }

  // deterministic timeline blending (stateless; every frame is f(t))
  setupTimeline(segments) {
    this._segments = segments;
    for (const p of this.parts) {
      p.acts = {};
      for (const s of segments) {
        if (!p.acts[s.clip]) {
          const a = p.mixer.clipAction(this.clips[s.clip]);
          a.play(); a.enabled = false; a.setEffectiveWeight(0);
          p.acts[s.clip] = a;
        }
      }
    }
  }

  applyTimeline(t) {
    const segs = this._segments;
    const used = {};
    for (let i = 0; i < segs.length; i++) {
      const s = segs[i];
      const fin = s.fadeIn || 0;
      const fout = (segs[i + 1] && segs[i + 1].fadeIn) || 0;
      let w = 0;
      if (t >= s.t0) {
        w = fin > 0 ? Math.min(1, (t - s.t0) / fin) : 1;
        if (t > s.t1) w *= fout > 0 ? Math.max(0, 1 - (t - s.t1) / fout) : 0;
      }
      if (w <= 0.0005) continue;
      const dur = this.clips[s.clip].duration;
      let tw = s.offset + (t - s.t0) * (s.speed || 1);
      if (s.once) tw = Math.max(0, Math.min(dur - 0.0005, tw));
      else tw = ((tw % dur) + dur) % dur;
      const prev = used[s.clip];
      if (!prev || w > prev.w) used[s.clip] = { w, tw };
    }
    for (const p of this.parts) {
      for (const [name, a] of Object.entries(p.acts)) {
        if (used[name]) {
          a.enabled = true;
          a.setEffectiveWeight(used[name].w);
          a.time = used[name].tw;
        } else {
          a.enabled = false;
          a.setEffectiveWeight(0);
        }
      }
      p.mixer.update(0);
    }
    this.group.updateMatrixWorld(true);
    return used;
  }

  // ready-made outfit has no loose skirt/cape bones to drive; keep API compatibility
  applySecondary() {}
}
