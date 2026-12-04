# Статус проекта `quest-story`

*Обновлено: 2026-11-30*

**Цель:** полностью автономная, 100% жанронезависимая генерация интерактивных квест-историй в формате **монетизируемых вертикальных Shorts-мультфильмов** (`1080×1920 @ 30fps`, единый мастер-файл под **YouTube Shorts, TikTok и Instagram Reels**, коридор **62–88 сек**) с озвучкой, субтитрами, сменными визуальными стилями (`styles/*.yaml`), паспортами внешности всех персонажей, рендером кадров/анимации на Colab A100 (`FLUX → Wan 2.1 / LTX-Video I2V`, 100% анимированный мультик) и локальной сборкой финального `.mp4` на Mac через FFmpeg + Pillow. Менеджер проекта — `uv`.

---

## Что сделано и проверено

### 1. Универсальный мастер-формат под монетизацию и сменные стили (`config.yaml`, `config.t4.yaml`, `styles/`)
- Закреплён единый стандарт `video` под монетизацию всех 3 площадок одновременно:
  - **`9:16` (`1080 × 1920 @ 30fps`)**, `libx264` (`yuv420p`, High), `AAC` 48 kHz stereo 192 kbps, нормализация **`-14 LUFS`**.
  - **Окно монетизации: `62–88 сек`** (цель **`68–84 сек`** — строго **> 60 сек** для TikTok Creator Rewards и строго **< 90 сек** для охватов Instagram Reels), **8 кадров на ролик** (`7 сюжетных + 1 карточка выбора/финала`), **`hero_i2v_frames: "all"`** (полноценный 100% анимированный мультик).
  - **Общая безопасная зона (`safe_zone_px`)**: `top: 250, bottom: 420, left: 80, right: 150` — субтитры и карточка выбора не перекрываются UI ни на одной платформе.
  - Реальная калибровка темпа озвучки по живому замеру Edge-TTS (`en-US-ChristopherNeural`, `rate=-6%`): **`words_per_sec: 2.20`**, `choice_card_sec: 11`, `ending_card_sec: 6`.
- Создана модульная система сменных стилей (`--style-file` / `style_file:` в `stories/*.yaml` через [src/story_paths.py](file:///Users/dimm/Workspace/project/quest-story/src/story_paths.py)):
  - [styles/dark_cyberpunk_pixel.yaml](file:///Users/dimm/Workspace/project/quest-story/styles/dark_cyberpunk_pixel.yaml) — мрачный 2D киберпанк-пиксельарт (`pixel_crisp: true`, слот под FLUX LoRA, неоновая тема карточек выбора, без жёсткой заглушки `character_card`). Стиль меняется в любой момент без перегенерации сюжета и озвучки.

### 2. Планировщик v2.5 и прозаические валидаторы (`src/make_plan.py`, `src/write_story.py`, `prompts/*.md`)
Все улучшения 100% жанронезависимы и покрыты детерминированными тестами:
- **Протагонист и его главная фишка (`PROTAGONIST`):** добавлено поле `Bible.protagonist` (кто герой, его главная слабость/ограничение и цель), проброшено через Библию, `slim_bible_text()`, `plan_beat.md` и `prose_page.md`. Доработан `PREMISE_ROLE_RE` и `_protagonist_in_characters()` для именованных героев без артикля (*«You are Prince Torr»*).
- **Авто-внешность всех персонажей под активный визуальный стиль:**
  - `make_plan.py` принимает `--style-file` / `style_file` и передаёт `VISUAL STYLE FOR VIDEO CHARACTERS` в Библию.
  - Генерируются `Bible.protagonist_appearance` и `Character.appearance` для каждого NPC (силуэт, одежда, цвета, примета в манере выбранного стиля) → автоматически подставляются в `image_prompt` каждого кадра и в блок **`character_sheets`** в `storyboard.json`.
- **Защита от немотивированных выборов и «пустых ружей Чехова» (`_ungrounded_choice_nouns`):** валидатор в `make_plan.py` и `write_story.py` проверяет, что конкретные цели/механизмы в выборах (`symbol`, `stairwell`, `door`, `key`, `lever`, `panel` и т.д.) реально показаны и мотивированы в самой сцене.
- **Визуальное обозначение новых комнат:** промпт + валидатор `unintroduced destination name` требуют до перехода визуально обозначить название новой комнаты (табличка, надпись, указатель) без описания её внутренностей.
- **Строгий ввод новых NPC (`FIRST APPEARANCE`):** `assign_child_endings()` отдаёт приоритет концовкам с уже встреченными на ветке персонажами (`+4.0` / `-3.5`), а `write_story.py` проверяет `CHAR_INTRO_RE` на первом появлении любого незнакомого NPC (вес 5).
- **Закрытые эпилоги + победные финалы + глубина 7 (27 узлов):**
  - В `plan_bible_draft.md` закреплено требование: минимум 2 однозначно хороших победных финала + чёткая необратимая судьба в каждом `bad` и `final` исходе.
  - В `write_story.py` добавлен валидатор завершённости (`ENDING_CLIFFHANGER_RE` + `ENDING_BAD_FATE_RE` / `ENDING_FINAL_FATE_RE`, вес 4), запрещающий обрывать концовки на открытии люка/двери.
  - В `config.t4.yaml` поднята глубина `max_depth: 7` (**27 узлов** вместо 23), чтобы все ветки доходили до финальной локации и полноценной развязки.

### 3. Продакшн-раскадровка, озвучка и сборка видео (`src/storyboard.py`, `src/make_audio.py`, `src/make_video.py`)
- **[src/storyboard.py](file:///Users/dimm/Workspace/project/quest-story/src/storyboard.py) + [prompts/storyboard_page.md](file:///Users/dimm/Workspace/project/quest-story/prompts/storyboard_page.md):** автогенерация `storyboard.json` (дорожки `voiceover` с разбивкой `narrator`/NPC, `audio` с `ambience`/`sfx`/`music_mood`, `visual` с `image_prompt`/`motion_prompt`/`animation_mode`, `character_sheets`, `cast_voices`) + опциональный LLM-режиссёр (`--enrich`).
- **[src/make_audio.py](file:///Users/dimm/Workspace/project/quest-story/src/make_audio.py):** локальная озвучка на Mac через `edge-tts==7.4.1` (`en-US-ChristopherNeural` с автозащитой `pitch=+0Hz` для `Multilingual`-голосов), пословные субтитры `.srt` и `.ass`, точные таймкоды кадров (`audio/<id>.timing.json`), сведение с фоном через FFmpeg sidechain-ducking и нормализация `-14 LUFS`. Проверено вживую на `out/akrum/v3/audio/n001_mix.mp3` (`58.1s`, `-14.35 LUFS`). *(Замечание: временный `procedural`-эмбиент шипит из-за `anoisesrc` — для чистового видео подкладывать нормальный музыкальный трек через `--ambience path/to/bg.mp3` или `--dry-audio`.)*
- **[src/make_video.py](file:///Users/dimm/Workspace/project/quest-story/src/make_video.py):** локальный FFmpeg + Pillow сборщик финального мастер-файла **`1080×1920 @ 30fps`** (работает без `libass`/`drawtext`!): стыкует I2V-клипы `.mp4` (с плавным ping-pong при нехватке длины) или кадры `.png` по миллисекундам из `timing.json`, рисует Safe-Zone субтитры с неоновой подсветкой активного слова и киберпанк-карточку выбора `OPTION 1 / OPTION 2`. Проверен вживую на [out/akrum/v3/shorts/n001.mp4](file:///Users/dimm/Workspace/project/quest-story/out/akrum/v3/shorts/n001.mp4) (`h264 1080×1920 30fps yuv420p`, `aac 48kHz stereo`, `58.11s`).

### 4. Colab-ноутбуки с надёжным туннелем и автоудалением рантайма (`colab_runner.ipynb`, `colab_video_a100.ipynb`)
- **[colab_runner.ipynb](file:///Users/dimm/Workspace/project/quest-story/colab_runner.ipynb) (T4):** переведён на `http://127.0.0.1:11434` (устранён IPv6 `502 Bad Gateway`), добавлены автопроверка/перезапуск `ollama serve`, `SELF-CHECK: HTTP 200 OK` публичного туннеля и фоновый сторож простоя (**idle watchdog**, по умолчанию 5 мин после конца генерации → `google.colab.runtime.unassign()`).
- **[colab_video_a100.ipynb](file:///Users/dimm/Workspace/project/quest-story/colab_video_a100.ipynb) (A100):** полный рендер `storyboard.json` → ключевые кадры `FLUX.1-schnell` / `FLUX.1-dev` (+ опциональная Style LoRA) → 100% анимация всех кадров через **Wan 2.1 I2V-14B** или **LTX-Video**, сохранение на Google Drive (`SAVE_TO_DRIVE = True`) и автоудаление платного A100 сразу после рендера (`AUTO_DISCONNECT = True`).

### 5. Итоги большого батч-прогона 3 историй на T4 (81 Shorts, стиль `dark_cyberpunk_pixel`)

| История | Узлы | Хронометраж ср. (в 62–88с) | `character_sheets` | Логич. флаги | Победные финалы | Русский перевод |
|---|---|---|---|---|---|---|
| **`akrum/v5`** (слабый варвар, Кувшин Жизни) | 27 | `95.1с` (10/27) | **4/4** | 4/27 | `n024`, `n027` | [out/akrum/v5/story.ru.md](file:///Users/dimm/Workspace/project/quest-story/out/akrum/v5/story.ru.md) |
| **`three_oranges/v2`** (принц Торр, Дирелла, 3 апельсина) | 27 | **`91.5с` (17/27)** | **3/3** | **2/27** | `n026` | [out/three_oranges/v2/story.ru.md](file:///Users/dimm/Workspace/project/quest-story/out/three_oranges/v2/story.ru.md) |
| **`swamp_hunter/v1`** (ящеролюд-ловец жаб, спасение семьи) | 27 | `92.1с` (13/27) | **4/4** | 12/27 | `n025`, `n027` | [out/swamp_hunter/v1/story.ru.md](file:///Users/dimm/Workspace/project/quest-story/out/swamp_hunter/v1/story.ru.md) |

*(Защищённые настройки `config.colab.yaml` и `plan.genre` в `config.yaml` не тронуты.)*

---

## Изменённые и созданные файлы (сегодня)

- `styles/dark_cyberpunk_pixel.yaml` — модульный стиль «мрачный 2D киберпанк-пиксельарт»
- `stories/neon_sector.yaml`, `stories/three_oranges.yaml`, `stories/swamp_hunter.yaml`, `stories/akrum.yaml` — стори-конфиги
- `src/storyboard.py`, `prompts/storyboard_page.md` — продакшн-раскадровка (`storyboard.json`, `character_sheets`, `--style-file`, `--enrich`)
- `src/make_audio.py` — озвучка `edge-tts`, субтитры `.srt`/`.ass`, `timing.json`, микс `-14 LUFS`
- `src/make_video.py` — локальная сборка мастер-файла `1080×1920 @ 30fps` (FFmpeg + Pillow, Safe Zone, подсветка субтитров, карточка выбора)
- `colab_video_a100.ipynb` — ноутбук рендера 2D-мультика на Colab A100 (`FLUX → Wan 2.1 / LTX-Video`, Drive + автоудаление рантайма)
- `colab_runner.ipynb` — пересобранный T4-ноутбук (`127.0.0.1:11434`, self-check 200 OK, idle auto-shutdown)
- `src/story_paths.py`, `src/make_plan.py`, `src/write_story.py`, `prompts/plan_bible_draft.md`, `prompts/plan_bible_extract.md`, `prompts/plan_beat.md`, `prompts/prose_page.md` — `PROTAGONIST`, стиль-адаптированная внешность персонажей, `_ungrounded_choice_nouns`, `FIRST APPEARANCE`, закрытые эпилоги, окно 62–88 сек
- `config.yaml`, `config.t4.yaml`, `pyproject.toml` — видеостандарт `1080×1920 @ 30fps`, `max_depth: 7` (в T4), зависимости `edge-tts` и `pillow`
- `out/akrum/v4/`, `out/akrum/v5/`, `out/three_oranges/v1/`, `out/three_oranges/v2/`, `out/swamp_hunter/v1/` — полные версионные выходы + русские переводы `story.ru.md`

---

## Следующие шаги

1. **Выбор пилотной истории и точечная доводка текста/аудио (0 CU):**
   - Пользователь читает [akrum/v5/story.ru.md](file:///Users/dimm/Workspace/project/quest-story/out/akrum/v5/story.ru.md), [three_oranges/v2/story.ru.md](file:///Users/dimm/Workspace/project/quest-story/out/three_oranges/v2/story.ru.md) и [swamp_hunter/v1/story.ru.md](file:///Users/dimm/Workspace/project/quest-story/out/swamp_hunter/v1/story.ru.md) и выбирает историю для первого пилотного Shorts (`n001`).
   - Подобрать 1–2 чистых атмосферных музыкальных трека без АП в `assets/audio/` (вместо шипящего `procedural`-эмбиента) и озвучить пилотный `n001` через `src/make_audio.py --ambience assets/audio/<track>.mp3` (проверить попадание строго в `62–88 сек`).
2. **Первый реальный 2D киберпанк-пиксельарт мультфильм на Colab A100:**
   - Загрузить выбранный `storyboard.json` на Google Drive и прогнать [colab_video_a100.ipynb](file:///Users/dimm/Workspace/project/quest-story/colab_video_a100.ipynb) (опционально сначала прогнать `storyboard.py --enrich --node n001` на T4 для кинематографичных FLUX/Wan-промптов).
   - Скачать `media_n001.zip` на Mac и собрать финальный `1080×1920 @ 30fps` мастер-файл через `uv run python src/make_video.py`.
3. **Усиление качества под серию (по итогам пилота):**
   - При необходимости подключить FLUX Pixel-Art LoRA + референс-листы из `character_sheets` (или ComfyUI headless API с FP8/SageAttention для 2–3× ускорения на A100).
   - Уменьшить число ретраев по длине в `write_story.py` (например, `frames_per_node: 7` = 6 сюжетных кадров + 1 карточка, ~140–160 слов с первой попытки).
