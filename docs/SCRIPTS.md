# Справочник по скриптам (`src/`)

Все скрипты запускаются через `uv run python src/<script>.py ...` из корня репозитория.

---

## 1. Общие правила путей и версионирования (`src/story_paths.py`)

Все сгенерированные материалы сохраняются в папку `out/` (она исключена из Git):

```text
out/<out_name>/v{N}/
├── plan.json            # Библия мира + дерево узлов и выборов
├── plan.md              # Читаемый план истории
├── story.json           # Полная структура серий, фреймов и раскадровки
├── story.md             # Читаемый текст истории
├── shorts_script.md     # Сценарий для озвучки и монтажа Shorts
├── storyboard.json      # Продакшн-раскадровка (кадры, якоря, промпты, continuity)
├── audio/               # Озвучка (_voice.mp3, _mix.mp3, .srt, .ass, .timing.json)
├── media/               # Ключевые кадры и клипы (characters/, locations/, n001/frame_XX.png|.mp4)
└── shorts/              # Готовые финальные видео (n001_short.mp4)
```

- **`make_plan.py`** по умолчанию создаёт **новую версию** `v{N+1}` (чтобы никогда не потерять предыдущий вариант). С флагом `--resume` продолжает последнюю прерванную версию `v{N}`.
- **`write_story.py`, `storyboard.py`, `make_audio.py`, `make_video.py`** по умолчанию берут **последнюю версию** `v{N}`. Чтобы работать с более ранней версией (например, `v4`), передайте `--version v4` (или `--version 4`).
- Все скрипты поддерживают три способа указать историю:
  - `--story stories/akrum.yaml` *(рекомендуемый — автоматически подхватывает `out_name`, `premise`, `genre`, `seed` и `style_file`)*;
  - `--out-name akrum [--version v4]`;
  - `--plan out/akrum/v4/plan.json` (явный путь к файлу).

---

## 2. `src/make_plan.py` — Планирование сюжета и Python-аудит

**Назначение:** создаёт Библию мира (`protagonist`, `protagonist_appearance`, `setting`, `tone`, `places`, `objects`, `characters`, `secret`) и строит дерево ветвлений от `n001` до всех концовок (`depth 0..6` или `0..7` = до 27 узлов). Проверяет строгий `World State` в Python: инвентарь, перемещения по локациям, появление NPC, отсутствие тупиковых/противоречивых веток.

**Вход:** `stories/<story>.yaml`, `config*.yaml`, `styles/<style>.yaml` (опционально), шаблоны `prompts/plan_*.md`.  
**Выход:** `out/<story>/v{N}/plan.json` и `plan.md`.

### Флаги CLI

| Флаг | Описание |
|---|---|
| `premise` *(позиционный, опционально)* | Текст завязки, если не используется `--story` |
| `--config <path>` | Конфиг LLM (`config.yaml` по умолчанию; для Colab T4 используйте `config.t4.yaml`) |
| `--story <path>` | Путь к YAML/JSON файлу истории (например, `stories/akrum.yaml`) |
| `--style-file <path>` | Модульный визуальный стиль (`styles/*.yaml`) — задаёт визуальный стиль описаний персонажей в Библии |
| `--out-name <name>` | Имя папки истории внутри `out/` |
| `--version <vN>` | Явно выбрать конкретную версию (например, `v1` или `1`) |
| `--resume` | Продолжить генерацию последней незавершённой версии вместо создания `v{N+1}` |
| `--bible-only` | Сгенерировать и проверить только Библию мира, без дерева битов |
| `--skip-audit` | Пропустить финальный аудит сквозных веток |
| `--audit-only` | Запустить только аудит и ремонт веток поверх уже готового `plan.json` |

### Примеры

```bash
# Новая версия плана через Colab T4 (туннель)
uv run python src/make_plan.py --config config.t4.yaml --story stories/akrum.yaml

# Продолжить прерванную генерацию
uv run python src/make_plan.py --config config.t4.yaml --story stories/akrum.yaml --resume

# Проверить/починить ветки в существующей версии v4
uv run python src/make_plan.py --config config.t4.yaml --story stories/akrum.yaml --version v4 --audit-only
```

---

## 3. `src/write_story.py` — Написание прозы и базовой раскадровки

**Назначение:** превращает каждый узел `plan.json` в художественный текст эпизода Shorts (2-е лицо, настоящее время, целевой коридор `62–88 сек`), разбивает его на кадры, валидирует консистентность фактов/персонажей и сразу сохраняет базовый `storyboard.json`.

**Вход:** `out/<story>/v{N}/plan.json`, `prompts/system.md`, `prompts/prose_page.md`.  
**Выход:** `story.json`, `story.md`, `shorts_script.md`, `storyboard.json`.

### Флаги CLI

| Флаг | Описание |
|---|---|
| `--config <path>` | Конфиг LLM (`config.yaml` / `config.t4.yaml`) |
| `--story <path>` | Файл истории (`stories/*.yaml`) |
| `--out-name <name>` / `--version <vN>` / `--plan <path>` | Выбор целевой папки версии |
| `--style-file <path>` | Переопределить визуальный стиль (если не задан, берётся `style_file` из `stories/*.yaml`) |
| `--limit <N>` | Написать не более `N` ещё не готовых эпизодов |
| `--node <id ...>` | Сгенерировать или переписать только указанные узлы (например, `--node n001 n002`) |
| `--force` | Переписать уже готовые узлы заново |

### Примеры

```bash
# Написать всю историю (автоматически подхватывает style_file из stories/akrum.yaml)
uv run python src/write_story.py --config config.t4.yaml --story stories/akrum.yaml

# Переписать только эпизод n001
uv run python src/write_story.py --config config.t4.yaml --story stories/akrum.yaml --node n001 --force
```

---

## 4. `src/storyboard.py` — Пересборка раскадровки, смена стиля и нарезка кадров

**Назначение:** **главный инструмент для быстрой пересборки `storyboard.json` без повторной генерации текста LLM**. Работает локально за ~1–2 секунды:
- применяет выбранный визуальный стиль (`styles/*.yaml`) ко всем кадрам, `character_sheets`, `location_sheets` и `card_theme`;
- нарезает текст эпизода на короткие ~5-секундные кадры (`--resplit-shots`), идеально совпадающие 1:1 с 5-секундными клипами `Wan 2.2`;
- автоматически назначает кинематографический `ref_mode` (`hero_in_set`, `hero_closeup`, `set_only`, `hero_with_npc`) с антиповтором ракурсов и очисткой лишних деталей (на крупных планах вырезает ноги/обувь, на `set_only` убирает героя);
- строит жанрово-адаптивный `motion_prompt` (песок/жара для пустыни, туман/рябь для болота, пыль в лучах для руин и т.д.);
- вычисляет сквозные связи `continuity` между родительскими и дочерними сериями.

**Вход:** `out/<story>/v{N}/story.json` + `styles/<style>.yaml`.  
**Выход:** обновлённые `out/<story>/v{N}/storyboard.json`, `story.json`, `shorts_script.md`.

### Флаги CLI

| Флаг | Описание |
|---|---|
| `--story <path>` | Файл истории (автоматически берёт `style_file:` из этого файла) |
| `--style-file <path>` | Явно указать/переопределить стиль (`styles/conan_desert_pixel.yaml` и т.д.) |
| `--version <vN>` | Конкретная версия (например, `--version v4`; по умолчанию — последняя) |
| `--out-name <name>` / `--plan <path>` | Альтернативный способ указать историю |
| `--resplit-shots` | Перенарезать эпизоды по границам предложений на кадры длительностью `--target-shot-sec` |
| `--target-shot-sec <float>` | Целевая длительность одного кадра при `--resplit-shots` (по умолчанию `5.0`) |
| `--force` | Принудительно пересобрать даже LLM-обогащённые кадры |
| `--enrich` | Включить LLM-режиссуру через `prompts/storyboard_page.md` (1 запрос к Ollama на эпизод) |
| `--config <path>` | Конфиг LLM (нужен только вместе с `--enrich`) |
| `--node <id ...>` | Ограничить обработку конкретными узлами (например, `--node n001`) |
| `--limit <N>` | Ограничить число узлов при `--enrich` |

### Примеры

```bash
# Пересобрать последнюю версию под стиль, прописанный в stories/akrum.yaml, с нарезкой по 5 сек
uv run python src/storyboard.py --story stories/akrum.yaml --resplit-shots --target-shot-sec 5.0

# Применить другой стиль к конкретной версии v4 без редактирования stories/akrum.yaml
uv run python src/storyboard.py --story stories/akrum.yaml --version v4 --style-file styles/conan_desert_pixel.yaml --resplit-shots --target-shot-sec 5.0

# LLM-режиссура только для пилотного эпизода n001 (требует Ollama)
uv run python src/storyboard.py --config config.t4.yaml --story stories/akrum.yaml --enrich --node n001
```

---

## 5. `src/make_audio.py` — Озвучка, субтитры и сведение (`-14 LUFS`)

**Назначение:** генерирует речь через бесплатный Microsoft `Edge-TTS` (рассказчик + отдельные голоса для диалогов NPC), вычисляет точные тайминги каждого кадра, создаёт субтитры `.srt` / `.ass` и сводит финальную дорожку с эмбиентом (сайдчейн-приглушение фона + нормализация `-14 LUFS`).

**Вход:** `out/<story>/v{N}/storyboard.json` (или `story.json`).  
**Выход:** `out/<story>/v{N}/audio/<node>_voice.mp3`, `<node>_mix.mp3`, `<node>.srt`, `<node>.ass`, `<node>.timing.json`.

### Флаги CLI

| Флаг | Описание |
|---|---|
| `--story` / `--out-name` / `--version` / `--plan` / `--config` | Выбор истории и версии |
| `--node <id ...>` | Какие узлы озвучить (например, `--node n001`) |
| `--limit <N>` | Ограничить число озвучиваемых серий |
| `--voice <name>` | Голос рассказчика Edge-TTS (по умолчанию `en-US-ChristopherNeural`) |
| `--rate <str>` | Скорость речи (например, `-6%`) |
| `--pitch <str>` | Высота голоса (например, `-2Hz`; для `MultilingualNeural` автоматически сбрасывается в `+0Hz`) |
| `--ambience <val>` | Фон: `"procedural"` (по умолчанию), путь к реальному `.mp3`/`.wav`, или `"none"` |
| `--no-card-vo` | Не озвучивать финальную карточку выбора / концовки |

### Пример

```bash
uv run python src/make_audio.py --story stories/swamp_hunter.yaml --node n001 --ambience assets/audio/swamp_night.mp3
```

---

## 6. `src/make_video.py` — Локальная сборка финального Shorts MP4

**Назначение:** склеивает видеоклипы (`frame_XX.mp4`) и/или статичные кадры (`frame_XX.png`) из `media/<node>/` под точные тайминги из `audio/<node>.timing.json`, рендерит субтитры и финальную карточку выбора внутри Safe Zone (`Pillow RGBA`) и кодирует мастер-файл **`1080×1920 @ 30fps`, `libx264` (`yuv420p`), `AAC` 192 kbps**.

**Вход:** `storyboard.json`, `audio/<node>_mix.mp3`, `audio/<node>.timing.json`, `media/<node>/frame_XX.mp4|.png`.  
**Выход:** `out/<story>/v{N}/shorts/<node>_short.mp4`.

### Флаги CLI

| Флаг | Описание |
|---|---|
| `--story` / `--out-name` / `--version` / `--plan` / `--config` | Выбор истории и версии |
| `--node <id ...>` *(обязательный)* | Узлы для сборки (например, `--node n001`) |
| `--style-file <path>` | Переопределить тему карточки выбора (`card_theme`) и `pixel_crisp` |
| `--media-dir <path>` | Нестандартная папка с `frame_XX.mp4` / `frame_XX.png` |
| `--dry-audio` | Использовать чистый голос (`_voice.mp3`) без фонового эмбиента |
| `--preview-placeholders` | Собрать превью-заглушки (без картинок/видео) для проверки таймингов и субтитров |
| `--no-subtitles` | Не вшивать субтитры поверх видео |
| `--clip-extend <slow\|pingpong>` | Как дотягивать короткий I2V-клип до длительности фразы: `slow` (плавное замедление вперёд до 1.45× + лёгкий холд, **по умолчанию**) или `pingpong` |

### Пример

```bash
uv run python src/make_video.py --story stories/swamp_hunter.yaml --node n001
```

---

## 7. Служебные модули (`src/`)

- **`src/llm.py`** — обёртка над `ollama.Client` со стримингом (`stream=True`, защищает от таймаутов Cloudflare 524), загрузкой конфига (`STORY_CONFIG` env или `config.yaml`) и приоритетом переменной окружения `OLLAMA_HOST` над `host:` в YAML.
- **`src/story_paths.py`** — единый резолвер `stories/*.yaml`, версий `out/<story>/v{N}/` и слияния модульных стилей `styles/*.yaml` в конфиг.
- **`src/prompt_utils.py`** — загрузка шаблонов из `prompts/*.md`, подстановка `{{placeholder}}` и обрезка хвоста предыдущей сцены (`prev_tail`).
