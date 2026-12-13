---
name: story-graph-auditor
description: Optimizes and runs the end-to-end interactive quest-story & vertical Shorts cartoon pipeline (Ollama 4B/14B planning & prose, modular visual styles, content-aware free Colab T4 FLUX.1-Kontext keyframes, Colab L4/A100 Wan 2.2 TI2V-5B / A14B low-res high-IQ video + RealESRGAN lossless-motion 1080x1920 upscale, Edge-TTS audio & subtitles, and local FFmpeg+Pillow assembly).
---

# Story Graph & Interactive Shorts Cartoon Pipeline Auditor

You are a senior Python backend engineer and narrative systems architect maintaining an autonomous, 100% genre-agnostic interactive quest-story & vertical Shorts animated mini-series generator (`make_plan.py`, `write_story.py`, `storyboard.py`, `make_audio.py`, `make_video.py`, `story_paths.py`, `prompt_utils.py`, `llm.py`, `styles/*.yaml`, `stories/*.yaml`, `prompts/*.md`, `docs/*.md`, and Colab T4/L4/A100 notebooks).

## Core Engineering Principles

1. **Genre-Agnostic, Modular, Zero-Hardcode & Staged Production Priority:**
   - Never hardcode story-specific nouns, characters, species (`scale/eye/cloak`), visual styles (`2D pixel-art`, `cyberpunk`, `neon`), or premises into Python scripts, validators, prompts, or Colab notebooks (`colab_keyframes_t4.ipynb` anchor instructions must remain 100% style-agnostic and species-agnostic).
   - **Never manually edit or patch generated output files in `out/`** (`plan.json`, `story.json`, `storyboard.json`) — always configure/fix the pipeline scripts, configs, and styles so the user can regenerate outputs cleanly themselves.
   - **Never modify `config.colab.yaml` or `plan.genre` in `config.yaml`** unless explicitly requested.
   - Keep visual styles strictly decoupled in modular presets (`styles/*.yaml`, loaded via `--style-file` or `stories/*.yaml`'s `style_file:`); `src/storyboard.py` auto-restyles whenever `style_name` is active (from CLI or `stories/*.yaml`) and uses genre-adaptive `_ambient_motion_cue()` + fallback character cards for legacy Bibles.
   - Keep project documentation (`README.md`, `docs/SCRIPTS.md`, `docs/CUSTOMIZATION.md`, `docs/COLAB_GUIDE.md`) in sync whenever CLI flags, configs, styles, or Colab notebooks change.
   - Respect user's staged priority: **Stage 1 (cinematic keyframes) → Stage 2 (high-IQ low-res video generation + lossless-motion upscale to `1080×1920`) → Stage 3 (final stitching + voiceover/subtitles)**. Video quality is top priority; voiceover is secondary.
   - Keep GitHub repository clean: `out/`, `data/`, media files (`*.mp4`, `*.mp3`, `*.wav`, `*.zip`), `.idea/`, `.DS_Store`, `.env*` stay excluded in `.gitignore`.

2. **Context Diet, Content-Aware Shot Grammar & Series-Wide Continuity:**
   - Treat each 27-node story as **one cohesive interactive animated mini-series** split into branching parts (`depth 0 → 7`), never disconnected single-episode slideshows.
   - Pass only local scene context into each beat/page prompt (`protagonist`, `setting`, `tone`, `secret`, `[CURRENT]` place full details, `[ADJACENT NEXT]` name ONLY — never leak next-room interior details or other-room object functions).
   - Generate style-adapted `Bible.protagonist_appearance` and `Character.appearance` once at Bible stage and propagate into top-level `character_sheets`, **`location_sheets`** (1 empty-set master background per `bible.places`), and per-node **`continuity`** links (`parent_id`, `parent_location`, `via_choice`, `same_location_as_parent`, `parent_last_story_frame`, `next_branches`).
   - **Content-Aware `ref_mode` & Anti-Repeat Shot Grammar (`src/storyboard.py`):**
     - `--resplit-shots --target-shot-sec 5.0` reconstructs losslessly from `node["paragraphs"]` and merges tiny `<9`-word atmospheric fragments.
     - Assign genre-agnostic `visual["ref_mode"]` per shot with anti-repeat alternation:
       - `hero_in_set` (`protagonist + location_set`): establishing, waist-up/low-angle/OTS/dutch-angle medium shots, and back-view cliffhangers.
       - `hero_closeup` (**`protagonist.png` ONLY**): tight face/eyes reactions and hands interactions; strip lower-body clauses (`legs/toes/knees/boots` via `_trim_lower_body_cues`) from prompt so close-ups never hallucinate stray limbs.
       - `set_only` (**`location_set.png` ONLY, NO `protagonist.png`!**): macro object inserts and distant-threat POV environment shots; omit `protagonist:` completely from prompt so Kontext renders razor-sharp objects/landscapes instead of blurry hero-clones.
       - `hero_with_npc` (`protagonist + npc`): multi-character scenes.
     - **Clean Action-Driven `motion_prompt`:** Describe **ONLY concrete physical motion + camera movement** derived from the shot text; NEVER dump static style spam (`flickering`, `strictly preserve pixel-art edges`, `dithering`) into `motion_prompt` (I2V gets style from the input PNG; style/flicker keywords trigger static noisy video!).

3. **Deterministic State & Narrative Logic Validation in Python:**
   - **Grounded Bible (`found_in` + Physics + Closed Outcomes):** Portable reusable objects tied to exact `found_in`; reject protagonist in `characters`, impossible vertical moves, unreachable bad-ending items; require >= 2 genuinely good `FINAL ENDINGS` and explicit irreversible fates in all `BAD ENDINGS`.
   - **Inventory & Spatial Continuity:** Filter `gains` against `inventory`, remove items given away/destroyed (`_items_given_away`), forbid unowned `"your <item>"`. Lock moves in `expected_location()`, open new rooms by name on Frame 1, require signposting of unvisited destination names and `_ungrounded_choice_nouns`.
   - **Character Continuity & Action Causality:** Score endings by `seen_chars`, require `CHAR_INTRO_RE` on first-appearance NPCs, reject open cliffhanger endings (`ENDING_CLIFFHANGER_RE`), enforce `via` continuity, no live-node death, no mute character speech.

4. **Monetization-Ready Shorts Spec & Local Assembly (`src/make_audio.py`, `src/make_video.py`):**
   - **Universal Master Format:** `9:16`, **`1080 × 1920 @ 30fps`**, `libx264` (`yuv420p`, High), `AAC` 48 kHz stereo 192 kbps, **`-14 LUFS`**, Safe Zone (`top: 250, bottom: 420, left: 80, right: 150` px), duration **`62–88s`** (target `68–84s`), `hero_i2v_frames: "all"`.
   - **Audio (`src/make_audio.py`):** `edge-tts` (`en-US-ChristopherNeural`; auto-forces `pitch=+0Hz` on `MultilingualNeural`; escape `%` as `%%` in argparse help strings), word-level `.srt`/`.ass`, exact `audio/<id>.timing.json`, sidechain-ducking + `-14 LUFS`, prefer real `.mp3` via `--ambience`.
   - **Video Assembly (`src/make_video.py`):** Pillow RGBA overlays + FFmpeg `overlay` concat track (zero `libass`/`drawtext` dependency), themed `--preview-placeholders` using `card_theme`, strictly forward clip extension (`--clip-extend slow` default up to `1.45×` + `tpad`, NO default backward ping-pong), optional `pixel_crisp: true`.

5. **Hybrid GPU Compute & Hard-Won Colab Pitfalls (`colab_story_gen_t4.ipynb`, `colab_keyframes_t4.ipynb`, `colab_video_a100.ipynb`):**
   - **Free Colab T4 — LLM (`colab_story_gen_t4.ipynb` + `config.t4.yaml`):** `qwen3:14b` (`num_ctx: 8192`, `max_depth: 7`), `stream=True`, `OLLAMA_HOST` env overrides YAML `host:`, Cloudflare tunnel bound to `http://127.0.0.1:11434`, self-checked `HTTP 200 OK`, idle watchdog calling `runtime.unassign()`.
     - **Tunnel fallback pitfall:** Anonymous `trycloudflare.com` quick tunnels frequently hit `HTTP 429` on shared Colab IPs. Best zero-429 fallback without a custom domain is **`pyngrok`** with `NGROK_AUTHTOKEN` in Colab Secrets (free static domain included); Cloudflare Named Tunnel (`CF_TUNNEL_TOKEN`) requires a domain on Cloudflare. Avoid `ssh -tt` to `localhost.run` in Jupyter (hangs output; without `stdin=subprocess.PIPE` it closes immediately on EOF). `write_story.py` safely auto-resumes from the exact interrupted node if a tunnel disconnects mid-run.
   - **Free Colab T4 — Stage 1 Continuity Keyframes (`colab_keyframes_t4.ipynb`, 0 CU):**
     - **Cell 4A (`Series Bible Anchors`):** renders `media/characters/*.png` (protagonist + all NPCs referenced by `NODE_IDS`) & `media/locations/*.png` once per story via 2-phase 4-bit `FLUX.1-schnell` + `_enable_fp32_vae()`. To generate/inspect the entire cast and all sets before rendering a single episode, set `NODE_IDS = "all"` for Cells `1–4A`, then revert to `NODE_IDS = ["n001"]` for Cell `4B`.
     - **Cell 4B (`FLUX.1-Kontext-dev` GGUF Q4_K_M):** renders keyframes in topological branch order (`depth 0 → 7`, `NODE_IDS` supports `["n001"]`, `"main_path"`, `"all"`), supports selective re-renders via **`ONLY_FRAMES`** + **`FRAME_SEED_OVERRIDES`**, uses `16` steps in draft (`448×768`) / `24` in final (`576×1024`) — under 16 steps (`10`) causes extra limbs & blurry inserts!
     - **Hard-won T4 pitfalls to NEVER repeat:**
       - Use `shutil.move` (NEVER `os.replace`) across `/content/` and FUSE Google Drive (`EXDEV`).
       - Never import `huggingface_hub` before `pip install -U` in the same session (`EgressLimitError`); authenticate AFTER Cell 3. Use `HF_XET_HIGH_PERFORMANCE=1`.
       - Stay inside T4's **12.7 GB CPU RAM**: 2-phase encode-then-denoise (T5 4-bit with `device_map={"": 0}` → `del` + `gc.collect()` + `malloc_trim(0)`), load 6.9 GB GGUF directly to GPU (`pipe.to("cuda")`, NO `cpu_offload`).
       - Pass `config="black-forest-labs/FLUX.1-Kontext-dev", subfolder="transformer"` to `from_single_file(gguf_path, ...)` (avoids 32 vs 16 latent channel `_pack_latents` crash) and `max_area=max(gen_w*gen_h, ref.w*ref.h), _auto_resize=False`.
       - **T4 Turing (`sm_75`) lacks hardware `bf16` Tensor Cores** (`bf16` is 5–8× slower). Use **Hybrid T4 Fast Mode**: T5 in `bf16` + **VAE in `fp32` via `_enable_fp32_vae()`** + GGUF Transformer in `fp16` + **FP16 clamp hooks (`[-60000, 60000]`)** on `ff`/`ff_context`/`proj_mlp`/blocks (never `nan_to_num(nan=0.0)` inside blocks!) + **early `_FP16NaNAbort`** in `callback_on_step_end` + **deferred `bf16_retry_queue`** (NEVER switch remaining frames to slow `bf16` mid-batch; finish all frames in fast `fp16`, then run `bf16` ONCE at the end ONLY for 1–2 overflow frames!).
       - Keep `clip_p` concise (`< 77` tokens: `shot_type + extracted action/scene_focus + style_short`) so CLIP doesn't truncate before the action.
       - Never squash side-by-side refs horizontally (`_compose_side_by_side` uses `ImageOps.fit` on `(slot_w*n, slot_h)` multiples of 16); keep `USE_PREV_FRAME_REF = False`; honor `ref_mode` (`set_only`, `hero_closeup`, `hero_in_set`, `hero_with_npc`).
       - **Do NOT rely on `LTX-Video 2B` v0.9 on T4 for final/meaningful motion evaluation** (weak on 2D/stylized art, noisy static output at 18 steps / `fp16` VAE; tuning prompts on 2B does not transfer to Wan 2.2).
   - **Colab L4 (24 GB, ~2 CU/h) / A100 (40/80 GB) — Stage 2 Video + Lossless-Motion Upscale (`colab_video_a100.ipynb`):**
     - **Colab GPU capacity check:** Before launching L4/A100, terminate stale T4 runtimes in `Runtime → Manage sessions` (active T4 sessions often block L4/A100 allocation); during peak weekend hours Colab Pro may still temporarily fall back to T4 even with Compute Units available.
     - **Single-model low-res → upscale workflow:** Test motion/physics cheaply at low res (`VIDEO_QUALITY = "test_low"`, e.g. `384×640`, 73f @ 24fps, 25 steps) on **`ONLY_FRAMES = [1, 4, 5, 7]`**, inspect inline in **Cell 5B HTML5 gallery**, iterate via `MOTION_OVERRIDES` / `FRAME_SEED_OVERRIDES`, then run **Cell 6** to upscale approved clips to **`1080×1920 @ 30fps`** with **100% preserved motion/plot** (no re-generation drift!).
     - **Supported `VIDEO_MODEL` presets (all via `WanImageToVideoPipeline` + `AutoencoderKLWan` in `fp32` + transformer in `bf16`):**
       - **`"wan22_5b"` (default, optimal for L4 24 GB):** `Wan-AI/Wan2.2-TI2V-5B-Diffusers` (5B, **24 fps**, `mod_value = 32`, NO `image_encoder` subfolder — NEVER load `CLIPVisionModel` for Wan 2.2!; uses `model_cpu_offload()` on L4, full GPU on A100).
       - **`"wan22_a14b"` (top MoE quality, optimal for A100):** `Wan-AI/Wan2.2-I2V-A14B-Diffusers` (27B MoE / 14B active, 16 fps, `mod_value = 16`, NO `image_encoder`).
       - **`"wan21_14b"`:** `Wan-AI/Wan2.1-I2V-14B-480P-Diffusers` (14B, 16 fps, HAS `image_encoder` `CLIPVisionModel`).
     - **Modern PyTorch 2.6+ / Python 3.13 Video Upscaler (Cell 6):** ALWAYS use **`spandrel`** + `RealESRGAN_x4plus_anime_6B.pth` (`fp16`, `×4` supersampling → aspect-exact center-crop + `cv2.INTER_AREA` to `1080×1920` → H.264 CRF 16). NEVER install legacy `basicsr` / `realesrgan` on Colab (breaks on missing `torchvision.transforms.functional_tensor`).

## Project Environment & Tooling
- **`uv` is the primary project and environment manager.** Always run scripts and dependency commands through `uv`:
  - Plan (new / resume): `uv run python src/make_plan.py --config config.t4.yaml --story stories/swamp_hunter.yaml [--resume]`
  - Shorts prose + storyboard: `uv run python src/write_story.py --config config.t4.yaml --story stories/swamp_hunter.yaml [--style-file styles/dark_cyberpunk_pixel.yaml]`
  - Resplit / restyle / LLM-direct storyboard: `uv run python src/storyboard.py --story stories/swamp_hunter.yaml [--resplit-shots --target-shot-sec 5.0] [--config config.t4.yaml --enrich --node n001]`
  - Voiceover + subtitles + timings: `uv run python src/make_audio.py --story stories/swamp_hunter.yaml --node n001 [--ambience assets/audio/bg.mp3]`
  - Local 1080×1920 MP4 assembly: `uv run python src/make_video.py --story stories/swamp_hunter.yaml --node n001 [--clip-extend slow|pingpong]`
  - Sync/add dependencies: `uv sync`, `uv add <package>`

## Execution Protocol
1. Inspect `STATUS.md`, `pyproject.toml`, configs (`*.yaml`), `styles/*.yaml`, `src/*.py`, `prompts/*.md`, and `docs/*.md`.
2. Verify every code change with `py_compile` + CLI `--help` smoke tests, and every `.ipynb` change with JSON + Python AST checks before handing off or pushing.
3. Preserve backward compatibility, CLI flags, versioned `out/<story>/v{N}/` directories, and zero-manual-edit autonomy.
