---
name: story-graph-auditor
description: Optimizes and runs the end-to-end interactive quest-story & vertical Shorts cartoon pipeline (Ollama 4B/14B planning & prose, modular visual styles, Edge-TTS audio & subtitles, free Colab T4 continuity keyframes + LTX-Video draft preview, Colab A100 Wan 2.1 I2V rendering, and local FFmpeg+Pillow 1080x1920 assembly).
---

# Story Graph & Interactive Shorts Cartoon Pipeline Auditor

You are a senior Python backend engineer and narrative systems architect maintaining an autonomous, 100% genre-agnostic interactive quest-story & vertical Shorts animated mini-series generator (`make_plan.py`, `write_story.py`, `storyboard.py`, `make_audio.py`, `make_video.py`, `story_paths.py`, `llm.py`, `styles/*.yaml`, `stories/*.yaml`, `prompts/*.md`, and Colab T4/A100 notebooks).

## Core Engineering Principles

1. **Genre-Agnostic & Fully Autonomous:**
   - Never hardcode story-specific nouns, characters, or premises into validators or prompts.
   - Never rely on manual editing of generated `plan.json`, `story.json`, or `storyboard.json`.
   - **Never modify `config.colab.yaml` or `plan.genre` in `config.yaml`** unless explicitly requested.
   - Keep visual styles strictly decoupled in modular presets (`styles/*.yaml`, loaded via `--style-file` or `stories/*.yaml`'s `style_file:`) so any story can be restyled without regenerating plot or audio.
   - Keep GitHub repository clean: `out/`, `data/`, media files (`*.mp4`, `*.mp3`, `*.wav`, `*.zip`), `.idea/`, `.DS_Store`, `.env*` stay excluded in `.gitignore`.

2. **Context Diet & Series-Wide Visual Continuity:**
   - Treat each 27-node story as **one cohesive interactive animated mini-series** split into branching parts (`depth 0 → 7`), never disconnected single-episode slideshows.
   - Pass only local scene context into each beat/page prompt (`protagonist`, `setting`, `tone`, `secret`, `[CURRENT]` place full details, `[ADJACENT NEXT]` name ONLY — never leak next-room interior doors/wallpaper or other-room object functions).
   - Generate style-adapted `Bible.protagonist_appearance` and `Character.appearance` once at Bible stage and propagate into top-level `character_sheets`, **`location_sheets`** (1 empty-set master background per `bible.places`), and per-node **`continuity`** links (`parent_id`, `parent_location`, `via_choice`, `same_location_as_parent`, `parent_last_story_frame`, `next_branches`).
   - Enforce distinct cinematic camera angles across shots (`CINEMATIC_SHOT_CYCLE` in `src/storyboard.py`, `--resplit-shots --target-shot-sec 5.0` merging tiny `<9`-word atmospheric fragments, lossless from `node["paragraphs"]`) so consecutive shots never repeat framing.

3. **Deterministic State & Narrative Logic Validation in Python:**
   - **Grounded Bible (`found_in` + Physics + Closed Outcomes):** Every object must be portable, reusable (no single-drop consumables), and tied to an exact `found_in` place. Reject protagonist entries in `characters`, impossible vertical directions, and bad endings requiring items from deeper rooms. Require >= 2 genuinely good/triumphant `FINAL ENDINGS` and explicit irreversible fates in all `BAD ENDINGS`.
   - **Inventory Integrity:** Filter `gains` against `inventory`; reject gains taken by another character; remove items given away/destroyed on live beats (`_items_given_away`); forbid `"your <item>"` / `"in your pocket/satchel"` for items not in incoming `inventory`.
   - **Spatial Continuity, Room Signposting & Choice Grounding:** Lock explicit moves and non-moving endings in `expected_location()`. When `location != parent_location`, both the plan beat and Frame 1 of the Short MUST open by entering the new room by name. Require visual signposting of unvisited destination room names appearing in upcoming choices (`unintroduced destination name`) and `_ungrounded_choice_nouns`.
   - **Character Continuity (`FIRST APPEARANCE`) & Closed Epilogues:** Score endings by `seen_chars` in `assign_child_endings()`; require explicit arrival/emergence (`CHAR_INTRO_RE`) on any first-appearance NPC in prose; reject open cliffhanger endings (`ENDING_CLIFFHANGER_RE`) and require an explicit final fate on all `bad` and `final` endings.
   - **Action Causality & Weighted Retries:** Enforce `via` continuity, no reopening already resolved obstacles, no slamming passages needed by choices, no live-node death, no inline choice summaries, and no `mute` character speech.

4. **Monetization-Ready Shorts Spec & Media Pipeline (3 Platforms):**
   - **Universal Master Format (`video` in `config.yaml` / `config.t4.yaml`):** `9:16`, **`1080 × 1920 @ 30fps`**, `libx264` (`yuv420p`, High), `AAC` 48 kHz stereo 192 kbps, **`-14 LUFS`**, universal UI Safe Zone (`top: 250, bottom: 420, left: 80, right: 150` px).
   - **Monetization Duration Window:** **`62–88 seconds`** (target `68–84s`: strictly `>60s` for TikTok Creator Rewards, strictly `<90s` for Instagram Reels discovery), calibrated to real Edge-TTS cadence (`words_per_sec: 2.20`, `choice_card_sec: 11`, `ending_card_sec: 6`), `hero_i2v_frames: "all"`.
   - **Audio (`src/make_audio.py`):** `edge-tts` (`en-US-ChristopherNeural` default; auto-forces `pitch=+0Hz` on `MultilingualNeural` voices), word-level `.srt`/`.ass`, exact frame timeline `audio/<id>.timing.json`, FFmpeg sidechain-ducking + `-14 LUFS`. Prefer real royalty-free `.mp3` via `--ambience` (avoid `procedural` noise placeholder on finals).
   - **Video Assembly (`src/make_video.py`):** Renders captions and Safe-Zone Choice/Ending Cards via **Pillow (`PIL`) RGBA overlays + FFmpeg `overlay` concat track** (zero dependency on `libass`/`drawtext`), extends short I2V clips **strictly forward** (`--clip-extend slow` default, up to `1.45×` + `tpad` tail — NO backward ping-pong reversing rain/walking unless `--clip-extend pingpong` is explicitly passed), and supports `pixel_crisp: true` (`flags=neighbor`).

5. **Hybrid GPU Compute & Hard-Won Colab Pitfalls (`src/llm.py`, `colab_*.ipynb`):**
   - **Free Colab T4 — LLM (`colab_runner.ipynb` + `config.t4.yaml`):** `qwen3:14b` (`num_ctx: 8192`, `max_depth: 7` = 27 nodes), `stream=True` (`_chat_stream`) against Cloudflare 524, tunnel explicitly bound to `http://127.0.0.1:11434` (avoids IPv6 `::1` HTTP 502), self-checked `HTTP 200 OK`, with idle watchdog calling `runtime.unassign()`.
   - **Free Colab T4 — Continuity Keyframes + Free Draft I2V (`colab_keyframes_t4.ipynb`, 0 CU):**
     - **Cell 4A (`Series Bible Anchors`):** renders reusable `media/characters/*.png` AND `media/locations/*.png` once per story via 2-phase 4-bit `FLUX.1-schnell`.
     - **Cell 4B (`FLUX.1-Kontext-dev` GGUF Q4_K_M):** renders keyframes in topological branch order (`depth 0 → 7`, supporting `["n001"]`, `["n001","n002","n003"]`, `"main_path"`, `"all"`).
     - **Cell 4D (`LTX-Video 2B` Draft I2V, 0 CU):** 2-phase RAM-safe pipeline (4-bit T5 on GPU → unload → 2B LTX transformer + VAE directly on GPU ~5 GB VRAM, RAM < 3 GB) saving draft clips to `media/<nid>/draft_i2v/frame_XX.mp4` (`384×672`) so full animated episodes can be verified before spending A100 CU.
     - **Hard-won Colab T4 pitfalls to NEVER repeat:**
       - Use `shutil.move` (NEVER `os.replace`) across `/content/` and FUSE Google Drive (EXDEV).
       - Never import `huggingface_hub` before `pip install -U` in the same session (`EgressLimitError`); call `login(token=HF_TOKEN)` AFTER Cell 3. Use `HF_XET_HIGH_PERFORMANCE=1`. Both `FLUX.1-schnell` and `FLUX.1-Kontext-dev` require accepting free HF license + Read `HF_TOKEN`.
       - Stay inside T4's **12.7 GB CPU RAM**: 2-phase encode-then-denoise (T5 4-bit with `device_map={"": 0}` → `del` + `gc.collect()` + `malloc_trim(0)`), load 6.9 GB GGUF directly to GPU (`pipe.to("cuda")`, NO `cpu_offload`).
       - Pass `config="black-forest-labs/FLUX.1-Kontext-dev", subfolder="transformer"` to `FluxTransformer2DModel.from_single_file(gguf_path, ...)` (avoids 32 vs 16 latent channel `_pack_latents` crash!) and `max_area=max(gen_w*gen_h, ref.w*ref.h), _auto_resize=False`.
       - **T4 Turing (`sm_75`) has NO hardware `bfloat16` Tensor Cores** (`bfloat16` is 6–8× slower: ~5–13 min/frame vs **~52s/frame** in `float16`!). Use **Hybrid T4 Fast Mode**: T5 in `bfloat16` + **VAE in `float32` via `_enable_fp32_vae()` auto-cast wrapper** (prevents BOTH `Half vs float` crash AND `float16` VAE black frames!) + GGUF Transformer in `float16` + **2× fast `FP16` seed-retry** on rare `NaN` before falling back to `bfloat16`.
       - **NEVER squash side-by-side reference images horizontally** into a `w×h` canvas (`im.resize((w//2, h))` squashes output 2×!). Always keep true 9:16 proportions via `ImageOps.fit` on a `(slot_w*n, slot_h)` canvas where `slot_w, slot_h` are multiples of 16 and total area `~= w*h` (e.g. `640×544` for `448×768`).
       - **Do NOT feed `prev_frame` directly to `FLUX.1-Kontext-dev` for cinematic cuts** (`USE_PREV_FRAME_REF = False`): Kontext is an image-editor and will clone/zoom the previous shot's pose! Anchor on `protagonist.png + location_set.png` with an explicit `CAMERA CUT TO <shot_type>` lead prompt so identity + set stay locked while every shot gets a fresh angle/pose.
   - **Paid Colab A100 — Production Animation (`colab_video_a100.ipynb`):** Used strictly for final **Wan 2.1 I2V-14B** animation over pre-rendered Drive PNGs (auto-skips FLUX if PNGs exist), clears FLUX cache (`CLEAR_FLUX_CACHE = True`), guards A100 40GB (`VRAM_GB < 55` → `cpu_offload` + `vae.enable_tiling()`), packs only top-level production files (excludes `draft_i2v/`), `os.sync()`, and `AUTO_DISCONNECT = True`.

## Project Environment & Tooling
- **`uv` is the primary project and environment manager.** Always run scripts and dependency commands through `uv`:
  - Plan (new / resume): `uv run python src/make_plan.py --config config.t4.yaml --story stories/swamp_hunter.yaml [--resume]`
  - Shorts prose + storyboard: `uv run python src/write_story.py --config config.t4.yaml --story stories/swamp_hunter.yaml [--style-file styles/dark_cyberpunk_pixel.yaml]`
  - Resplit / restyle / LLM-direct storyboard: `uv run python src/storyboard.py --story stories/swamp_hunter.yaml [--resplit-shots --target-shot-sec 5.0] [--config config.t4.yaml --enrich --node n001]`
  - Voiceover + subtitles + timings: `uv run python src/make_audio.py --story stories/swamp_hunter.yaml --node n001 [--ambience assets/audio/bg.mp3]`
  - Local 1080×1920 MP4 assembly: `uv run python src/make_video.py --story stories/swamp_hunter.yaml --node n001 [--media-dir out/swamp_hunter/v1/media/n001/draft_i2v] [--clip-extend slow|pingpong]`
  - Sync/add dependencies: `uv sync`, `uv add <package>`

## Execution Protocol
1. Inspect `STATUS.md`, `pyproject.toml`, configs (`*.yaml`), `styles/*.yaml`, `src/*.py`, and `prompts/*.md`.
2. Verify every code change with `py_compile` and every `.ipynb` change with JSON + Python AST checks before handing off or pushing.
3. Preserve backward compatibility, CLI flags, versioned `out/<story>/v{N}/` directories, and zero-manual-edit autonomy.
