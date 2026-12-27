[English](README.md) | **Русский**

<div align="center">

# Qwen3 Desktop Chat

**Лёгкий локальный ИИ-чат для вашего ПК. Запускает Qwen3 и другие GGUF-модели без интернета, Docker и API-ключей.**

[![v1.3.0](https://img.shields.io/badge/release-v1.3.0-blue.svg)](https://github.com/spirinda555-ctrl/qwen3-desktop-chat/releases/tag/v1.3.0)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/downloads/)
![Windows | Linux | macOS](https://img.shields.io/badge/platform-Windows%20%7C%20Linux%20%7C%20macOS-0078D4.svg)
[![CUDA / Metal / Vulkan / CPU](https://img.shields.io/badge/CUDA%20%2F%20Metal%20%2F%20Vulkan%20%2F%20CPU-76B900?logo=nvidia&logoColor=white)](#автоадаптация-под-железо)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

<img src="docs/demo.gif" alt="Qwen3 Desktop Chat: потоковая генерация кода, превью HTML, индикатор VRAM и менеджер моделей" width="960">

</div>

Qwen3 Desktop Chat объединяет в одном простом приложении быстрый движок **llama.cpp (GGUF)**, поиск по документам, веб-поиск, распознавание изображений и офлайн-озвучку. Загрузка приложения весит меньше 1 МБ; движок и модели скачиваются при первоначальной настройке. Приложение само настраивается под видеокарты NVIDIA, AMD и Intel или работает на процессоре.

## Сравнение

| Возможность | Qwen3 Desktop Chat | LM Studio | Ollama + Open WebUI |
|---|---|---|---|
| Начальная загрузка приложения | **< 1 МБ** (только приложение) | Более крупный установщик | Два отдельных приложения |
| Docker | **Не нужен** | Не нужен | Часто используется для Open WebUI; возможна и установка без него |
| Встроенный веб-поиск | **Да**, без API-ключа | Доступен через интеграции | Да, требует настройки |
| Проекты с поиском по документам (RAG) | **Да**, встроенный поиск BM25 | Чат с документами | Коллекции знаний |
| Автонастройка GPU и предупреждения о VRAM | **Да**, с переходом на GPU+CPU или CPU | Автоматическая выгрузка на GPU | Ollama определяет видеокарты |
| OpenAI-совместимый API | **Да**, встроен | Да | Да, через Ollama |
| Офлайн-озвучка Piper | **Да**, русский и английский на CPU | Доступна через расширения | Доступна после настройки TTS |
| Распознавание изображений | **Да**, Qwen2.5-VL с автоматическим подключением mmproj | Да, с моделями Vision | Да, с моделями Vision |

## Быстрый старт (Linux / macOS)

Поддерживаются Linux (x86_64 и arm64) и macOS (Apple Silicon с Metal; на Intel Mac можно использовать Homebrew). **Требуется Python 3.11+.**

Скачайте и распакуйте **[qwen3-desktop-chat-v1.3.0.zip](https://github.com/spirinda555-ctrl/qwen3-desktop-chat/releases/download/v1.3.0/qwen3-desktop-chat-v1.3.0.zip)** или клонируйте репозиторий:

~~~bash
git clone https://github.com/spirinda555-ctrl/qwen3-desktop-chat.git
cd qwen3-desktop-chat
./setup.sh && ./run.sh
~~~

Скрипт создаёт виртуальное окружение, устанавливает зависимости, скачивает сборку llama.cpp для NVIDIA CUDA, Apple Metal, Vulkan или CPU и загружает модель по умолчанию (около 2,5 ГБ). Если после распаковки скрипты не запускаются, выполните chmod +x setup.sh run.sh.

- ./setup.sh --detect-only — показать определённую платформу и тип ускорения.
- ./setup.sh --with-transformers — дополнительно установить PyTorch и Transformers.
- QWEN_BACKEND=cpu ./setup.sh — выбрать сборку для Linux вручную (cpu, cuda или vulkan).
- ./run.sh --no-browser — запустить без открытия браузера.
- На macOS, если готовую сборку установить не удалось, выполните brew install llama.cpp и повторите установку.
- В Linux можно включить дополнительный значок в трее через QWEN_TRAY=1, если установлен pystray и запущена графическая сессия.

## Быстрый старт (Windows)

**Требуется Python 3.11+.** При установке Python отметьте **Add Python to PATH**.

### Вариант 1: установщик для Windows

1. Скачайте **[qwen3-desktop-chat-setup-v1.3.0.exe](https://github.com/spirinda555-ctrl/qwen3-desktop-chat/releases/download/v1.3.0/qwen3-desktop-chat-setup-v1.3.0.exe)**.
2. Запустите его. Приложение установится для текущего пользователя в %LOCALAPPDATA%\Qwen3-Desktop-Chat без прав администратора.
3. На последней странице оставьте отмеченным **Run initial setup now**. Программа настройки определит видеокарту, скачает подходящую сборку llama.cpp и загрузит Qwen3-4B-Instruct-2507-Q4_K_M.gguf (около 2,5 ГБ).
4. Запустите **Qwen3-4B Chat** с рабочего стола или из меню «Пуск».

Установщик не подписан цифровой подписью, поэтому Windows SmartScreen может показать предупреждение.

### Вариант 2: ZIP-архив

1. Скачайте и распакуйте **[qwen3-desktop-chat-v1.3.0.zip](https://github.com/spirinda555-ctrl/qwen3-desktop-chat/releases/download/v1.3.0/qwen3-desktop-chat-v1.3.0.zip)**.
2. Запустите **setup.bat**.
3. Запустите приложение через ярлык **Qwen3-4B Chat** или файл **run-chat-app.bat**.

### Ручной запуск (Windows / Linux / macOS)

Поместите модель GGUF в models/ и установите llama-server в llama-bin/ или добавьте его в PATH.

~~~bash
git clone https://github.com/spirinda555-ctrl/qwen3-desktop-chat.git
cd qwen3-desktop-chat
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
python qwen_app.py
~~~

В Linux и macOS используйте .venv/bin/pip и .venv/bin/python. PyTorch и Transformers нужны только для дополнительного движка Transformers; для основного движка GGUF setup.bat устанавливает Pillow и faster-whisper.

## Возможности

- **Поиск по всем чатам:** нажмите **Ctrl+K** (**⌘K** на macOS), чтобы искать по названиям и сообщениям всех чатов и проектов. Выберите результат стрелками и нажмите **Enter**, чтобы перейти к найденному сообщению.

- **Два движка:** быстрый llama.cpp для моделей GGUF и дополнительный Hugging Face Transformers с автоматическим выбором точности (4-bit NF4, 8-bit, bf16, fp16 или CPU).
- **Автонастройка под железо:** определяет видеокарту, VRAM, RAM и процессор, выбирает число слоёв на GPU и размер контекста, а при нехватке памяти переключается на гибридный режим GPU+CPU или CPU. Индикатор VRAM в реальном времени предупреждает о нехватке видеопамяти.
- **Менеджер GGUF-моделей:** загрузка моделей из готового списка или по любой прямой ссылке на .gguf с Hugging Face, с индикатором прогресса, отменой и удалением.
- **Распознавание изображений:** чтение скриншотов, конспектов и фотографий с помощью Qwen2.5-VL-3B и файла mmproj.
- **Веб-поиск:** поиск по желанию пользователя без API-ключа, с кликабельными ссылками на источники.
- **Проекты и файлы:** прикрепляйте документы к проектам и находите нужные фрагменты с помощью BM25. Поддерживаются DOCX, XLSX, PPTX, PDF, ZIP, CSV, код и изображения.
- **Подсветка и превью кода:** офлайн-подсветка синтаксиса и живое превью HTML, SVG и Mermaid.
- **Офлайн-озвучка:** Piper читает ответы на русском или английском, автоматически определяет язык и не использует VRAM. Движок и каждый голос (около 63 МБ) скачиваются при первом использовании. Если Piper недоступен, приложение использует синтез речи браузера.
- **Интерфейс на русском и английском:** мгновенное переключение кнопками **EN / RU** в шапке или в настройках. При первом запуске язык выбирается по языку браузера.
- **Офлайн-распознавание голоса:** faster-whisper (base, int8) распознаёт русскую и английскую речь на CPU и не использует VRAM. setup.bat устанавливает faster-whisper; модель (около 148 МБ) скачивается в models/stt/ при первом использовании. Если faster-whisper недоступен, используется распознавание речи браузера.
- **Параметры генерации:** собственный системный промпт и ползунок температуры от 0.0 до 1.5 со сбросом к значению по умолчанию. Работает с обоими движками.
- **Экспорт в Markdown:** сохранение диалога в файл .md с датой, моделью, вопросами и ответами.
- **OpenAI-совместимый API:** подключение VS Code, Obsidian и других локальных клиентов.
- **Обновление в один клик:** проверка GitHub Releases и обновление приложения с сохранением чатов, проектов и моделей.
- **17 встроенных навыков**, системный трей и горячая клавиша **Ctrl+Alt+Q**.

## OpenAI-совместимый API

Base URL: **http://127.0.0.1:7860/v1**

- GET /v1/models возвращает список доступных локальных моделей.
- POST /v1/chat/completions поддерживает потоковую генерацию, temperature, max_tokens и изображения image_url для моделей Vision.
- В **Continue** выберите провайдер OpenAI и укажите apiBase. В **Cline** выберите **OpenAI Compatible**. В **Obsidian** используйте плагин с поддержкой OpenAI-совместимого провайдера.
- API-ключ не нужен. Если клиент его запрашивает, введите local. Сервер принимает подключения только на 127.0.0.1.

~~~bash
curl http://127.0.0.1:7860/v1/chat/completions -H "Content-Type: application/json" -d "{\"model\":\"gguf-qwen3-4b\",\"messages\":[{\"role\":\"user\",\"content\":\"Hello!\"}],\"stream\":true}"
~~~

## Производительность

| Оборудование | Модель | Результат |
|---|---|---|
| NVIDIA GeForce RTX 4050 Laptop, 6 ГБ VRAM | Qwen3-4B-Instruct-2507 Q4_K_M (GGUF, llama.cpp CUDA) | **Около 53 токенов/с** |

Фактическая скорость зависит от длины контекста, драйверов и оборудования.

## Автоадаптация под железо

| Оборудование | llama.cpp (GGUF) | Transformers |
|---|---|---|
| NVIDIA / AMD, ≥ 12 ГБ VRAM | -ngl 99, контекст 16384, Flash Attention | 8-bit / bf16 (compute capability ≥ 8.0) или fp16 |
| GPU, 8–11 ГБ VRAM | -ngl 99, контекст 12288, Flash Attention | 4-bit NF4 (bf16 / fp16) |
| GPU, 6–7 ГБ VRAM (например, RTX 4050) | -ngl 99, контекст 8192, Flash Attention | 4-bit NF4 (bf16 / fp16) |
| GPU, 4–5 ГБ VRAM (например, GTX 1650) | -ngl 28 (гибрид GPU+CPU), контекст 4096 | 4-bit NF4 fp16 |
| Apple Silicon (Metal) | -ngl 99 при 6 ГБ RAM и более; контекст зависит от объёма объединённой памяти | CPU float32 |
| < 4 ГБ VRAM или только CPU | -ngl 0, контекст 4096, многопоточный CPU | CPU float32 |

## Переменные окружения

- QWEN_STT_MODEL — модель офлайн-распознавания речи: base (по умолчанию) или tiny.
- QWEN_PORT — порт локального сервера (по умолчанию 7860; llama-server использует следующий порт).
- QWEN_MODELS_DIR — дополнительная папка с файлами GGUF или моделями Hugging Face.
- QWEN_LLAMA_SERVER — явный путь к исполняемому файлу llama-server.

## Сборка установщика для Windows

~~~bash
python installer/build.py
~~~

Требуется NSIS (makensis). Скрипт создаёт установщик и ZIP-архив в выходной папке сборки.

## Лицензия

[MIT](LICENSE). На скачиваемые модели и голоса распространяются их собственные лицензии.
