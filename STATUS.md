# Статус проекта `quest-story`

*Обновлено: 2026-11-29*

**Цель:** полностью автономная, жанронезависимая и логически строгая генерация интерактивных квест-историй в формате **сценариев коротких вертикальных роликов (Shorts, 1 страница = 1 ролик)** с последующей озвучкой, генерацией ключевых кадров (FLUX) и видео (Wan 2.1 / LTX-Video I2V). Поддерживается работа как локально на ноутбуке (4B CPU), так и через **бесплатный Colab T4 GPU (`qwen3:14b`)** по Cloudflare-туннелю с локальным хранением всех артефактов на Mac; менеджер проекта — `uv`.

---

## Что сделано и проверено

### 1. Проектные директории, стори-файлы и авто-версионирование (`src/story_paths.py`, `stories/`)
- Создан модуль [src/story_paths.py](file:///Users/dimm/Workspace/project/quest-story/src/story_paths.py) и стори-файлы [stories/akrum.yaml](file:///Users/dimm/Workspace/project/quest-story/stories/akrum.yaml), [stories/cellar.yaml](file:///Users/dimm/Workspace/project/quest-story/stories/cellar.yaml).
- Каждый запуск планировщика с `--story FILE` или `--out-name NAME` автоматически создаёт новую подпапку версии **`out/<story>/v{N}/`** (`v1`, `v2`, `v3`…). Продолжение прерванной версии — через `--resume` (или `--version vK`).
- `src/write_story.py` также поддерживает `--story`, `--out-name`, `--version` и `--plan`, складывая `story.json`, `story.md` и `shorts_script.md` прямо рядом с `plan.json` в ту же `out/<story>/v{N}/`.
- Все ранние плоские файлы из корня `out/` перенесены в архив `out/old/`.

### 2. Инфраструктура Colab T4 GPU + стриминг (`src/llm.py`, `config.t4.yaml`, `colab_runner.ipynb`)
- В [src/llm.py](file:///Users/dimm/Workspace/project/quest-story/src/llm.py) `chat_text()` и `chat_json()` переведены на **`stream=True`** (`_chat_stream()`), что полностью устранило обрывы Cloudflare-туннеля по `Error 524: Proxy Read Timeout`.
- Создан отдельный конфиг [config.t4.yaml](file:///Users/dimm/Workspace/project/quest-story/config.t4.yaml) под **`qwen3:14b`** (`num_ctx: 8192`, `draft_think: false`, `audit_think: false` со Structured CoT `check_notes`) и готовый ноутбук [colab_runner.ipynb](file:///Users/dimm/Workspace/project/quest-story/colab_runner.ipynb) (установка `zstd` + Ollama + `qwen3:14b` + **Вариант A: туннель на Mac**, **Вариант B: автономно с Google Drive**).
- **Ускорение и качество на T4 `qwen3:14b`:** полный цикл (библия + 23 узла плана + автоаудит + 23 Shorts-сценария) сократился с **~75–95 минут** (4B CPU) до **~16.5 минут** (~6–12 с на узел/страницу).
- `config.colab.yaml` и `plan.genre` в `config.yaml` не тронуты.

### 3. Планировщик v2.4 — усиленная логика (`src/make_plan.py`, `prompts/plan_*.md`)
Закрыты корневые причины логических разрывов (100% жанронезависимо):
- **Привязка предметов к комнатам (`StoryObject.found_in`):** каждый предмет Библии закреплён за конкретной локацией (минимум 2–3 в ранних комнатах); `slim_bible_text()` явно показывает неподобранные предметы **текущей** комнаты и подталкивает к их сбору в `gains`.
- **Защита от утечек чужих комнат:** `slim_bible_text()` скрывает внутреннее описание `[ADJACENT NEXT]` и функции предметов из других комнат, чтобы двери/обои соседних комнат не попадали раньше времени в текущую комнату.
- **Контроль Библии (`bible_problems`, `normalize_bible`, `plan_bible_audit.md`):**
  - Запрет протагониста в списке NPC (`_protagonist_in_characters`), автовосстановление перепутанных полей `name`/`knows`, извлечение физического `connection` из `description`.
  - Запрет одноразовых «капельных» предметов (`single drop`), противоречивой вертикали (*«лестница вверх в подвал»*) и ранних плохих концовок, требующих предмет из более глубокой комнаты.
- **Строгие инварианты битов, инвентаря и переходов (`beat_problems`, `fill_beat`, `audit_and_repair_branches`):**
  - `_char_takes_item()` отслеживает местоимения (`he/she/they`) через предложения — чужой предмет не попадает в `gains`.
  - `_items_given_away()` удаляет из `inventory` потомков предметы, отданные/разбитые на `live`-узле.
  - Запрещена смерть читателя на `live`-узлах (`LIVE_FATAL_RE`), телепорты на концовках без перемещения (`expected_location`), фантомные предметы в концовках и повтор разрушенных преград (`latch`, `pedestal`, `wall`, `shatters`, `clicks open`).
  - Взвешенный скоринг попыток `_beat_problem_score()` (сломанный `choices count` с весом 10 никогда не перебивает попытку с 2 реальными выборами) + автоочередь критических флагов в ветвевом аудите (с Rollback Guard).
  - Проверка реакции `live`-бита на выбранное действие (`via`) и обязательного входа в новую комнату при смене `location != parent_location`.

### 4. Генератор сценариев Shorts и прозаические валидаторы (`src/write_story.py`, `prompts/prose_page.md`)
- Каждая страница нарезается на **5 кадров с ролями и таймкодами** (`HOOK → DISCOVERY → COMPLICATION → CLIFFHANGER → CHOICE/ENDING CARD`, `start_sec` / `end_sec` / `duration_sec`) и экспортируется одновременно в `story.json`, `story.md` и готовый сценарий **`shorts_script.md`**.
- Добавлены жёсткие логические валидаторы прозы (`prose_problems` + взвешенный `_prose_problem_score`):
  - **Обязательный вход в новую комнату в Кадре 1** (`new room transition missing`) при смене `location != parent_location` (проверено вживую перегенерацией `v3` `n004` и `n008` на T4 за 12 сек).
  - **Реакция Кадра 1 на выбор `via`** (`opening paragraph ignores`).
  - **Строгое владение предметами:** запрет `your <item> / in your pocket/satchel / you clutch` для предметов вне входящего `inventory`, и требование сначала показать подбор нового `gain` до владения им.
  - Запрет деталей и названий чужих комнат (`_other_room_exclusives`, `wrong room name`), повторного отпирания уже открытых дверей (`re-unlocks`), захлопывания двери перед выбором «войти через неё» (`slams or seals`), преждевременной потери/открытия, пересказа развилки в прозе (`INLINE_CHOICE_RE`) и реплик у немых (`mute`) персонажей.

### 5. Итоги контрольных прогонов `akrum` (`out/akrum/v1`, `v2`, `v3`)

| Метрика | `v1` (4B CPU) | `v2` (4B CPU) | **`v3` (`qwen3:14b`, T4)** |
|---|---|---|---|
| Полное время (план + 23 прозы) | ~75 мин | ~95 мин | **~16.5 мин** |
| Библия (LLM-аудит) | 1 замечание | 2 замечания | **`clean (0 issues)` с 1-й попытки** |
| Прохождение комнат на всех 4 финалах | 3–4 / 4 | 3–4 / 4 | **5/5 комнат на ВСЕХ 4 финалах** |
| Флаги `REVIEW` на финалах (`n020`–`n023`) | 0/4 | 1/4 | **0/4** |
| Точный формат 5 кадров | 23/23 | 22/23 | **23/23** |
| Хронометраж Shorts | ~85с (213 сл.) | ~57с (135 сл.) | **30–56с, ср. 44с (102 сл.)** |
| Фантомные предметы / телепорты / шаблонные выборы | были | частично | **0** |

Для всех трёх версий (`v1`, `v2`, `v3`) подготовлены русские переводы `out/akrum/v*/story.ru.md`. В `v3` ветки честно расходятся по инвентарю (`Ember Ring` есть только в правой ветке и обыгрывается только там).

---

## Изменённые и созданные файлы

- `src/story_paths.py` — загрузка стори-файлов и версионирование `out/<story>/v{N}/`
- `stories/akrum.yaml`, `stories/cellar.yaml` — проектные стори-файлы
- `config.t4.yaml`, `colab_runner.ipynb` — конфиг и ноутбук для запуска `qwen3:14b` на Google Colab T4 (туннель на Mac + автономный режим Drive)
- `src/llm.py` — стриминг `_chat_stream()` (`stream=True`) против Cloudflare 524
- `src/make_plan.py` — планировщик v2.4 (`found_in`, запрет протагониста в NPC, анти-утечки, местоимения в `_char_takes_item`, `_items_given_away`, взвешенный скоринг, вход в новую комнату)
- `src/write_story.py` — генератор Shorts-сценариев (`story.json`, `story.md`, `shorts_script.md`) + полный набор логических валидаторов
- `prompts/plan_bible_draft.md`, `prompts/plan_bible_extract.md`, `prompts/plan_bible_audit.md`, `prompts/plan_beat.md`, `prompts/plan_branch_audit.md`, `prompts/prose_page.md` — обновлённые промпты под `found_in`, строгую логику и формат Shorts
- `out/akrum/v1/`, `out/akrum/v2/`, `out/akrum/v3/` — полные версионные выходы (`plan.json`, `plan.md`, `story.json`, `story.md`, `shorts_script.md`, `story.ru.md`); старые плоские файлы перенесены в `out/old/`
- `SKILS.md`, `STATUS.md` — актуальные правила проекта и статус

*(Не тронуты: `config.colab.yaml`, `plan.genre` в `config.yaml`, `prompts/plan_bible.md`.)*

---

## Согласованная архитектура и следующие шаги

Принята гибридная схема экономии ресурсов (бесплатный T4 на текст/звук → платный A100 только на чистовое видео → монтаж локально на Mac):

1. **Тюнинг Shorts под 60–90 секунд + `storyboard` (`src/write_story.py`, `prompts/prose_page.md`):**
   - Поднять целевой объём озвучки до **145–210 слов (~65–90 сек)** и расширить раскадровку до **6–8 визуальных кадров** + карточка выбора.
   - Убрать мелкую непонятку с названиями новых комнат (давать визуальный ориентир/надпись до перехода).
   - Добавить структурированный `storyboard` на каждый кадр: `voiceover` (с тегами диктора/NPC), `audio` (`ambience` + `sfx`), `visual` (`image_prompt` `9:16` + `motion_prompt`).
2. **Этап озвучки и субтитров (0 CU — локально на Mac или на бесплатном T4):**
   - Собрать прототип на 1 ролик (`n001`): `edge-tts` (мгновенно на Mac + word-level таймкоды субтитров) или open-source TTS на T4 (`Chatterbox` / `Kokoro` / `F5-TTS`) + фоновый эмбиент/SFX с FFmpeg sidechain-ducking.
3. **Этап генерации картинок и видео (Colab A100 с покупными CU):**
   - Двухшаговый пайплайн **Keyframes (`FLUX.1-dev` / `FLUX-schnell` + консистентность героя) → Image-to-Video (`Wan 2.1/2.2 I2V-14B` или быстрый `LTX-Video`)**.
   - Гибридный монтаж для экономии CU: 2–3 ключевые сцены в ролике оживляются через I2V, остальные — плавным 2.5D Ken Burns + эффектами через **FFmpeg локально на Mac** → готовый `shorts/n001.mp4`.
