<div align="center">

# Qwen3-4B Desktop Chat

**Локальный ИИ-чат для Qwen3-4B: быстрый llama.cpp (GGUF), автоподстройка под любую видеокарту, работа без интернета.**

[![Windows / Linux](https://img.shields.io/badge/Windows%20%2F%20Linux-0078D4?logo=windows&logoColor=white)](#быстрый-старт-в-1-клик-windows)
[![llama.cpp + Transformers](https://img.shields.io/badge/llama.cpp%20%2B%20Transformers-4B5563)](#что-умеет-приложение)
[![CUDA / Vulkan / CPU](https://img.shields.io/badge/CUDA%20%2F%20Vulkan%20%2F%20CPU-76B900?logo=nvidia&logoColor=white)](#автоадаптация-под-видеокарты)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

<img src="docs/preview.png" alt="Интерфейс Qwen3-4B Desktop Chat: проекты, подсветка кода, поиск в сети и индикатор VRAM" width="960">

</div>

<details>
<summary><b>English</b></summary>

### Overview

Qwen3-4B Desktop Chat is a local desktop chat app for **Qwen3-4B-Instruct-2507**. It runs fully offline on your own PC and opens in a browser app window. Two engines are available: fast **llama.cpp (GGUF)** and **Hugging Face Transformers**. On startup the app detects your hardware (NVIDIA CUDA, AMD/Intel Vulkan, or CPU only), picks GPU layers, context size and precision, and falls back to GPU+CPU or CPU instead of crashing when memory runs out. A live VRAM indicator warns you when video memory is almost full.

Also included: built-in **GGUF Model Manager** (curated catalog + any Hugging Face `.gguf` URL with live progress bar), **Vision mode** (`Qwen2.5-VL-3B` with `--mmproj` for screenshots and photos), **1-click GitHub Auto-Updater** (preserves your chats, projects and models), web search without API keys, projects with a knowledge base, offline code highlighting with HTML/SVG/Mermaid preview, text-to-speech for answers, voice input, 17 built-in skills, and reading of DOCX, XLSX, PPTX, PDF, ZIP, CSV, code and image files.

### Quick Start (Windows)

1. Download the repository (**Code → Download ZIP**, then unzip) or run `git clone https://github.com/spirinda555-ctrl/qwen3-desktop-chat.git`.
2. Run **`setup.bat`**. It detects your GPU, downloads the matching `llama-server` build (CUDA / Vulkan / CPU), downloads `Qwen3-4B-Instruct-2507-Q4_K_M.gguf` into `models/`, creates `.venv` and adds a desktop shortcut. Python 3.11+ is required.
3. Start the app from the **Qwen3-4B Chat** shortcut or with `run-chat-app.bat`.

Manual start:

```bash
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
python qwen_app.py
```

</details>

Локальное десктопное приложение чата для **Qwen3-4B-Instruct-2507** на Windows (и Linux) — полностью автономное, с поддержкой сверхбыстрого движка **llama.cpp (GGUF)** и **Hugging Face Transformers**, автоадаптацией под любую видеокарту или CPU, веб-поиском, проектами, подсветкой кода и озвучкой ответов.

## Что умеет приложение

- **Два движка на выбор:**
  - **llama.cpp (GGUF)** — быстрый старт за 2–4 секунды и генерация 35–60+ ток/с на современных GPU (NVIDIA CUDA, AMD/Intel Vulkan) или CPU.
  - **Transformers (HF)** — поддержка папок Hugging Face с автоматическим подбором точности (4-bit NF4 / 8-bit / bf16 / fp16 / CPU).
- **Автоадаптация под железо ПК:**
  - Автоматически определяет видеокарту (NVIDIA / AMD / Intel / CPU), объём VRAM, RAM и потоки CPU.
  - Подбирает оптимальные параметры запуска (`-ngl`, `--ctx-size`, `flash-attn`, `bf16/fp16`) и автоматически снижает нагрузку (фолбэк на GPU+CPU или CPU) при нехватке памяти.
  - **Мониторинг и защита от переполнения VRAM:** индикатор занятой видеопамяти в реальном времени (подсветка при ≥80% и ≥90%) и предупреждение при ≥85% с выбором: *«Продолжить»*, *«Экономный режим (GPU+CPU)»* или *«Выгрузить модель»*.
- **Поиск в сети (без API-ключей):** кнопка *«Поиск в сети»* рядом с полем ввода подтягивает свежие результаты из интернета и добавляет кликабельные ссылки на источники.
- **Проекты с базой знаний:** папки проектов со своими системными правилами и прикреплёнными документами (автоматический BM25-поиск по релевантным фрагментам).
- **Подсветка кода и живое превью:** офлайн-подсветка синтаксиса (Python, JS/TS, HTML, CSS, JSON, Bash/PowerShell, C/C++, SQL) и кнопка **«Превью»** для `html`, `svg` и `mermaid` диаграмм прямо в окне чата.
- **Озвучка ответов (TTS) и голосовой ввод:** кнопка *«Прослушать»* через встроенный синтез речи браузера/Windows (0 МБ VRAM).
- **Менеджер GGUF-моделей прямо в приложении:** кнопка **«Модели»** в шапке — проверенный каталог (Qwen3-4B, Qwen2.5-VL-3B Vision, Qwen3-8B, DeepSeek-R1-7B) или любая прямая ссылка `.gguf` с Hugging Face, живой прогресс-бар, отмена и удаление.
- **Зрение (Vision — скриншоты и фото):** автоматическая связка Vision-моделей с `mmproj*.gguf` в `llama-server`, миниатюры картинок в чате и распознавание скриншотов, конспектов и текста на изображениях.
- **Автообновление с GitHub в 1 клик:** кнопка *«Проверить обновления»* в Настройках — сверяет версию с GitHub Releases и обновляет только файлы кода (с резервной копией `.bak`), не трогая чаты, проекты и модели.
- **17 встроенных навыков** с автоподбором и закреплением, умное чтение файлов (DOCX, XLSX, PPTX, PDF, ZIP, CSV, код, изображения), 3 режима генерации, системный трей и горячая клавиша `Ctrl+Alt+Q`.

## Автоадаптация под видеокарты

| Оборудование | Движок `llama.cpp` (GGUF) | Движок `transformers` |
|---|---|---|
| NVIDIA / AMD ≥ 12 ГБ VRAM | `-ngl 99`, `ctx 16384`, Flash-Attn | 8-bit / bf16 (cc ≥ 8.0) или fp16 |
| GPU 8–11 ГБ VRAM | `-ngl 99`, `ctx 12288`, Flash-Attn | 4-bit NF4 (bf16 / fp16) |
| GPU 6–7 ГБ VRAM (напр. RTX 4050) | `-ngl 99`, `ctx 8192`, Flash-Attn | 4-bit NF4 (bf16 / fp16) |
| GPU 4–5 ГБ VRAM (напр. GTX 1650) | `-ngl 28` (гибрид GPU+CPU), `ctx 4096` | 4-bit NF4 `fp16` |
| < 4 ГБ VRAM или только CPU | `-ngl 0`, `ctx 4096`, многопоточный CPU | CPU `float32` (без `bitsandbytes`) |

## Быстрый старт в 1 клик (Windows)

1. Скачайте репозиторий (кнопка **Code → Download ZIP** и распакуйте, либо `git clone`).
2. Запустите **`setup.bat`**.
   Установщик сам определит вашу видеокарту (NVIDIA → CUDA, AMD/Intel → Vulkan, без GPU → CPU), скачает нужную сборку `llama-server`, загрузит модель `Qwen3-4B-Instruct-2507-Q4_K_M.gguf` в `models/`, настроит `.venv` и создаст ярлык на Рабочем столе.
3. Запустите приложение через ярлык **Qwen3-4B Chat** или `run-chat-app.bat`.

## Ручной запуск

```bash
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
python qwen_app.py
```

Переменные окружения (опционально):
- `QWEN_PORT` — порт локального сервера (по умолчанию `7860`, `llama-server` использует `PORT + 1`).
- `QWEN_MODELS_DIR` — дополнительная папка с `.gguf` файлами или HF-моделями.
- `QWEN_LLAMA_SERVER` — явный путь к бинарнику `llama-server`.

## Структура проекта

```text
qwen_app.py          # Локальный HTTP/SSE-сервер, движки llama.cpp и transformers, автоадаптация железа, веб-поиск, проекты
qwen_ui.html         # Веб-интерфейс (без внешних CDN): подсветка кода, превью HTML/SVG/Mermaid, TTS, мониторинг VRAM
setup.bat            # Установщик в 1 клик с автоопределением GPU (CUDA / Vulkan / CPU)
run-chat-app.bat     # Быстрый запуск приложения
launch_qwen_app.vbs  # Тихий запуск без консольного окна
skills/              # 17 встроенных навыков (Markdown с триггерами)
docs/preview.png     # Скриншот интерфейса
models/              # Локальные модели (.gguf и/или HF-папки, не хранятся в git)
llama-bin/           # Бинарник llama-server (не хранится в git)
```

## Лицензия

MIT — см. [LICENSE](LICENSE).
