# VB001 Henker — Node.js + ffmpeg test (ready-made Quaternius character)

An 18 s **clean animation** clip for Verlorene Berufe / VB001 (Henker & Scharfrichter), rendered on
GitHub Actions with **Node.js + three.js + headless Chromium (Puppeteer) + ffmpeg**.

No character is built from scratch anymore. The actor is assembled from ready-made CC0 packs by
Quaternius:

| Asset | Pack (CC0 1.0) | Use |
|---|---|---|
| `UAL1_Standard.glb` | Universal Animation Library | 43 mocap clips on the 65-joint UAL skeleton (`Idle_Loop`, `Walk_Loop`, `Sword_Attack`) |
| `Superhero_Male_FullBody.gltf` | Universal Base Characters | head / face / eyes (body triangles pruned to the `Head` + `neck_01` bones) |
| `Male_Ranger.gltf` + `T_Ranger_2_BaseColor` | Modular Character Outfits – Fantasy | dark hooded ranger outfit: hood, tunic, belts, pauldron, bracers, boots (tinted cold for the night scene) |

Both ready models are skinned to the identical UAL skeleton, so each one gets its own
`AnimationMixer` and the same clip drives both; a small steel sword prop is parented to the outfit's
`hand_r` bone. The 2D compositor (background pan, branches multiply + parallax, ground fog, contact
shadow, snow, fade in/out; **no title card, logo or subtitles on screen**) is unchanged.

## Run on GitHub Actions (everything runs on the server)

Workflow: `.github/workflows/render-node-test.yml` → *Run workflow* (defaults are fine).

1. **Prepare assets** — `tools/prepare_ready_assets.py` downloads the three Quaternius packs from
   itch.io (free, no login), extracts only the needed glTF files, downscales textures to 1024 px JPEG
   (the `ready/` set is ~4 MB), copies the 2D plates and DejaVu fonts. The downloaded zips are cached
   with `actions/cache`.
2. **Piper TTS** — `tts_piper.py --plan vb001_motion_test_plan.json --out out/vo` (CC0 `de_DE-thorsten-high`,
   `length_scale 1.82`), timing QA, fresh `words.json` + mp3 fed to the renderer.
3. **Render** — `node src/render.mjs --audio … --out out/vb001_henker_node_test.mp4 --workers 8 --crf 18 --drop-frames`:
   each frame is a pure function of `t` rendered in the browser compositor, saved as PNG, then encoded
   by ffmpeg to H.264 + AAC 48 kHz stereo; ffmpeg also writes the contact sheet and stills.
4. **Publish** — artifact `vb001-node-test-<run>` + GitHub Release tag `vb001-node-test`
   (`vb001_henker_node_test.mp4`, contact sheet, stills).

## Timeline (18.0 s, 540 frames @ 30 fps, 1920×1080)

| Time | Actor | Scene |
|---|---|---|
| 0.0–1.0 s | Idle → turns into profile (0.80–1.15) | 0.45 s fade-in, moon, village |
| 1.0–4.0 s | **`Walk_Loop` side-on profile**, facing screen-right | background pans left (355 px/s, stride-matched) |
| 4.0–7.1 s | Idle (turns back to camera 3.90–4.30), 6.65–7.15 slight 0.50 rad turn | gallows enters from the right |
| 7.1–8.64 s | **`Sword_Attack`** single strike | sword catches the light |
| 8.64–12.0 s | Idle | — |
| 12.0–15.0 s | **`Walk_Loop` profile**, facing screen-right | second pan, gallows grows |
| 14.85–15.30 s | turns back to camera | — |
| 15.0–18.0 s | Idle | last 1.0 s fade-out |

## Local run (optional)

Requires Node ≥ 22, `ffmpeg`, Chrome/Chromium (`CHROME_BIN` or Playwright/Puppeteer cache), Python 3
with Pillow for the asset step.

```bash
cd henker-node
python3 tools/prepare_ready_assets.py --out assets --repo .. --fonts assets/fonts   # fetch CC0 packs + textures
cp ../layered_bg.jpg ../layered_branches.jpg assets/ 2>/dev/null || true
npm ci
node src/render.mjs --out out/vb001_henker_node_test.mp4 --workers 8 --crf 18 --drop-frames \
  --sheet out/vb001_henker_node_test_contact.jpg --stills "1.0,4.6,7.4,8.3,13.6"
node src/preview.mjs "0.6,2.4,8.3,13.6" shots          # quick stills
```

## Source layout

| File | Role |
|---|---|
| `src/actor_ready.js` | ready-made character: loads UAL1 clips + base head + ranger outfit, prunes the base body to head/neck, applies tint, builds + attaches the sword, deterministic timeline blending (`setupTimeline` / `applyTimeline`) |
| `src/timeline.js` | FPS/W/H/DURATION, walk windows, `walkPanPx`, `SEGMENTS`, `actorYaw` (profile turn + sword yaw) |
| `src/compositor.js` | browser compositor: bg pan, branches multiply + parallax, fog, 2D contact shadow, WebGL actor layer, snow, fade in/out, optional overlays (`?clean=0`) |
| `src/overlays.js` | title card, logo, karaoke (only with `?clean=0`) |
| `src/scene.html` | compositor page |
| `src/render.mjs` | static server + Puppeteer workers → `frames/f_%05d.png` → ffmpeg encode + sheet + stills |
| `src/preview.mjs` | fast preview stills |
| `tools/prepare_ready_assets.py` | CI asset step: itch.io download → glTF extract → JPEG downscale → plates/fonts |

## Licences

- Quaternius packs: **CC0 1.0 Universal** (see `assets/anim/LICENSE-quaternius-cc0.txt`, `assets/ready/LICENSE-quaternius-cc0.txt`).
- `three@0.169.0`, `puppeteer-core@23.11.1` (npm); DejaVu fonts (free); Piper voice (CC0).
