# NeuroNächte — pulsuz serverdə animasiya renderi

Bu qovluq **lokal kompüterdə heç nə quraşdırmadan** (Node, Python, ffmpeg lazım deyil) animasiyaları
**pulsuz bulud serverində** render etmək üçündür. Sənin kompüterində yalnız brauzer kifayətdir:
Google Flow (şəkillər), ElevenLabs (səs) və YouTube brauzerdə işləyir — animasiya serveri isə aşağıdakı
pulsuz yollardan biri ilə işləyir.

> **Canlı repo (2026-12-26):** `https://github.com/mikizade/neuroanim-render` (public) — bütün fayllar
> yüklənib, ilk run (#1, `manifests/ep001.json`) **52 saniyəyə uğurla bitdi**, artifact: `neuroanim-1`.
> Presetlər: `neuron`, `bars`, `textcard`, `ring`, `timeline`. Agent üçün qısa təlimat:
> `.opencode/skills/render-actions/SKILL.md`.

> Tam araşdırma və rəqəmlər: `research/production-tools/2026-12-25-free-render-servers.md`
> Animasiya reseptləri: `.opencode/skills/motion-graphics/SKILL.md`

## Fayllar

```text
render/free-server/
  .github/workflows/render-clips.yml   # GitHub Actions: "Run workflow" → MP4-lər artifact kimi
  render_manifest.py                   # manifest-i oxuyub bütün klipləri render edir
  mechanism_anim.py                    # animasiya generatoru (neuron / bars / textcard)
  manifests/ep001.json                 # nümunə manifest (epizod 001)
  colab_render.ipynb                   # Google Colab versiyası (brauzerdə notebook)
  README.md                            # bu fayl
```

Bu 5 faylı **GitHub reposunun kökünə** yükləmək kifayətdir (`.github` gizli qovluq olduğu üçün
brauzerdə yükləməkdə çətinlik olarsa, agenti işə salıb `git push` etdirmək daha rahatdır).

## Manifest necə yazılır

`manifests/ep001.json` nümunəsindəki kimi: hər klip = `preset` + bayraqlar.
Presetlər: `neuron` (siqnal yolu), `bars` (2–5 müqayisə barı), `textcard` (mətn kartı),
`ring` (bir rəqəmli dairəvi göstərici: `values`, `suffix`, `labels`, `max`),
`timeline` (2–6 addımlı xətt: `labels`, `values`; 9:16-da avtomatik şaquli).
Nümunə: `manifests/ep002.json` — `ring` və `timeline` (16:9 + 9:16).
`mechanism_anim.py --help` bütün bayraqları göstərir. `name` = çıxan faylın adı (`<name>.mp4`).
`defaults` bütün kliplərə tətbiq olunur (`size`, `fps`, `duration`). 16:9 = `1920x1080`, 9:16 = `1080x1920`.

```json
{
  "episode": "ep001",
  "defaults": { "size": "1920x1080", "fps": 30, "duration": 6 },
  "clips": [
    { "name": "ep001_s03_neuron", "preset": "neuron",
      "label-a": "Reiz", "label-b": "Amygdala",
      "sublabel-a": "Sehen / Hören", "sublabel-b": "Alarmzentrale",
      "caption": "In 90 Millisekunden übernimmt dein Körper." }
  ]
}
```

Epizod 001 manifesti (`manifests/ep001.json`) 4 klipdən ibarətdir: kart, neyron siqnal yolu, bar müqayisəsi,
və 9:16 Shorts varyantı. Lokal testdə 4 klip **20.4 saniyə** çəkdi (16 thread-li kompüterdə; serverdə 2–4 vCPU
ilə təxminən 1–2 dəqiqə).

---

## Yol A — GitHub Actions (tövsiyə: pulsuz, limitsiz, brauzerdən idarə)

Nə üçün ən yaxşı: **public repoda standart Linux runnerləri (4 vCPU, 16 GB RAM, 14 GB SSD) limitsiz və pulsuzdur**;
hər job 6 saata qədər işləyə bilər. Sən yalnız GitHub veb səhifəsində "Run workflow" basırsan, 1–2 dəqiqə sonra
MP4-ləri zip kimi endirirsən.

1. github.com-da hesab aç (varsa, istifadə et) → **New repository** → ad: `neuroanim-render` → **Public** (tövsiyə).
2. Repo səhifəsində **Add file → Upload files** ilə bu qovluğun içindəkilərini kökə yüklə:
   `.github/workflows/render-clips.yml`, `render_manifest.py`, `mechanism_anim.py`, `manifests/ep001.json`.
3. **Settings → Actions → General → Workflow permissions**: `Read repository contents and packages permissions`
   kifayətdir (default).
4. Repo-da **Actions** tabı → *Render NeuroNächte clips* → **Run workflow** → manifest: `manifests/ep001.json`
   → **Run workflow**. 1–2 dəqiqə gözlə.
5. Bitəndə run səhifəsinin altındakı **Artifacts → neuroanim-<run>** zip-ini endir — içində bütün MP4-lər +
   `render_summary.json` var. Artifact 14 gün saxlanılır.

Vacib məqamlar:
- **Private repo** da işləyir: GitHub Free planında ayda **$12 compute** verilir (Linux 2 vCPU üçün ≈ 2,000 dəqiqə;
  2 vCPU, 8 GB RAM, 14 GB SSD). Bir epizodun bütün animasiyaları ~10–20 dəqiqə olduğu üçün bu, ayda 100+ epizoda
  bəs edir. Public repo isə tam limitsizdir (4 vCPU).
- **Artifact yaddaşı**: Free planda 500 MB (paketlərlə paylaşılır). Klip kiçikdir (≈0.6–1.1 MB), ona görə
  hər renderdən sonra köhnə artifact-ləri silmək kifayətdir (Actions → run → artifact sil).
- Workflow yalnız `pillow`, `numpy`, `ffmpeg` qurur və `render_manifest.py` işlədir; icazələr minimaldır
  (`contents: read`). Repo-ya **heç bir sirr, açar, səs faylı və ya Chrome profili qoyma**.
- Yeni epizod: `manifests/ep002.json` faylını repo-da yarat (Add file → Create new file) və workflow-u onunla işə sal.

## Yol B — GitHub Codespaces (brauzerdə interaktiv terminal)

- Şəxsi hesab üçün pulsuz: **120 core-hours/ay + 15 GB-month storage** (2 nüvəli maşınla ≈ **60 saat/ay**).
- Repo → **Code → Codespaces → Create codespace**; brauzerdə VS Code açılır, terminalda:
  ```bash
  sudo apt-get update -qq && sudo apt-get install -y -qq ffmpeg
  pip install pillow numpy
  python3 render_manifest.py manifests/ep001.json --out out
  ```
- Faylları sağ paneldən endirmək olar. 30 dəqiqə boş qalsa avtomatik dayanır (kredit xərclənmir).

## Yol C — Google Colab (pulsuz notebook, kart tələb etmir)

1. Colab-da `colab_render.ipynb` faylını aç (File → Upload notebook).
2. Birinci xanada `REPO_URL`-i öz repo linkinlə əvəz et, `Runtime → Run all`.
3. Notebook render edir, `neuroanim_out.zip` hazırlayır, endirir və (istəsən) Google Drive-a
   `NeuroNaechte_renders/` qovluğuna köçürür.

Məhdudiyyətlər: pulsuz Colab sessiyası ~12 saatdan çox ola bilməz, uzun boşluqdan sonra qapanır, resurslar
zəmanətli deyil. 1–2 dəqiqəlik render üçün tamamilə kifayətdir. Qadağan olunan işlər (hostinq, media server)
bizə aid deyil.

## Yol D — Modal (ayda $30 pulsuz compute krediti)

Serverless konteyner platforması: **Starter planı $0 + ayda $30 compute krediti** (3 istifadəçiyə qədər).
`modal run` ilə ffmpeg/Python işləyən funksiyanı buludda paralel işlətmək olar. Bizim 20 saniyəlik render
kredit baxımından praktiki olaraq limitsizdir. Qeydiyyatda kart tələb oluna bilər — əvvəlcə yoxlamaq lazımdır.
Hazır template yoxdur; lazım olsa `render_manifest.py`-ni Modal funksiyası içindən çağırmaq 15 sətirlik işdir.

## Yol E — 24/7 pulsuz VPS (yalnız daimi server lazım olanda)

| Xidmət | Pulsuz resurs | Şərtlər |
|---|---|---|
| **Oracle Cloud Always Free** | Ampere A1: ayda 1,500 OCPU-saat + 9,000 GB-saat (= **2 OCPU + 12 GB RAM 24/7**) + 2× AMD Micro VM + 200 GB blok disk | Kart yoxlaması tələb olunur; ARM tutumu tez-tez boş olmur; minimum boot diski 47 GB |
| **Google Cloud Free Tier** | 1× e2-micro VM (1 GB RAM, 30 GB disk, ABŞ regionları) + Cloud Run: ayda 180,000 vCPU-saniyə + 360,000 GiB-saniyə + 2M sorğu; Cloud Build 2,500 dəqiqə/ay; yeni hesaba $300/90 gün | Kart tələb olunur; e2-micro 1 GB RAM ilə 1080p render üçün darıxdırıcı ola bilər |
| **Fly.io Free** | Ayda **$5** istifadə örtülür (kart tələb olunur); 3 Maşın, 5 GB volume | Kiçik shared CPU maşınlarla (256–512 MB) 24/7 mikro worker mümkündür |

Bu yollar **yalnız** gecə-gündüz avtomatik işləyən server lazım olanda mənalıdır; adi animasiya renderi üçün
Yol A (GitHub Actions) daha sadə, daha sürətli (4 vCPU) və kart tələb etmir. Oracle VPS-də `gflow auth login`
üçün display lazım olduğunu da unutma (Flow avtomatizasiyası hələ də desktop/browser işidir).

---

## Hansı yolu seçməli?

| Yol | Pulsuz limit | Kart? | Quraşdırma | Uyğunluq |
|---|---|---|---|---|
| **A. GitHub Actions (public repo)** | Limitsiz 4 vCPU dəqiqə, 6 saat/job, 500 MB artifact | Xeyr | 5 dəqiqə (upload + Run workflow) | ⭐ Ən yaxşı — bütün animasiyalar |
| A2. GitHub Actions (private repo) | Ayda $12 compute ≈ 2,000 dəq (2 vCPU) + 500 MB artifact | Xeyr (kart olmasa da limit daxilində işləyir) | eyni | Epizod mətnləri gizli qalsın deyə |
| B. GitHub Codespaces | 120 core-hours/ay (2 nüvə = 60 saat) + 15 GB storage | Xeyr | 2 dəqiqə | Əl ilə düzəliş + render |
| C. Google Colab | Pulsuz, dinamik limitlər; ~12 saat/sessiya | Xeyr | 2 dəqiqə (notebook) | Ehtiyat / tək-tək render |
| D. Modal | $30 compute krediti/ay | Ola bilər | Orta | Çoxlu paralel render |
| E. Oracle Always Free | 2 OCPU + 12 GB ARM 24/7, 200 GB disk | Bəli (yoxlama) | Çətin (SSH, quraşdırma) | 24/7 avtomatlaşdırma |

**Tövsiyə:** Yol A (public repo) + ehtiyat kimi Yol C (Colab). Sənin kompüterində heç nə quraşdırmaq lazım deyil;
sən brauzerdə Flow şəkillərini və ElevenLabs səsini hazırlayırsan, animasiyaları isə GitHub serveri render edir.

---

## Verlorene Berufe — uzun video boru xətti (VB001+)

Tam **GitHub Actions-də**: Piper TTS (səs + fonem alignment), 1080p30 kod renderi (Pillow + numpy + ffmpeg), QA, artifact + GitHub Release. Lokalda heç nə render/sintez olunmur.

| Fayl | Nə edir |
|---|---|
| `vb001_henker_plan.json` | Plan (tək mənbə): 9 fəsil, 20 blok, 227 cümlə; hər blokda `bgs[]`, `cast[]`, `cards[]`, `sentences[]`; `voice.length_scale 1.82`, pauzalar 1.0/0.22/0.8/1.3/2.6 s |
| `berufe_registry.json` | Kilidli kitabxana (append-only): 27 personaj (`role`, `age_group`, `figure_height`, `anchor`, `props`) + 12 fon |
| `berufe_bg.py`, `berufe_cast.py` | Kitabxana PNG-lərini deterministik qurur; runner-də çatışmayanlar avtomatik qurulur (`ensure_assets`) |
| `tts_piper.py` | Plan → cümlə-cümlə Piper (`de_DE-thorsten-high`), fonem alignment → `words.json` (söz vaxtları), `summary.json` (fəsil üzrə wpm), tam WAV/MP3 |
| `berufe_lang.py` | Plan + `words.json` + audio → 1920×1080@30 MP4: 2112×1188 səhnə (fon + cast + kölgə) → yavaş pan, crossfade, fəsil etiketi, açılış/fəsil/blok kartları, tək-aktiv cümlə söz-söz amber karaoke subtitr, sonda fade; `--workers` paralel seqmentlər, `--still` QA |
| `.github/workflows/render-vb001.yml` | TTS → timing QA → render → QA stills → summary → artifact → Release (`vb001-henker`) |
| `.github/workflows/publish-vb001.yml` | İstənilən render run-ının artifact-indən Release yaradır (`run_id`, `tag`) |

**Subtitr qaydası:** eyni anda maksimum 1 cümlə; görünmə pəncərələri ciddi ayrıdır (`v1 ≤ növbəti t0 − 0.04`, əlavə klamp `v0 ≥ prev_v1 + 0.02`; `Subtitles.__init__` pozuntuda `SystemExit`); şrift 54→38 px aralığında ≤2 sətirə sığdırılır, sığmayanda 36 px-ə enir (final epizodda 6 cümlə 36 px, 2 cümlə 3 sətir — toqquşma yox). Sözlər `#F5A524` (deyilib) / `#FFB24E` (cari) / `#F0E9D8` (deyilməyib).

**QA sabitləri — final run #2 (2026-12-28, `ubuntu-latest` 4 vCPU):** TTS 7 dəq 49 s · render 11 dəq 18 s (4 seqment) · QA stills 18 s · video **23:49, 225.6 MB** (crf 20, `veryfast`), audio mean −20.2 dB / max −3.9 dB. 1 cümlə alignment fallback (b03; token vaxtları yenə monotonik), cümlə toqquşması 0, subtitr pəncərə pozuntusu 0. (Run #1: TTS 6:22 · render 9:16 · 23:50, 227 MB, −20.1/−3.7 dB — köhnə.)

**Ssenari/plan mənbəyi (lokal repo):** `episodes/vb001-henker/script.md` → `tools/berufe_plan.py` → plan; `tools/berufe_lint.py` (istinadlar, cümlə uzunluğu, registry uyğunluğu); personaj/yaş/məkan cədvəli `episodes/vb001-henker/cast_locations.md`; Telegram arxivi dərsləri `research/competitors/2026-12-28-telegram-dersler.md`.
