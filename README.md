# Quest Story — Генератор интерактивных мультсериалов для Shorts / Reels / TikTok

**Quest Story** — это полностью автономный, жанронезависимый пайплайн для создания **интерактивных вертикальных мини-сериалов** (`9:16`, `1080×1920 @ 30fps`, `62–88 сек` на серию).

Из одного короткого описания идеи (`stories/<name>.yaml`) и модульного визуального стиля (`styles/<style>.yaml`) пайплайн строит:
1. **Ветвящийся сюжет на ~23–27 серий** (от `n001` до нескольких концовок) с жёсткой проверкой логики инвентаря, локаций и персонажей в Python;
2. **Сценарии эпизодов и сквозную раскадровку (`storyboard.json`)** с единым героем, декорациями локаций, сменой планов и промптами движения;
3. **Ключевые кадры (Stage 1)** на бесплатном Google Colab **T4** (`FLUX.1-schnell` + `FLUX.1-Kontext-dev`);
4. **Анимацию видео в низком разрешении → чистый апскейл до `1080×1920` (Stage 2)** на Google Colab **L4 / A100** (`Wan 2.2 TI2V-5B` / `A14B` + `RealESRGAN_x4plus_anime_6B`);
5. **Озвучку, субтитры и финальную сборку `.mp4` (Stage 3)** локально через `Edge-TTS`, `Pillow` и `FFmpeg`.

> Главный принцип проекта: **вы никогда не правите вручную файлы внутри `out/`**. Всё настраивается декларативно через `stories/*.yaml`, `styles/*.yaml`, `config*.yaml` и `prompts/*.md`, а скрипты воспроизводимо пересобирают любой этап.

---

## Общая архитектура пайплайна

```mermaid
flowchart TD
    A["1. stories/&lt;story&gt;.yaml + styles/&lt;style&gt;.yaml"] --> B["src/make_plan.py<br/>Библия мира + дерево веток + Python-аудит<br/>→ out/&lt;story&gt;/vN/plan.json"]
    B --> C["src/write_story.py<br/>Художественный текст серий + базовый сториборд<br/>→ out/&lt;story&gt;/vN/story.json"]
    C --> D["src/storyboard.py<br/>Нарезка по ~5с + смена стиля + ref_mode + motion_prompt<br/>→ out/&lt;story&gt;/vN/storyboard.json"]
    D --> E["colab_keyframes_t4.ipynb (Colab T4, 0 CU)<br/>Stage 1: Якоря героя/локаций + FLUX.1-Kontext PNG<br/>→ media/&lt;node&gt;/frame_XX.png"]
    E --> F["colab_video_a100.ipynb (Colab L4 / A100)<br/>Stage 2: Wan 2.2 I2V (test_low) → RealESRGAN 1080p<br/>→ media/&lt;node&gt;/frame_XX.mp4"]
    F --> G["src/make_audio.py (локально)<br/>Edge-TTS озвучка + тайминги + субтитры + -14 LUFS<br/>→ audio/&lt;node&gt;_mix.mp3"]
    G --> H["src/make_video.py (локально)<br/>Склейка клипов + субтитры + карточка выбора<br/>→ shorts/&lt;node&gt;_short.mp4 (1080×1920 @ 30fps)"]
```

### Где что запускается

| Этап | Инструмент | Где запускается | Затраты GPU |
|---|---|---|---|
| **0. Сюжет и текст (LLM)** | `src/make_plan.py`, `src/write_story.py` + `colab_story_gen_t4.ipynb` | Локально (Ollama) **или** Colab **T4** | Бесплатно (`0 CU`) |
| **0.5. Раскадровка / смена стиля** | `src/storyboard.py` | Локально (CPU, ~1–2 сек) | `0` (без GPU) |
| **1. Ключевые кадры (PNG)** | `colab_keyframes_t4.ipynb` | Google Colab **T4** (16 GB) | Бесплатно (`0 CU`) |
| **2. Видео + апскейл 1080p** | `colab_video_a100.ipynb` | Google Colab **L4** (24 GB) или **A100** | ~2 CU/ч (L4) |
| **3. Озвучка и монтаж MP4** | `src/make_audio.py`, `src/make_video.py` | Локально на Mac / ПК | `0` (без GPU) |

---

## Быстрый старт (установка с нуля)

### Требования
- **Python 3.13+**
- **[uv](https://docs.astral.sh/uv/)** — менеджер окружения и зависимостей проекта
- **FFmpeg** (для локальной сборки звука и видео):
  ```bash
  brew install ffmpeg        # macOS
  # или sudo apt install ffmpeg (Linux) / winget install Gyan.FFmpeg (Windows)
  ```
- **Ollama** — локально (`ollama serve`) **или** бесплатно на Google Colab T4 через [`colab_story_gen_t4.ipynb`](colab_story_gen_t4.ipynb)
- **HuggingFace Token** (бесплатный аккаунт с принятой лицензией `FLUX.1-Kontext-dev`) — нужен только для генерации картинок в Colab

### Установка зависимостей

```bash
git clone <url-репозитория>
cd quest-story
uv sync
```

---

## Пошаговый запуск полного цикла

### Шаг 1. Настройте историю и визуальный стиль
1. Создайте или отредактируйте файл истории в `stories/<имя>.yaml` (примеры уже есть: `stories/swamp_hunter.yaml`, `stories/akrum.yaml`, `stories/three_oranges.yaml`):
   ```yaml
   out_name: akrum
   premise: "You are the weakest barbarian in the world, setting out to find the Pitcher of Life in the abandoned desert city of Akrum."
   genre: "dark desert survival adventure, tense, gritty, and darkly ironic, where wits and trickery beat brute force"
   style_file: "styles/conan_desert_pixel.yaml"
   ```
2. Выберите готовый стиль из `styles/` (`styles/dark_cyberpunk_pixel.yaml`, `styles/conan_desert_pixel.yaml`) или создайте свой файл по их образцу.

### Шаг 2. Сгенерируйте план и текст истории (LLM)
- **Вариант A — на бесплатном Colab T4 через туннель (рекомендуется, `qwen3:14b`):**
  1. Откройте [`colab_story_gen_t4.ipynb`](colab_story_gen_t4.ipynb) на T4 GPU, выполните ячейки **1** и **2A**.
  2. Скопируйте выданный URL туннеля и выполните локально:
     ```bash
     export OLLAMA_HOST="https://<выданный-url>.trycloudflare.com"
     uv run python src/make_plan.py --config config.t4.yaml --story stories/akrum.yaml
     uv run python src/write_story.py --config config.t4.yaml --story stories/akrum.yaml
     ```
- **Вариант B — полностью локально (через ваш `ollama` и `config.yaml`):**
  ```bash
  uv run python src/make_plan.py --story stories/akrum.yaml
  uv run python src/write_story.py --story stories/akrum.yaml
  ```
- Все результаты автоматически версионируются в `out/<out_name>/v1/`, `v2/`, `v3/` и т.д. (новая генерация плана никогда не перезатирает старую версию).

### Шаг 3. Соберите или пересоберите раскадровку под нужный стиль (локально, ~1 сек)
Если вы поменяли `style_file` в `stories/<name>.yaml` или хотите применить другой стиль к **уже написанной** истории без перегенерации текста:

```bash
# Пересобрать последнюю версию под стиль из stories/akrum.yaml + нарезать кадры по ~5 сек:
uv run python src/storyboard.py --story stories/akrum.yaml --resplit-shots --target-shot-sec 5.0

# Или указать конкретную версию и переопределить стиль прямо из CLI:
uv run python src/storyboard.py --story stories/akrum.yaml --version v4 --style-file styles/conan_desert_pixel.yaml --resplit-shots --target-shot-sec 5.0
```

Выходной файл: `out/<story>/v{N}/storyboard.json`.

### Шаг 4. Stage 1 — Ключевые кадры на бесплатном Colab T4
1. Загрузите `out/<story>/v{N}/storyboard.json` на Google Drive в папку:
   `MyDrive/quest-story/<story>/storyboard.json`
2. Откройте [`colab_keyframes_t4.ipynb`](colab_keyframes_t4.ipynb) на **T4 GPU**.
3. В **Cell 2** задайте `STORY_NAME = "<story>"` и `NODE_IDS = ["n001"]`.
4. Запустите **Cell 1 → 2 → 3 → 4A** (якоря героя и локаций) → **Cell 4B** (ключевые кадры `frame_01..XX.png`).
5. При необходимости перерендерите отдельные кадры через `ONLY_FRAMES = [6, 8]` и `FRAME_SEED_OVERRIDES = {6: 4242}`.

### Шаг 5. Stage 2 — Видео (`Wan 2.2`) в низком разрешении → апскейл `1080×1920`
1. Откройте [`colab_video_a100.ipynb`](colab_video_a100.ipynb) на **L4 GPU** *(рекомендуется по цене)* или **A100**.
2. В **Cell 2** задайте `STORY_NAME`, `NODE_IDS = ["n001"]`, `VIDEO_MODEL = "wan22_5b"`, `VIDEO_QUALITY = "test_low"`, `ONLY_FRAMES = [1, 4, 5, 7]`.
3. Запустите **Cell 1 → 2 → 3 → 4 → 5A → 5B** и оцените движение в встроенной HTML5-галерее.
4. Когда движение устраивает — отрендерите всю серию (`ONLY_FRAMES = []`, `VIDEO_QUALITY = "standard"`), запустите **Cell 6** (`RealESRGAN_x4plus_anime_6B` → `1080×1920 @ 30fps` без потери движения) и **Cell 7** (скачайте архив `media_<node>_1080p.zip`).

### Шаг 6. Stage 3 — Озвучка и финальный монтаж MP4 (локально)
Распакуйте скачанные клипы `frame_XX.mp4` в `out/<story>/v{N}/media/n001/` и запустите:

```bash
uv run python src/make_audio.py --story stories/akrum.yaml --node n001
uv run python src/make_video.py --story stories/akrum.yaml --node n001
```

Готовый мастер-файл появится в `out/<story>/v{N}/shorts/n001_short.mp4`.

---

## Структура репозитория

```text
quest-story/
├── README.md                     # Вы здесь — общий обзор и быстрый старт
├── STATUS.md                     # Текущий статус разработки и следующие шаги
├── SKILS.md                      # Инженерная спецификация пайплайна и граблей Colab
├── pyproject.toml / uv.lock      # Зависимости Python (управление через uv)
│
├── config.yaml                   # Базовый конфиг для локального запуска (Ollama)
├── config.t4.yaml                # Конфиг для Colab T4 (Qwen3 14B, глубина 7, 27 узлов)
├── config.colab.yaml             # Защищённый эталонный конфиг Colab (не изменять)
│
├── colab_story_gen_t4.ipynb      # Colab T4: генерация сюжета и текста (Ollama + Qwen3)
├── colab_keyframes_t4.ipynb      # Colab T4: Stage 1 — якоря и ключевые кадры (FLUX)
├── colab_video_a100.ipynb        # Colab L4/A100: Stage 2 — видео (Wan 2.2) + RealESRGAN 1080p
│
├── stories/                      # Описания конкретных историй (premise, genre, style_file)
│   ├── akrum.yaml
│   ├── cellar.yaml
│   ├── neon_sector.yaml
│   ├── swamp_hunter.yaml
│   └── three_oranges.yaml
│
├── styles/                       # Модульные визуальные стили (подключаются к любой истории)
│   ├── conan_desert_pixel.yaml
│   └── dark_cyberpunk_pixel.yaml
│
├── prompts/                      # Шаблоны промптов для LLM (планировщик, проза, режиссура)
│   ├── plan_system.md            # Системная роль планировщика
│   ├── plan_bible_draft.md       # Черновик Библии мира
│   ├── plan_bible_extract.md     # Извлечение структурированного JSON Библии
│   ├── plan_bible_audit.md       # Аудит и ремонт Библии мира
│   ├── plan_beat.md              # Генерация одного бита/узла дерева сюжета
│   ├── plan_branch_audit.md      # Аудит сквозных веток от старта до финала
│   ├── system.md                 # Системная роль писателя сцен
│   ├── prose_page.md             # Шаблон написания Shorts-эпизода
│   └── storyboard_page.md        # Шаблон LLM-режиссуры раскадровки (--enrich)
│
├── src/                          # Весь Python-код пайплайна
│   ├── make_plan.py              # Этап 0a: Библия + дерево сюжета + Python-валидация
│   ├── write_story.py            # Этап 0b: Написание прозы серий + базовый сториборд
│   ├── storyboard.py             # Этап 0c: Пересборка раскадровки, смена стиля, нарезка кадров
│   ├── make_audio.py             # Этап 3a: Edge-TTS озвучка, субтитры, микс -14 LUFS
│   ├── make_video.py             # Этап 3b: Сборка 1080×1920 MP4 (FFmpeg + Pillow)
│   ├── llm.py                    # Клиент Ollama (стриминг, конфиги, OLLAMA_HOST)
│   ├── story_paths.py            # Резолвер версий out/<story>/v{N}/ и стилей
│   └── prompt_utils.py           # Загрузка и рендеринг шаблонов prompts/*.md
│
├── docs/                         # Подробная документация по всем подсистемам
│   ├── SCRIPTS.md                # Справочник по каждому скрипту src/ и всем флагам CLI
│   ├── CUSTOMIZATION.md          # Как менять истории, стили, промпты, конфиги и голоса
│   └── COLAB_GUIDE.md            # Подробное руководство по всем 3 ноутбукам Colab и Google Drive
│
└── out/                          # (в .gitignore) Сгенерированные версии историй, медиа и MP4
```

---

## Подробная документация

- **[docs/SCRIPTS.md](docs/SCRIPTS.md)** — подробный разбор каждого скрипта в `src/`, всех аргументов командной строки, версионирования `out/<story>/v{N}/` и примеров запуска.
- **[docs/CUSTOMIZATION.md](docs/CUSTOMIZATION.md)** — как создавать свои истории, писать и переключать визуальные стили (`styles/*.yaml`), редактировать промпты (`prompts/*.md`), настраивать LLM (`config*.yaml`), озвучку и параметры видео.
- **[docs/COLAB_GUIDE.md](docs/COLAB_GUIDE.md)** — пошаговое руководство по работе со всеми тремя Colab-ноутбуками, структурой папок на Google Drive, точечным перерендером кадров и решением частых проблем.
