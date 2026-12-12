# Руководство по Google Colab ноутбукам и Google Drive

Тяжёлые GPU-задачи вынесены в **три независимых ноутбука**, каждый из которых отвечает за свой этап и оптимальный тип видеокарты.

| Ноутбук | Этап | Рекомендуемый GPU | Стоимость |
|---|---|---|---|
| [`colab_story_gen_t4.ipynb`](../colab_story_gen_t4.ipynb) | Генерация сюжета и прозы (Ollama + Qwen3 14B) | **T4** (16 GB) | Бесплатно (`0 CU`) |
| [`colab_keyframes_t4.ipynb`](../colab_keyframes_t4.ipynb) | **Stage 1:** Якоря героя/локаций + ключевые кадры (`FLUX.1`) | **T4** (16 GB) | Бесплатно (`0 CU`) |
| [`colab_video_a100.ipynb`](../colab_video_a100.ipynb) | **Stage 2:** Видео (`Wan 2.2`) + апскейл `1080×1920` (`RealESRGAN`) | **L4** (24 GB) или **A100** | ~2 CU/ч на L4 |

---

## Единая структура папок на Google Drive

Ноутбуки Stage 1 и Stage 2 обмениваются файлами через Google Drive по строгому адресу:

```text
MyDrive/quest-story/<STORY_NAME>/
├── storyboard.json                      # Вы загружаете сюда out/<story>/v{N}/storyboard.json
└── media/
    ├── characters/
    │   ├── protagonist.png              # Генерируется в Stage 1 Cell 4A (1 раз на историю)
    │   └── <npc_slug>.png               # NPC из Библии (если есть в выбранных эпизодах)
    ├── locations/
    │   └── <location_slug>.png          # Пустые декорации локаций (Cell 4A, 1 раз на историю)
    └── n001/                            # Папка эпизода
        ├── frame_01.png .. frame_XX.png # Ключевые кадры Stage 1 (Cell 4B)
        ├── i2v_raw/                     # Сырые низкоразрешённые тесты Stage 2 (Cell 5A)
        │   └── wan22_5b_test_low/
        │       └── frame_01.mp4 ..
        └── frame_01.mp4 .. frame_XX.mp4 # Готовые апскейл-клипы 1080×1920 @ 30fps (Cell 6)
```

---

## Ноутбук 1: `colab_story_gen_t4.ipynb` (Сюжет и текст на T4)

**Зачем нужен:** запускает `Ollama` + `qwen3:14b` на бесплатной видеокарте T4 (в 5–10× быстрее и умнее локальной 4B модели на CPU).

### Режим A (рекомендуемый — туннель на локальный ПК/Mac)
1. В Colab выберите **Runtime → Change runtime type → T4 GPU**.
2. Запустите **Cell 1** (установка Ollama + скачивание `qwen3:14b`, ~1–2 мин).
3. Запустите **Cell 2A** — поднимется Cloudflare-туннель, пройдёт самопроверка `HTTP 200 OK` и появится команда:
   ```bash
   export OLLAMA_HOST="https://<random-id>.trycloudflare.com"
   uv run python src/make_plan.py --config config.t4.yaml --story stories/akrum.yaml
   uv run python src/write_story.py --config config.t4.yaml --story stories/akrum.yaml
   uv run python src/storyboard.py --story stories/akrum.yaml --resplit-shots --target-shot-sec 5.0
   ```
4. После окончания генерации сторож простоя автоматически отключит рантайм через `AUTO_DISCONNECT_IDLE_MIN = 5` минут.

### Режим B (автономно внутри Colab + Google Drive)
Если скопировать весь проект в `MyDrive/quest-story`, можно выполнять **Cell 2B → 3B → 4B** прямо в браузере. В Cell 2B задаётся `STORY_FILE` и опционально `STYLE_FILE` (если оставить `""`, автоматически возьмётся стиль из `stories/*.yaml`).

---

## Ноутбук 2: `colab_keyframes_t4.ipynb` (Stage 1 — Ключевые кадры на T4)

**Зачем нужен:** рисует единого героя, единые декорации локаций и серию ключевых кадров (`frame_01..XX.png`) в едином визуальном стиле на бесплатном T4 (`0 CU`).

### Подготовка перед запуском
1. Загрузите `out/<story>/v{N}/storyboard.json` в `MyDrive/quest-story/<STORY_NAME>/storyboard.json`.
2. В Google Colab откройте вкладку **Secrets** (иконка ключа слева) и добавьте свой токен HuggingFace с именем **`HF_TOKEN`** (предварительно приняв лицензию `black-forest-labs/FLUX.1-Kontext-dev` на HuggingFace).
3. Включите **T4 GPU**.

### Основные настройки в Cell 2

| Переменная | Что делает |
|---|---|
| `STORY_NAME` | Имя папки истории на Google Drive (например, `"swamp_hunter"` или `"akrum"`) |
| `NODE_IDS` | Какие эпизоды рендерить: `["n001"]`, `"main_path"` (главная ветка от старта до финала) или `"all"` |
| `DRAFT_MODE` | `True` = быстро (`448×768`, 16 шагов, ~50 сек/кадр); `False` = финал (`576×1024`, 24 шага) |
| `ONLY_FRAMES` | `[]` = все кадры эпизода; `[6, 8]` = перерендерить **только** кадры 6 и 8 |
| `FRAME_SEED_OVERRIDES` | `{6: 4242, 8: 7777}` — задать другой seed для конкретных кадров при реролле |
| `OVERWRITE_EXISTING` | `False` = пропускает уже готовые PNG (можно безопасно перезапускать); `True` = переписывает |
| `USE_PREV_FRAME_REF` | Держите `False` — кадры рендерятся от чистых эталонов `protagonist.png` + `location.png` без накопления артефактов |

### Порядок ячеек
- **Cell 1:** проверка GPU и RAM.
- **Cell 2:** настройки `STORY_NAME`, `NODE_IDS`, `ONLY_FRAMES` и подключение Google Drive.
- **Cell 3:** установка совместимых версий `diffusers`, `gguf`, `bitsandbytes`, авторизация `HF_TOKEN`.
- **Cell 4A (`Series Bible Anchors`):** 2-фазная генерация `protagonist.png`, NPC и пустых локаций (`FLUX.1-schnell` 4-bit + `VAE fp32`). **Оцените результат 4A глазами** — если герой и декорация попали в нужный стиль, идите дальше! Если хотите перегенерировать якорь, удалите его файл с Drive (или включите `OVERWRITE_EXISTING = True`) и перезапустите 4A.
- **Cell 4B (`Keyframes`):** 2-фазная генерация кадров через `FLUX.1-Kontext-dev` (GGUF Q4_K_M) с автоматическим выбором референсов по `ref_mode`:
  - `hero_in_set` → `protagonist + location_set`;
  - `hero_closeup` → только `protagonist`;
  - `set_only` → только `location_set` (макро-предметы и пейзажи без героя);
  - `hero_with_npc` → `protagonist + npc`.
  Встроена защита от `FP16` переполнений на T4: clamp-хуки + ранний обрыв `NaN` + отложенный однократный дорендер 1–2 сбойных кадров в `bfloat16` в самом конце очереди.
- **Cell 5:** упаковка кадров в `.zip` (опционально).

> **Примечание:** устаревшую ячейку LTX-Video 2B (4D) на T4 не используйте для финального видео — для качественной анимации переходите к Ноутбуку 3 (`Wan 2.2`).

---

## Ноутбук 3: `colab_video_a100.ipynb` (Stage 2 — Видео + чистый апскейл 1080p)

**Зачем нужен:** оживляет одобренные ключевые кадры (`media/<node>/frame_XX.png`) моделью **`Wan 2.2`** сначала в дешёвом низком разрешении с полной физикой/актёркой (`test_low`), а после визуального одобрения апскейлит клипы до **`1080×1920 @ 30fps`** через `RealESRGAN_x4plus_anime_6B` (**100% сохранение движения и сюжета** без повторной генерации).

### Выбор GPU
- **L4 GPU (24 GB VRAM, ~2 CU/ч)** — оптимален для `VIDEO_MODEL = "wan22_5b"` (в 5–6× дешевле A100, нативный `bfloat16`).
- **A100 GPU (40/80 GB VRAM)** — нужен для максимальной модели `VIDEO_MODEL = "wan22_a14b"` или ускоренного рендера целых серий.

### Основные настройки в Cell 2

| Переменная | Значения и смысл |
|---|---|
| `STORY_NAME` | Имя папки истории на Google Drive |
| `NODE_IDS` | `["n001"]` (или `"main_path"` / `"all"`) |
| `VIDEO_MODEL` | `"wan22_5b"` *(по умолчанию, 5B, 24 fps, для L4/A100)*, `"wan22_a14b"` *(27B MoE, 16 fps, для A100)*, `"wan21_14b"` *(14B-480P, 16 fps)* |
| `VIDEO_QUALITY` | `"test_low"` *(384×640, ~3 сек, 25 шагов — быстрая настройка движения)*, `"standard"` *(480×800, ~5 сек, 40 шагов — продакшн)*, `"high_720p"` *(704×1216)* |
| `ONLY_FRAMES` | `[1, 4, 5, 7]` для быстрого теста 4 разных планов; `[]` для всех кадров эпизода |
| `MOTION_OVERRIDES` | `{1: "кастомный промпт движения..."}` — точечная правка движения отдельных кадров |
| `FRAME_SEED_OVERRIDES` | `{4: 9999}` — смена seed для отдельного кадра |
| `AUTO_DISCONNECT` | `False` при интерактивной настройке; `True` при пакетном рендере (автоотключение в Cell 7) |

### Порядок ячеек
1. **Cell 1 → 2 → 3 → 4:** проверка GPU, настройки + Drive, установка `diffusers` + `spandrel`, проверка наличия `frame_XX.png`.
2. **Cell 5A:** генерация сырых видеоклипов в `media/<node>/i2v_raw/<model>_<quality>/frame_XX.mp4`.
3. **Cell 5B:** встроенная **HTML5-галерея** — смотрите все отрендеренные клипы прямо в браузере рядом друг с другом.
4. **Cell 6 (Апскейл 1080×1920):** когда движение в 5B устраивает — запустите Cell 6. Она прогоняет одобренные клипы через `spandrel` + `RealESRGAN_x4plus_anime_6B` (`×4` суперсэмплинг → точный кроп без искажений → `1080×1920 @ 30fps`, H.264 CRF 16) и сохраняет результат в `media/<node>/frame_XX.mp4`.
5. **Cell 7:** собирает архив `media_<node>_1080p.zip` на Google Drive (или `test_<node>_*.zip`, если Cell 6 не запускалась) и опционально отключает рантайм.

---

## Частые проблемы и решения

| Проблема | Причина и решение |
|---|---|
| `ImportError: cannot import name 'EgressLimitError'` в Colab | Вы импортировали `huggingface_hub` до выполнения Cell 3 (`pip install -U`). Сделайте **Runtime → Restart session** и запускайте ячейки строго по порядку `1 → 2 → 3 → ...`. |
| Чёрные кадры на T4 в Cell 4B | Переполнение `FP16`. В актуальной версии `colab_keyframes_t4.ipynb` это решается автоматически: clamp-хуки + отложенный перерендер 1–2 кадров в `bfloat16`. Убедитесь, что у вас свежая версия ноутбука из GitHub. |
| `story.json` в `akrum/v5` содержит киберпанк вместо пустыни | Версия `v5` была сгенерирована под старый стиль. Либо пересоберите раскадровку для `v4` (`--version v4`), либо сгенерируйте новую версию `v6` (`make_plan.py` → `write_story.py`) с новым `style_file`. |
| `OLLAMA_HOST` не подхватывается | Убедитесь, что в текущем терминале выполнена команда `export OLLAMA_HOST="https://..."` и вы используете свежий `src/llm.py`. |
| После апскейла в `make_video.py` не найдены клипы | Распакуйте `media_<node>_1080p.zip` так, чтобы файлы лежали строго по пути `out/<story>/v{N}/media/<node>/frame_01.mp4` (или укажите `--media-dir`). |
