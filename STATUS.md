# Статус проекта `quest-story`

*Обновлено: 2026-12-10*

**Цель:** полностью автономная, 100% жанронезависимая генерация **целостных интерактивных мини-сериалов** (вся 27-узловая история = один большой мультфильм, разбитый на связанные Shorts-части с развилками от старта до финалов) в формате **монетизируемых вертикальных Shorts** (`1080×1920 @ 30fps`, единый мастер-файл под **YouTube Shorts, TikTok и Instagram Reels**, коридор **62–88 сек**) с озвучкой, субтитрами, сменными стилями (`styles/*.yaml`), едиными персонажами и локациями (`characters/` + `locations/` → `FLUX.1-Kontext-dev` GGUF на бесплатном T4), дешёвым/бесплатным черновым I2V-предпросмотром (`LTX-Video 2B` на T4, 0 CU), чистовой анимацией на Colab A100 (`Wan 2.1 I2V-14B`) и локальной сборкой финального `.mp4` на Mac. Менеджер проекта — `uv`.

---

## Что сделано и проверено

### 1. Чистый GitHub-репозиторий (2026-12-10)
- Настроен полный [.gitignore](file:///Users/dimm/Workspace/project/quest-story/.gitignore) (`out/`, `data/`, медиа `*.mp4/*.mp3/*.wav/*.zip`, `.idea/`, `.DS_Store`, `.env*`, кэши).
- Полностью очищена история коммитов (`git filter-branch` + `git gc --aggressive`): `.git` уменьшился с **19 МБ до 320 КБ**, секретов в истории нет, локальная `out/` (26 МБ) сохранена.
- Проект опубликован на GitHub: `github.com:slimslk/quest_story_generator.git` (ветка `main`, последний пуш — `4eaf195`).

### 2. Сериальная связность на всю 27-частевую историю и киномонтаж (2026-12-10)
- **[src/storyboard.py](file:///Users/dimm/Workspace/project/quest-story/src/storyboard.py) и [prompts/storyboard_page.md](file:///Users/dimm/Workspace/project/quest-story/prompts/storyboard_page.md):**
  - Добавлены **`location_sheets`** (1 раз на всю историю создаются пустые мастер-декорации локаций — для `swamp_hunter`: `Muddy Shoreline`, `Thorned Thicket`, `Hollow Caves`, `Willow Glade`).
  - Добавлен сквозной граф переходов **`continuity`** на каждом эпизоде (`parent_id`, `parent_location`, `via_choice`, `same_location_as_parent`, `parent_last_story_frame`, `next_branches`) и режимы склейки `continuity_mode`.
  - Добавлен lossless/идемпотентный флаг `--resplit-shots --target-shot-sec 5.0` (пересобирает прозу без потери текста, склеивая мелкие <9-словные фразы) и **9-шаговый цикл разных киноракурсов (`CINEMATIC_SHOT_CYCLE`)** — больше нет похожих кадров подряд.
  - Пересобран пилот [out/swamp_hunter/v1/storyboard.json](file:///Users/dimm/Workspace/project/quest-story/out/swamp_hunter/v1/storyboard.json): в `n001` теперь **9 чётких разных кинопланов** (`82.3с` с карточкой выбора), `4/4` `character_sheets`, `4/4` `location_sheets`.
- **[src/make_video.py](file:///Users/dimm/Workspace/project/quest-story/src/make_video.py):**
  - Убран обратный **ping-pong** реверс по умолчанию: `--clip-extend slow` (default) мягко тянет клип строго **вперёд** (до `1.45×` + удержание финала), поэтому дождь больше не летит вверх и герои не шагают задом наперёд.

### 3. Ускоренный бесплатный T4-ноутбук + бесплатный I2V-черновик (2026-12-10)
- **[colab_keyframes_t4.ipynb](file:///Users/dimm/Workspace/project/quest-story/colab_keyframes_t4.ipynb) (0 CU, коммит `4eaf195`):**
  - **Скорость выросла в ~13× на бесплатном T4** (с **13 мин/кадр** в `bf16` до **~52–55 сек/кадр** в гибридном режиме!):
    - T5-XXL в `bfloat16` (1× на старте), **VAE в `float32`** через безопасную обёртку `_enable_fp32_vae(...)` (устранила `Half vs float` и чёрные кадры!), GGUF Q4_K_M трансформер в **аппаратном `float16`** на Tensor Cores T4 + **быстрый 2× `FP16` seed-retry** при редком `NaN` перед откатом на `bfloat16`.
  - **Исправлены оба визуальных бага первого прогона `4B`:**
    1. Сплющивание по горизонтали в `_compose_side_by_side` → заменено на пропорциональный `ImageOps.fit` (`320×544 + 320×544 = 640×544`, 0% искажений, кратно 16).
    2. Клонирование/зум прошлого кадра в `FLUX.1-Kontext-dev` → отключено (`USE_PREV_FRAME_REF = False`), теперь опора всегда на **`protagonist.png + location_set.png`** (единый герой + единый мир) с жёсткой командой `CAMERA CUT TO <shot_type>` в начале промпта!
  - **Поддержка прогона всей истории и веток:** `NODE_IDS` поддерживает `["n001"]`, `["n001","n002","n003"]`, **`"main_path"`** (сквозная ветка от старта до финала: `n001 → n002 → n005 → n009 → n013 → n017 → n021 → n024`) и `"all"` (все 27 частей) с автосортировкой `depth 0 → 7`.
  - **Новая ячейка `4D` (0 CU):** 2-фазный RAM-safe **`Lightricks/LTX-Video` 2B** (4-bit T5 → выгрузка → 2B целиком в VRAM ~5 ГБ) для бесплатной черновой живой анимации (`draft_i2v/frame_XX.mp4`, `384×672`).
- **[colab_video_a100.ipynb](file:///Users/dimm/Workspace/project/quest-story/colab_video_a100.ipynb):** обновлён многорядный контакт-лист `4b` и чистая упаковка `media_<nid>.zip` (без `draft_i2v/`).

### 4. Состояние Google Drive и локальных историй
- **На Google Drive (`MyDrive/quest-story/swamp_hunter/`):** уже готовы эталон героя `media/characters/protagonist.png` и декорация `media/locations/muddy_shoreline.png`! (Нужно только обновить `storyboard.json` на свежую 9-кадровую версию с Mac.)
- **Готовые 27-узловые истории на Mac:** `swamp_hunter/v1` (**пилот**), `three_oranges/v2`, `akrum/v5`. *(Защищённые настройки `config.colab.yaml` и `plan.genre` в `config.yaml` не тронуты.)*

---

## Следующие шаги (с чего продолжить в следующий раз)

1. **Прогнать быстрые 9 разных кинокадров `swamp_hunter/n001` + бесплатный I2V-черновик на T4 (0 CU):**
   - Открыть свежий [colab_keyframes_t4.ipynb](file:///Users/dimm/Workspace/project/quest-story/colab_keyframes_t4.ipynb) в Colab прямо из GitHub (`slimslk/quest_story_generator`, `main`).
   - В **Ячейке 2** поставить **`FORCE_UPLOAD_STORYBOARD = True`** и подгрузить локальный [out/swamp_hunter/v1/storyboard.json](file:///Users/dimm/Workspace/project/quest-story/out/swamp_hunter/v1/storyboard.json) (9 разных ракурсов + `location_sheets` + `continuity`).
   - Запустить **1 → 2 → 3 → 4B → 4C** (**4A пропустить** — `protagonist.png` и `muddy_shoreline.png` уже на Drive; займёт ~8–9 мин).
   - Проверить сетку в **4C** (нет сплющивания, 9 реально разных ракурсов, единый герой и болото).
   - Запустить **4D** (бесплатный черновой I2V `LTX-Video 2B`, 0 CU) и **5** (скачать `preview_n001.zip`).
2. **Собрать и посмотреть первый живой черновой MP4 на Mac (0 CU):**
   - Распаковать `preview_n001.zip` в `out/swamp_hunter/v1/media/n001/`.
   - Подобрать 1 чистый атмосферный трек в `assets/audio/` и собрать ролик:
     - `uv run python src/make_audio.py --story stories/swamp_hunter.yaml --node n001 [--ambience assets/audio/<track>.mp3]`
     - `uv run python src/make_video.py --story stories/swamp_hunter.yaml --node n001 --media-dir out/swamp_hunter/v1/media/n001/draft_i2v`
3. **Масштабирование на ветку / всю историю и чистовой рендер A100:**
   - После утверждения стиля/динамики на `n001` протестировать первую развилку (`["n001","n002","n003"]`) или сквозную ветку `"main_path"` (8 частей от старта до финала).
   - Когда черновик полностью устроит — переключить `DRAFT_PREVIEW = False` (`576×1024`, 20 шагов) и прогнать чистовую анимацию **Wan 2.1 I2V-14B** в [colab_video_a100.ipynb](file:///Users/dimm/Workspace/project/quest-story/colab_video_a100.ipynb).
