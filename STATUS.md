# Статус проекта `quest-story`

*Обновлено: 2026-12-04*

**Цель:** полностью автономная, 100% жанронезависимая генерация интерактивных квест-историй в формате **монетизируемых вертикальных Shorts-мультфильмов** (`1080×1920 @ 30fps`, единый мастер-файл под **YouTube Shorts, TikTok и Instagram Reels**, коридор **62–88 сек**) с озвучкой, субтитрами, сменными визуальными стилями (`styles/*.yaml`), единым дизайном персонажей (`protagonist.png` → `FLUX.1-Kontext-dev` GGUF на бесплатном T4), анимацией на Colab A100 (`Wan 2.1 I2V-14B` / `LTX-Video`, 100% анимированный мультик) и локальной сборкой финального `.mp4` на Mac через FFmpeg + Pillow. Менеджер проекта — `uv`.

---

## Что сделано и проверено

### 1. Универсальный мастер-формат под монетизацию и сменные стили (`config.yaml`, `config.t4.yaml`, `styles/`)
- Закреплён единый стандарт `video` под монетизацию всех 3 площадок одновременно:
  - **`9:16` (`1080 × 1920 @ 30fps`)**, `libx264` (`yuv420p`, High), `AAC` 48 kHz stereo 192 kbps, нормализация **`-14 LUFS`**.
  - **Окно монетизации: `62–88 сек`** (цель **`68–84 сек`** — строго **> 60 сек** для TikTok Creator Rewards и строго **< 90 сек** для охватов Instagram Reels), **8 кадров на ролик** (`7 сюжетных + 1 карточка выбора/финала`), **`hero_i2v_frames: "all"`**.
  - **Общая безопасная зона (`safe_zone_px`)**: `top: 250, bottom: 420, left: 80, right: 150`.
  - Калибровка темпа Edge-TTS (`en-US-ChristopherNeural`, `rate=-6%`): **`words_per_sec: 2.20`**, `choice_card_sec: 11`, `ending_card_sec: 6`.
- Модульная система сменных стилей (`--style-file` / `style_file:` через [src/story_paths.py](file:///Users/dimm/Workspace/project/quest-story/src/story_paths.py)), основной пресет: [styles/dark_cyberpunk_pixel.yaml](file:///Users/dimm/Workspace/project/quest-story/styles/dark_cyberpunk_pixel.yaml).

### 2. Планировщик v2.5, проза и 3 готовые 27-узловые истории
Все валидаторы 100% жанронезависимы (`PROTAGONIST`, стиль-адаптированная внешность `protagonist_appearance` / `Character.appearance`, `_ungrounded_choice_nouns`, визуальное обозначение новых комнат, `FIRST APPEARANCE`, закрытые эпилоги + победные финалы, глубина `max_depth: 7` = 27 узлов):

| История | Узлы | Хронометраж ср. (в 62–88с) | `character_sheets` | `--enrich` (LLM-режиссура) | Русский перевод |
|---|---|---|---|---|---|
| **`swamp_hunter/v1`** (**ПИЛОТ**, ящеролюд-ловец жаб) | 27 | `92.1с` (13/27) | **4/4** | **189/189 кадров (`0` ошибок!)** | [out/swamp_hunter/v1/story.ru.md](file:///Users/dimm/Workspace/project/quest-story/out/swamp_hunter/v1/story.ru.md) |
| **`three_oranges/v2`** (принц Торр, Дирелла, 3 апельсина) | 27 | `91.5с` (17/27) | **3/3** | baseline | [out/three_oranges/v2/story.ru.md](file:///Users/dimm/Workspace/project/quest-story/out/three_oranges/v2/story.ru.md) |
| **`akrum/v5`** (слабый варвар, Кувшин Жизни) | 27 | `95.1с` (10/27) | **4/4** | baseline | [out/akrum/v5/story.ru.md](file:///Users/dimm/Workspace/project/quest-story/out/akrum/v5/story.ru.md) |

*(Защищённые настройки `config.colab.yaml` и `plan.genre` в `config.yaml` не тронуты.)*

### 3. Полный `--enrich` пилота `swamp_hunter/v1` (2026-12-04)
- Доработаны [src/storyboard.py](file:///Users/dimm/Workspace/project/quest-story/src/storyboard.py) и [prompts/storyboard_page.md](file:///Users/dimm/Workspace/project/quest-story/prompts/storyboard_page.md):
  - Проброшен `motion_style` и правила консистентности стиля/персонажей; убран лишний повтор стилевого хвоста в ответе LLM (ускорение генерации), поднят `num_predict` до `2400`, добавлены 3× авторетраи и исправлен баг перезаписи `llm`-промптов при `--enrich --force`.
- Успешно прогнан полный `--enrich` всех **27 узлов (189 сюжетных кадров)** в [out/swamp_hunter/v1/storyboard.json](file:///Users/dimm/Workspace/project/quest-story/out/swamp_hunter/v1/storyboard.json): `189/189` `source: "llm"`, `189/189` `dark 2D cyberpunk pixel art` + `no text`, `189/189` `2D dark cyberpunk pixel-art animation` (`i2v`), `4/4` `character_sheets` (`protagonist`, `Veldrin`, `Korrak`, `Mira`).

### 4. Бесплатный T4-рендер консистентных ключевых кадров и боевой A100-ноутбук (2026-12-04)
- **[colab_keyframes_t4.ipynb](file:///Users/dimm/Workspace/project/quest-story/colab_keyframes_t4.ipynb) (NEW, бесплатный T4, 0 CU):**
  - Двухшаговый пайплайн консистентности героя: **ячейка 4A** рисует одиночный эталонный портрет в полный рост (`protagonist.png` через 4-bit `FLUX.1-schnell`) → **ячейка 4B** рендерит `frame_01..07.png` через **`FLUX.1-Kontext-dev` GGUF Q4_K_M** (`QuantStack/FLUX.1-Kontext-dev-GGUF`, ~6.9 ГБ вместо 24 ГБ), подавая `protagonist.png` как визуальный референс (при наличии NPC в сцене автоматически склеивает 2 портрета рядом).
  - Решены все реальные проблемы бесплатного Colab T4 (16 GB VRAM / 12.7 GB RAM / 112 GB disk):
    - `shutil.move` вместо `os.replace` при переносе с `/content/` на Google Drive;
    - `login()` перенесён после `pip install` (устранён конфликт `EgressLimitError`);
    - T5 кодируется с `device_map={"": 0}` и освобождается через `malloc_trim(0)`, а GGUF Kontext (6.9 ГБ) грузится целиком в GPU (`pipe.to("cuda")`, без `cpu_offload` → RAM < 4 ГБ);
    - Явный `config=KONTEXT_MODEL, subfolder="transformer"` в `from_single_file` (устранён баг 32 vs 16 латентных каналов) + `max_area=gen_w * gen_h, _auto_resize=False` (`576×1024`);
    - **`COMPUTE_DTYPE = "bfloat16"`** по умолчанию + авто-остановка при чёрном кадре (устранён overflow `float16` → `NaN` → чёрные кадры в T5 / `FLUX.1-Kontext-dev`).
  - **Уже лежит на Google Drive:** `MyDrive/quest-story/swamp_hunter/storyboard.json` и эталонный портрет `MyDrive/quest-story/swamp_hunter/media/characters/protagonist.png`! (Остановились перед финальным прогоном `4B` в `bfloat16` из-за исчерпания дневного лимита Colab T4.)
- **[colab_video_a100.ipynb](file:///Users/dimm/Workspace/project/quest-story/colab_video_a100.ipynb) (A100, обновлён):**
  - Папка по имени истории (`MyDrive/quest-story/<STORY_NAME>/`), список `NODE_IDS`, двойной CLIP+T5 промптинг (`_flux_prompts`), контакт-лист `4b`, авто-пропуск скачивания FLUX если все `frame_XX.png` уже лежат на Google Drive (сделаны на бесплатном T4!), очистка кэша FLUX (`CLEAR_FLUX_CACHE = True`) перед скачиванием Wan 2.1, защита от OOM на A100 40GB (`VRAM_GB < 55` → `cpu_offload` + `vae.enable_tiling()`), `HF_XET_HIGH_PERFORMANCE=1`, атомарная запись + `os.sync()` + `AUTO_DISCONNECT = True`.

### 5. Локальные озвучка и сборщик видео (готовы и проверены ранее)
- [src/make_audio.py](file:///Users/dimm/Workspace/project/quest-story/src/make_audio.py) — `edge-tts`, `.srt`/`.ass`, `timing.json`, микс `-14 LUFS` (подкладывать чистую `.mp3`-подложку вместо `procedural`-шума).
- [src/make_video.py](file:///Users/dimm/Workspace/project/quest-story/src/make_video.py) — FFmpeg + Pillow `1080×1920 @ 30fps`, Safe Zone субтитры с подсветкой активного слова и неоновая карточка выбора.

---

## Следующие шаги (с чего продолжить завтра)

1. **Отрендерить 7 консистентных кадров `swamp_hunter/n001` на бесплатном T4 (0 CU):**
   - Когда обновятся лимиты Colab, загрузить свежий [colab_keyframes_t4.ipynb](file:///Users/dimm/Workspace/project/quest-story/colab_keyframes_t4.ipynb) (в нём уже включён `COMPUTE_DTYPE = "bfloat16"` и все фиксы GGUF).
   - Запустить **1 → 2 → 3 → 4B → 4C** (**ячейку 4A пропустить** — `protagonist.png` и `storyboard.json` уже лежат на Google Drive!).
   - Проверить контакт-лист `4C` (единый ящеролюд + единый киберпанк-пиксельарт на всех 7 кадрах).
2. **Озвучить `swamp_hunter/n001` на Mac (0 CU):**
   - Подобрать 1 чистый атмосферный трек в `assets/audio/` и запустить `uv run python src/make_audio.py --story stories/swamp_hunter.yaml --node n001 --ambience assets/audio/<track>.mp3` (при необходимости подстроить `--rate` для попадания строго в `62–88 сек`).
3. **Оживить `n001` на платном Colab A100 и собрать финальный мастер-MP4:**
   - Запустить [colab_video_a100.ipynb](file:///Users/dimm/Workspace/project/quest-story/colab_video_a100.ipynb) (он автоматически пропустит FLUX, сразу запустит **Wan 2.1 I2V-14B** поверх готовых PNG с Google Drive и сам отключит A100 после упаковки `media_n001.zip`).
   - Распаковать `media_n001.zip` в `out/swamp_hunter/v1/media/n001/` и собрать `1080×1920 @ 30fps` через `uv run python src/make_video.py --story stories/swamp_hunter.yaml --node n001`.
