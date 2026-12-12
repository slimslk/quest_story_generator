# Руководство по настройке и кастомизации

Этот файл объясняет, **что и где менять**, чтобы запускать собственные истории, визуальные стили, модели и параметры без правки кода и без ручного редактирования файлов в `out/`.

---

## 1. Как создать новую историю (`stories/<name>.yaml`)

Создайте файл в папке `stories/`, например `stories/viking_fjord.yaml`:

```yaml
out_name: viking_fjord      # имя папки в out/viking_fjord/v1, v2, ... (только латиница/цифры/_/-)
premise: "You are an exiled Norse skald..."   # (обязательно) завязка истории на английском
genre: "grim Viking survival adventure, gritty and tense, with ancient sea myths"  # жанр/тон
style_file: "styles/conan_desert_pixel.yaml" # путь к модульному визуальному стилю
seed: 42                    # (опционально) зерно генерации структуры ветвлений
```

> **Важно:** `genre` и `style_file` влияют на этап планирования (`make_plan.py`) — Библия мира описывает локации и внешность персонажей с учётом указанного стиля. Если вы хотите кардинально поменять эпоху/мир (например, с киберпанка на пустынное фэнтези), лучше сгенерировать новую версию плана (`make_plan.py` → `write_story.py`). Если сюжет уже подходит по миру, а меняется только художественная подача — достаточно пересобрать раскадровку через `src/storyboard.py`.

---

## 2. Как создать или поменять визуальный стиль (`styles/<style>.yaml`)

Стили полностью отделены от сюжетов. Один и тот же файл стиля можно применять к любой истории.

### Структура файла стиля

```yaml
name: "conan_desert_pixel"
description: "Короткое описание стиля для человека"

images:
  # Главный визуальный стиль — добавляется в каждый промпт якорей и ключевых кадров
  style: >-
    classic 2D sword-and-sorcery desert pixel art, Conan the Barbarian retro indie game animation frame,
    blazing midday desert sun, scorching heat haze, golden ochre and terracotta sand dunes,
    sun-bleached cracked stone ruins, warm amber and bronze rim lighting, deep harsh sunlit cast shadows,
    windblown sand dust, weathered leather fur and rusted iron textures, crisp pixel clusters and dithering,
    bold heroic retro silhouettes, flat 2D sprite aesthetic, no 3D render, no smooth airbrush

  # Что строго запрещено в кадре (негативный промпт)
  negative_prompt: >-
    photorealistic, 3D CGI render, smooth airbrushed gradients, blurry, out of focus,
    watermark, readable text, subtitles, HUD overlay, deformed hands, extra limbs,
    cyberpunk, neon lights, sci-fi, modern technology, rain, dark night

  # Оставьте пустым "", чтобы внешность героя бралась автоматически из Библии истории.
  # Заполняйте только если хотите жёстко зафиксировать одну внешность героя поверх Библии.
  character_card: ""

  # Общее описание характера движения (используется как ориентир для LLM-режиссуры --enrich)
  motion_style: >-
    2D sword-and-sorcery desert pixel-art animation, crisp frame-by-frame indie game motion,
    windblown desert sand and shimmering heat haze, fluttering tattered cloth in hot dry wind

  # true = чёткое масштабирование без замыливания пикселей при сборке MP4
  pixel_crisp: true

  # Опционально: HuggingFace LoRA для FLUX (например, pixel-art LoRA)
  lora_repo: ""
  lora_weight: 0.85

video:
  # "all" = анимировать каждый сюжетный кадр; либо число (например, 3) для эконом-режима
  hero_i2v_frames: "all"

  # Цветовая палитра финальной карточки выбора / концовки в make_video.py
  card_theme:
    box_bg: "0x1A1108@0.86"       # цвет и прозрачность подложки (FFmpeg hex@alpha)
    box_border: "0xF5A623@0.92"   # цвет рамки
    title_color: "#FFB830"        # заголовок ("WHAT DO YOU DO?")
    text_color: "#FFF6E5"         # текст вариантов выбора
    accent_color: "#E0522A"       # акценты (A / B)
```

### Как пересобрать раскадровку под свой стиль

1. Пропишите `style_file: "styles/<ваш_стиль>.yaml"` в `stories/<ваша_история>.yaml` **или** передайте `--style-file` прямо в команду.
2. Запустите:
   ```bash
   uv run python src/storyboard.py --story stories/<ваша_история>.yaml --resplit-shots --target-shot-sec 5.0
   ```
   *(Если нужно пересобрать конкретную старую версию, добавьте `--version v4`.)*
3. Скрипт за ~1 секунду перепишет `out/<история>/v{N}/storyboard.json`: обновит `character_sheets`, `location_sheets`, `image_prompt`, `negative_prompt`, `motion_prompt` и `card_theme` под новый стиль.

---

## 3. Конфигурация LLM и формата видео (`config.yaml` / `config.t4.yaml`)

В проекте три конфига:
- **`config.yaml`** — локальный запуск Ollama (по умолчанию `qwen3-4b-q5-story:latest`, глубина `max_depth: 6`).
  > **Ограничение проекта:** не меняйте поле `plan.genre` в `config.yaml` (жанр каждой истории задаётся в её собственном `stories/<name>.yaml`).
- **`config.t4.yaml`** — запуск на Google Colab T4 (`qwen3:14b`, `num_ctx: 8192`, `max_depth: 7` = 27 узлов). Адрес туннеля передаётся через переменную окружения `export OLLAMA_HOST="https://..."`.
- **`config.colab.yaml`** — защищённый эталонный файл конфигурации (**не редактировать**).

### Ключевые параметры конфига

| Секция / ключ | Что регулирует |
|---|---|
| `model` | Имя модели в Ollama (`qwen3:14b`, `qwen3:8b`, и т.д.) |
| `verbosity` | `0` = тихо, `1` = прогресс по шагам, `2` = полный текст и статистика токенов |
| `options.num_ctx` | Размер контекстного окна LLM (`4096` для 4B, `8192` для 14B) |
| `story.max_depth` | Глубина дерева выборов (`6` или `7`; при `max_width: 2` глубина `7` даёт ~27 эпизодов) |
| `story.max_width` | Максимум параллельных живых веток на одном уровне (`2` или `4`) |
| `video.min_duration_sec` / `max_duration_sec` | Целевой коридор монетизации Shorts (`62–88` сек: >60с для TikTok, <90с для Reels) |
| `video.safe_zone_px` | Отступы от краёв экрана (`top: 250, bottom: 420, left: 80, right: 150`), чтобы кнопки YouTube/TikTok/Reels не перекрывали субтитры и карточки выбора |
| `video.words_per_sec` | Скорость речи для расчёта длительности (`2.20` откалибровано под `en-US-ChristopherNeural` с `-6%`) |
| `plan.branch_audit` | `true` = автоматическая проверка и ремонт логики всех веток после генерации плана |

---

## 4. Шаблоны промптов для LLM (`prompts/*.md`)

Все инструкции для языковой модели вынесены в отдельные Markdown-файлы — их можно править без изменения Python-кода.

| Файл | Где используется | За что отвечает |
|---|---|---|
| `prompts/plan_system.md` | `make_plan.py` | Системная роль архитектора ветвящихся квестов |
| `prompts/plan_bible_draft.md` | `make_plan.py` | Генерация черновика Библии мира (сеттинг, локации, предметы, персонажи, концовки) |
| `prompts/plan_bible_extract.md` | `make_plan.py` | Извлечение строгого JSON Библии из черновика |
| `prompts/plan_bible_audit.md` | `make_plan.py` | Проверка и ремонт логических дыр Библии до генерации дерева |
| `prompts/plan_beat.md` | `make_plan.py` | Генерация одного узла (бита) сюжета с учётом локального контекста и инвентаря |
| `prompts/plan_branch_audit.md` | `make_plan.py` | Финальный аудит целых веток от старта до концовок |
| `prompts/system.md` | `write_story.py` | Системная роль сценариста Shorts (2-е лицо, настоящее время, кинематографичность) |
| `prompts/prose_page.md` | `write_story.py` | Шаблон написания одного эпизода (структура 7–9 битов, ритм, клиффхэнгер) |
| `prompts/storyboard_page.md` | `storyboard.py --enrich` | Шаблон LLM-режиссуры раскадровки (если включён режим `--enrich`) |

---

## 5. Кастомизация озвучки и финального видео

- **Смена голоса рассказчика:** передайте `--voice` в `src/make_audio.py`. Посмотреть все доступные голоса Edge-TTS:
  ```bash
  uv run edge-tts --list-voices | grep en-US
  ```
- **Своя фоновая музыка / эмбиент:** положите `.mp3` или `.wav` в `assets/audio/` (исключено из Git) и передайте `--ambience assets/audio/desert_wind.mp3` в `src/make_audio.py`. Громкость фона автоматически приглушается под речь (sidechain ducking) и сводится к `-14 LUFS`.
- **Без субтитров или только чистый голос:** используйте флаги `--no-subtitles` и `--dry-audio` в `src/make_video.py`.
