# Статус проекта `quest-story`

*Обновлено: 2026-12-13*

**Цель:** полностью автономная, 100% жанронезависимая генерация **целостных интерактивных мини-сериалов** (вся 27-узловая история = один большой мультфильм, разбитый на связанные Shorts-части с развилками от старта до финалов) в формате **монетизируемых вертикальных Shorts** (`1080×1920 @ 30fps`, единый мастер-файл под **YouTube Shorts, TikTok и Instagram Reels**, коридор **62–88 сек**).

**Приоритет производства (утверждён 2026-12-11):**
1. **Этап 1 — Ключевые кадры (ПРОЙДЕН на пилоте `n001`!):** довести ключевые PNG до уровня цельного мультфильма (разные планы, единый герой/мир, точечный реролл отдельных кадров) на бесплатном Colab T4 (`0 CU`).
2. **Этап 2 — Качественное видео в низком разрешении → чистый апскейл без потери сюжета (ГОТОВ К ПЕРВОМУ ТЕСТУ!):** настроить генерацию видео сильной моделью (`Wan 2.2 TI2V-5B` по умолчанию, 24 fps, на Colab L4/A100) в дешёвом низком разрешении (`test_low` `384×640`) ради высокой физики и актёрки, и затем апскейлить одобренные клипы до `1080×1920` через `RealESRGAN_x4plus_anime_6B` (`spandrel`) со **100% сохранением каждого движения**.
3. **Этап 3 — Склейка и озвучка (ПОСЛЕ Этапа 2):** локальная сборка финального `.mp4` + озвучка и субтитры на Mac (`src/make_audio.py`, `src/make_video.py`). Менеджер проекта — `uv`.

---

## Что сделано и проверено

### 1. Этап 1 завершён и визуально проверен на пилоте `swamp_hunter/n001` (2026-12-11, коммиты `44cf43c`, `4b04047`)
- **Стабильность быстрого `FP16` на бесплатном T4 ([colab_keyframes_t4.ipynb](file:///Users/dimm/Workspace/project/quest-story/colab_keyframes_t4.ipynb)):**
  - Добавлены защитные `FP16` clamp-хуки (`[-60000, 60000]`) на `ff`, `ff_context`, `proj_mlp`, `FluxTransformerBlock`, `FluxSingleTransformerBlock` + обрезка `pe`/`ppe` до каста.
  - Добавлен мгновенный ранний обрыв `_FP16NaNAbort` через `callback_on_step_end` (прерывает NaN-кадр за ~4–8 сек вместо 2 мин впустую).
  - Внедрён **двухпроходный отложенный `bf16_retry_queue`:** проблемный кадр больше не переводит в медленный `bfloat16` всю оставшуюся серию — сначала все остальные кадры рендерятся быстро в `FP16`, и только в конце 1 раз грузится `bfloat16` исключительно для 1–2 отложенных кадров.
  - Компактный `clip_p` (< 77 токенов): CLIP теперь получает `ракурс + суть действия + стиль` без обрезки `action:` / `scene focus:`.
- **Умная кино-режиссура и выбор референса по смыслу кадра ([src/storyboard.py](file:///Users/dimm/Workspace/project/quest-story/src/storyboard.py) + [colab_keyframes_t4.ipynb](file:///Users/dimm/Workspace/project/quest-story/colab_keyframes_t4.ipynb)):**
  - Введён 100% жанронезависимый **`ref_mode`** с антиповтором между соседними кадрами:
    - `hero_in_set` (`protagonist + location_set`) — общий/средний/клиффхэнгер план;
    - `hero_closeup` (**только `protagonist.png`**) — крупный план лица/глаз или рук (из промпта автоматически вырезаются упоминания ног/коленей/стоп `_trim_lower_body_cues`, убирая лишние конечности);
    - `set_only` (**только `location_set.png`, БЕЗ героя!**) — макро-вставка предмета или тревожный пейзаж/POV вдаль (убирает туманное мыло и клонирование стоящего героя).
  - Добавлены **`ONLY_FRAMES = []`** и **`FRAME_SEED_OVERRIDES = {}`** для точечного перерендера 1–2 конкретных кадров за пару минут; шаги Kontext подняты `10 → 16` (черновик) и `20 → 24` (чистовик).
  - Переписан генератор `motion_prompt`: убран шумный стиль-спам (`flickering`, `strictly preserve pixel-art edges`), вместо него — конкретное физическое действие каждой сцены + движение камеры.
- **Живой результат на `swamp_hunter/n001` (проверено визуально по [out/swamp_hunter/v1/images/frame_01.png](file:///Users/dimm/Workspace/project/quest-story/out/swamp_hunter/v1/images/frame_01.png)..[frame_09.png](file:///Users/dimm/Workspace/project/quest-story/out/swamp_hunter/v1/images/frame_09.png)):**
  - **Общая оценка: 8.5 / 10.** Единство героя (10/10), единство мира/атмосферы (9.5/10), анатомия без лишних ног и тумана (9.5/10).
  - Сильные кадры: `F01` (бредёт по воде), `F02` (крупный план лица), `F03` (чистый шаг с 2 лапами и хвостом), `F04` (идеальный макро-инсерт ржавого крючка в грязи — 10/10!), `F05` (присел и вытягивает крючок руками), `F07` (далёкий силуэт человека под бирюзовой молнией), `F09` (клиффхэнгер со спины).
  - *Точечно можно докрутить позже через `ONLY_FRAMES = [6, 8]`:* `F06` (пока без крючка в руках) и `F08` (по ракурсу похож на `F02`).
  - *Вывод по бесплатному `LTX-Video 2B` (Ячейка 4D):* на 18 шагах + `fp16` VAE давал статику с шумом — для качественной анимации переходим сразу на семейство **`Wan 2.2`**.

### 2. Собран ноутбук Этапа 2: `Wan 2.2` + чистый апскейл в `1080×1920` (2026-12-11, коммит `700b5fe`)
- Полностью переработан [colab_video_a100.ipynb](file:///Users/dimm/Workspace/project/quest-story/colab_video_a100.ipynb) под **Colab L4 (24 GB, ~2 CU/ч)** и **Colab A100 (40/80 GB)**:
  - Переключатель **`VIDEO_MODEL`**: по умолчанию **`"wan22_5b"`** (`Wan-AI/Wan2.2-TI2V-5B-Diffusers`, **24 fps**, чистый `bfloat16`, без CLIPVisionModel, `mod_value = 32`), плюс `"wan22_a14b"` (27B MoE) и `"wan21_14b"` (14B-480P).
  - Режимы **`VIDEO_QUALITY`**: по умолчанию **`"test_low"`** (`384×640`, 73 кадра @ 24 fps = `~3.04с`, 25 шагов — быстро и дёшево с полной 5B-физикой!), `"standard"` (`480×800`, 121 кадр = `~5.04с`, 40 шагов), `"high_720p"` (`704×1216`).
  - **`ONLY_FRAMES = [1, 4, 5, 7]`** по умолчанию + **`MOTION_OVERRIDES = {}`** + **`FRAME_SEED_OVERRIDES = {}`** для быстрой точечной настройки 4 разнотипных кадров.
  - **Ячейка 5B:** встроенная HTML5-галерея видео прямо внутри Colab (сразу смотрим движение рядом друг с другом).
  - **Ячейка 6 (`spandrel` + `RealESRGAN_x4plus_anime_6B`):** работает на PyTorch 2.6+ / Python 3.13 без сломанного `basicsr`, апскейлит одобренные клипы `×4` (`1536×2560`) → суперсэмплинг с 0% искажения пропорций в **`1080×1920 @ 30fps` H.264 CRF 16**, сохраняя **100% каждого движения и сюжета** в `media/<nid>/frame_XX.mp4`.
  - `AUTO_DISCONNECT = False` на время интерактивной настройки.

### 3. Чистка проекта, удаление хардкода, переименование ноутбука и полная документация (2026-12-12, коммит `78a304f`)
- **Чистка репозитория:** удалены устаревшие неиспользуемые файлы (`main.py`, `src/build_graph.py`, `src/gen_node.py`, пустая `data/` и 5 legacy-шаблонов из `prompts/`); общие утилиты промптов вынесены в [src/prompt_utils.py](file:///Users/dimm/Workspace/project/quest-story/src/prompt_utils.py).
- **Переименование ноутбука генерации историй:** `colab_runner.ipynb` → [colab_story_gen_t4.ipynb](file:///Users/dimm/Workspace/project/quest-story/colab_story_gen_t4.ipynb) (убран хардкод киберпанк-стиля — по умолчанию подтягивается `style_file` из `stories/*.yaml`; добавлена опциональная автонарезка `storyboard.py --resplit-shots`).
- **Полный аудит и удаление хардкода (100% конфигурация через YAML/файлы):**
  - создан модульный стиль [styles/conan_desert_pixel.yaml](file:///Users/dimm/Workspace/project/quest-story/styles/conan_desert_pixel.yaml) (подключён в [stories/akrum.yaml](file:///Users/dimm/Workspace/project/quest-story/stories/akrum.yaml));
  - [src/storyboard.py](file:///Users/dimm/Workspace/project/quest-story/src/storyboard.py) теперь **автоматически** пересобирает раскадровку под заданный `style_file` (из CLI или `stories/*.yaml`), использует жанрово-адаптивный `_ambient_motion_cue()`, нейтральные ракурсы и fallback внешности героя/NPC для старых Библий;
  - [colab_keyframes_t4.ipynb](file:///Users/dimm/Workspace/project/quest-story/colab_keyframes_t4.ipynb) (Cell 4B): вычищены зашитые `2D pixel-art style`, `cartoon` и `head/scale/eye/cloak` — весь стиль и внешность на 100% берутся из `storyboard.json`;
  - [src/make_video.py](file:///Users/dimm/Workspace/project/quest-story/src/make_video.py): превью-заглушки (`--preview-placeholders`) берут цвета из `card_theme` стиля;
  - [src/make_audio.py](file:///Users/dimm/Workspace/project/quest-story/src/make_audio.py): исправлен краш `--help` из-за неэкранированного `%` в `DEFAULT_RATE`;
  - [src/llm.py](file:///Users/dimm/Workspace/project/quest-story/src/llm.py) приоритизирует `OLLAMA_HOST`, из [config.t4.yaml](file:///Users/dimm/Workspace/project/quest-story/config.t4.yaml) убран протухший туннель, обновлены метаданные и зависимости (`pydantic>=2.0`) в [pyproject.toml](file:///Users/dimm/Workspace/project/quest-story/pyproject.toml).
- **Полная документация для новых пользователей:** [README.md](file:///Users/dimm/Workspace/project/quest-story/README.md), [docs/SCRIPTS.md](file:///Users/dimm/Workspace/project/quest-story/docs/SCRIPTS.md), [docs/CUSTOMIZATION.md](file:///Users/dimm/Workspace/project/quest-story/docs/CUSTOMIZATION.md), [docs/COLAB_GUIDE.md](file:///Users/dimm/Workspace/project/quest-story/docs/COLAB_GUIDE.md).
- **GitHub:** всё запушено в `origin/main` (`78a304f`, `f55324e`). *(Защищённые настройки `config.colab.yaml` и `plan.genre` в `config.yaml` не тронуты; ручных правок `out/` не делается — все выходные файлы пересобираются скриптами пользователем.)*

### 4. Чистая генерация `akrum/v1` в стиле `conan_desert_pixel` + Этап 1 для `akrum/n001` (2026-12-13)
- **Очистка устаревших версий `out/akrum/v1–v5`:** по результатам аудита удалены все старые версии (`v1–v4` имели устаревшую Библию без `protagonist_appearance` / внешности NPC, у `v4` перебор по длительности `117.4с`; `v5` была заражена киберпанком).
- **Сгенерирована новая чистая `out/akrum/v1/`** на `qwen3:14b` (Colab T4 через туннель `ngrok` / `trycloudflare`, `config.t4.yaml` + [stories/akrum.yaml](file:///Users/dimm/Workspace/project/quest-story/stories/akrum.yaml) + [styles/conan_desert_pixel.yaml](file:///Users/dimm/Workspace/project/quest-story/styles/conan_desert_pixel.yaml)):
  - [plan.json](file:///Users/dimm/Workspace/project/quest-story/out/akrum/v1/plan.json) — 27 узлов (глубина 7), полноценная внешность героя (`protagonist_appearance`) и всех 3 NPC (*Ralik*, *Mira*, *The Dying Sorcerer*), 5 пустынных локаций (*Broken Gate Courtyard → Sun-Scorched Hall → Ashen Stairwell → Chamber of the Withering Flame → Tomb of the Dying Sorcerer*).
  - [story.json](file:///Users/dimm/Workspace/project/quest-story/out/akrum/v1/story.json) — все 27 эпизодов (подтверждён бесшовный auto-resume `write_story.py` с `n017/27` после обрыва туннеля).
  - [storyboard.json](file:///Users/dimm/Workspace/project/quest-story/out/akrum/v1/storyboard.json) — пересобран с `--resplit-shots --target-shot-sec 5.0` (14/27 в окне 62–88с; `n001` = **86.8 сек**, `monetization_ok: True`, **10 сюжетных кадров**, **0 утечек киберпанка** по всем 27 эпизодам).
- **Этап 1 (`colab_keyframes_t4.ipynb`) для `akrum/n001` выполнен:** ключевые кадры первой ноды сгенерированы на бесплатном T4 и сохранены на Google Drive.
- **Запуск Этапа 2 (`colab_video_a100.ipynb`) временно отложен:** в выходной день в Colab не было свободных слотов L4/A100 (сбрасывало на T4 при наличии 44 CU).

---

## Следующие шаги (с чего продолжить)

1. **Первый живой тест Этапа 2 — `Wan 2.2 TI2V-5B` (`test_low` + апскейл) на Colab L4 (или A100):**
   - Убедиться в **Среда выполнения → Управление сеансами**, что не висят старые T4-сеансы, и открыть [colab_video_a100.ipynb](file:///Users/dimm/Workspace/project/quest-story/colab_video_a100.ipynb) из GitHub (`slimslk/quest_story_generator`, `main`).
   - Выбрать **Runtime → Change runtime type → L4** *(оптимум по цене: ~2 CU/ч, 24 GB VRAM, нативный `bf16`, на балансе 44 CU)* или **A100**.
   - Запустить **Cells `1 → 2 → 3 → 4 → 5A → 5B`** на 4 разнотипных кадрах **`akrum/n001`** (`STORY_NAME = "akrum"`, `ONLY_FRAMES = [1, 5, 6, 8]`, `VIDEO_MODEL = "wan22_5b"`, `VIDEO_QUALITY = "test_low"`) — либо на `swamp_hunter/n001` (`ONLY_FRAMES = [1, 4, 5, 7]`).
   - Оценить качество физики и движений прямо в HTML5-галерее **5B**:
     - При необходимости скорректировать движение через `MOTION_OVERRIDES` / `FRAME_SEED_OVERRIDES` (или сравнить с `VIDEO_MODEL = "wan22_a14b"` на A100).
     - Когда движение устраивает — запустить **Ячейку 6** (`RealESRGAN_x4plus_anime_6B` → `1080×1920`) и проверить чистоту апскейла без потери сюжета.
2. **Улучшение надёжности туннеля в [colab_story_gen_t4.ipynb](file:///Users/dimm/Workspace/project/quest-story/colab_story_gen_t4.ipynb) (по желанию):**
   - Добавить в Ячейку 2A поддержку **`NGROK_AUTHTOKEN`** (из Colab Secrets) как надёжный fallback при `HTTP 429` на анонимном `trycloudflare.com` (плюс авто-клонирование с GitHub для Варианта B).
3. **Докрутить полную серию `n001` (`akrum` или `swamp_hunter`) и Этап 3 (склейка + озвучка на Mac):**
   - Отрендерить все сюжетные клипы `n001` в `"standard"` (5 сек @ 24 fps) + Ячейка 6 (`1080×1920`) → скачать `media_n001_1080p.zip`, распаковать в `out/<story>/v1/media/n001/` и собрать финальный Short локально через `src/make_audio.py` + `src/make_video.py`.
   - При желании в `colab_keyframes_t4.ipynb` можно выставить `NODE_IDS = "all"` для Ячейки 4A (увидеть эталоны всех 4 персонажей и всех 5 локаций `akrum` за 1 прогон), а перед 4B вернуть нужные `NODE_IDS`.
