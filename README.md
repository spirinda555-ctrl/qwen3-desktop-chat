**English** | [Русский](README.ru.md)

<div align="center">

# Qwen3 Desktop Chat

**A lightweight local AI chat for your PC. Runs Qwen3 and other GGUF models offline, with no Docker and no API keys.**

[![v1.4.0](https://img.shields.io/badge/release-v1.4.0-blue.svg)](https://github.com/spirinda555-ctrl/qwen3-desktop-chat/releases/tag/v1.4.0)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/downloads/)
![Windows | Linux | macOS](https://img.shields.io/badge/platform-Windows%20%7C%20Linux%20%7C%20macOS-0078D4.svg)
[![CUDA / Metal / Vulkan / CPU](https://img.shields.io/badge/CUDA%20%2F%20Metal%20%2F%20Vulkan%20%2F%20CPU-76B900?logo=nvidia&logoColor=white)](#hardware-adaptation)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

<img src="docs/demo.gif" alt="Qwen3 Desktop Chat streaming code, previewing HTML, showing VRAM usage and opening the model manager" width="960">

</div>

Qwen3 Desktop Chat puts a fast **llama.cpp (GGUF)** engine, document search, web search, image understanding and offline speech into one simple app. The application download is under 1 MB; the AI engine and models are downloaded during setup. It automatically configures itself for NVIDIA, AMD and Intel GPUs, or runs on the CPU.

## Comparison

| Feature | Qwen3 Desktop Chat | LM Studio | Ollama + Open WebUI |
|---|---|---|---|
| Initial app download | **< 1 MB** (app only) | Larger desktop installer | Two separate applications |
| Docker | **Not required** | Not required | Commonly used for Open WebUI; native installs also exist |
| Built-in web search | **Yes**, no API key | Available through integrations | Yes, requires configuration |
| Projects with document RAG | **Yes**, built-in BM25 search | Document chat | Knowledge collections |
| Automatic GPU setup and VRAM warnings | **Yes**, with fallback to GPU+CPU or CPU | Automatic GPU offloading | Ollama detects GPUs |
| OpenAI-compatible API | **Yes**, built in | Yes | Yes, through Ollama |
| Offline Piper speech | **Yes**, Russian and English on CPU | Available through extensions | Available through TTS configuration |
| Vision | **Yes**, Qwen2.5-VL with automatic mmproj pairing | Yes, with vision models | Yes, with vision models |

## Quick start (Linux / macOS)

Supports Linux (x86_64 and arm64) and macOS (Apple Silicon with Metal; Intel Macs can use Homebrew). **Python 3.11+ is required.**

Download and extract **[qwen3-desktop-chat-v1.4.0.zip](https://github.com/spirinda555-ctrl/qwen3-desktop-chat/releases/download/v1.4.0/qwen3-desktop-chat-v1.4.0.zip)**, or clone the repository:

~~~bash
git clone https://github.com/spirinda555-ctrl/qwen3-desktop-chat.git
cd qwen3-desktop-chat
./setup.sh && ./run.sh
~~~

Setup creates a virtual environment, installs the dependencies, downloads a llama.cpp build for NVIDIA CUDA, Apple Metal, Vulkan or CPU, and downloads the default model (about 2.5 GB). If the extracted scripts are not executable, run chmod +x setup.sh run.sh first.

- ./setup.sh --detect-only — show the detected platform and acceleration.
- ./setup.sh --with-transformers — also install PyTorch and Transformers.
- QWEN_BACKEND=cpu ./setup.sh — force a Linux backend (cpu, cuda or vulkan).
- ./run.sh --no-browser — start without opening a browser.
- On macOS, if the prebuilt engine cannot be installed, run brew install llama.cpp and repeat setup.
- On Linux, an optional tray is available with QWEN_TRAY=1 if pystray is installed and a graphical session is running.

## Quick start (Windows)

**Python 3.11+ is required.** During Python installation, enable **Add Python to PATH**.

### Option 1: Windows installer

1. Download **[qwen3-desktop-chat-setup-v1.4.0.exe](https://github.com/spirinda555-ctrl/qwen3-desktop-chat/releases/download/v1.4.0/qwen3-desktop-chat-setup-v1.4.0.exe)**.
2. Run it. The app installs for the current user into %LOCALAPPDATA%\Qwen3-Desktop-Chat and does not require administrator rights.
3. Leave **Run initial setup now** checked on the last page. Setup detects your GPU, downloads the matching llama.cpp build and downloads Qwen3-4B-Instruct-2507-Q4_K_M.gguf (about 2.5 GB).
4. Launch **Qwen3-4B Chat** from the desktop or Start menu.

The installer is not code-signed, so Windows SmartScreen may show a warning.

### Option 2: ZIP archive

1. Download and extract **[qwen3-desktop-chat-v1.4.0.zip](https://github.com/spirinda555-ctrl/qwen3-desktop-chat/releases/download/v1.4.0/qwen3-desktop-chat-v1.4.0.zip)**.
2. Run **setup.bat**.
3. Launch the app from the **Qwen3-4B Chat** shortcut or **run-chat-app.bat**.

### Manual start (Windows / Linux / macOS)

Place a GGUF model in models/ and install llama-server in llama-bin/ or add it to PATH.

~~~bash
git clone https://github.com/spirinda555-ctrl/qwen3-desktop-chat.git
cd qwen3-desktop-chat
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
python qwen_app.py
~~~

On Linux and macOS, use .venv/bin/pip and .venv/bin/python. PyTorch and Transformers are only needed for the optional Transformers engine; setup.bat installs Pillow and faster-whisper for the default GGUF engine.

## Features

- **Search all chats:** press **Ctrl+K** (**⌘K** on macOS) to search chat titles and messages across all conversations and projects. Use the arrow keys and **Enter** to jump to the matching message.

- **Two engines:** fast llama.cpp for GGUF models and optional Hugging Face Transformers with automatic precision selection (4-bit NF4, 8-bit, bf16, fp16 or CPU).
- **Automatic hardware setup:** detects the GPU, VRAM, RAM and CPU, selects GPU layers and context size, and falls back to a hybrid GPU+CPU mode or CPU if memory is insufficient. A live VRAM indicator warns when video memory is running low.
- **GGUF model manager:** download models from a curated list or any direct Hugging Face .gguf URL, with progress, cancellation and deletion.
- **Vision:** reads screenshots, notes and photos with Qwen2.5-VL-3B and its mmproj file.
- **Web search:** optional search without an API key, with clickable sources.
- **Projects and files:** attach documents to projects and retrieve relevant passages with BM25. Supports DOCX, XLSX, PPTX, PDF, ZIP, CSV, code and images.
- **Code highlighting and preview:** offline syntax highlighting and live previews for HTML, SVG and Mermaid.
- **Offline speech:** Piper reads answers in Russian or English, detects the language automatically and uses no VRAM. The engine and each voice (about 63 MB) are downloaded on first use. If Piper is unavailable, the app falls back to browser speech.
- **English and Russian interface:** switch instantly with the **EN / RU** buttons in the header or in Settings. The initial language follows your browser language.
- **Offline voice input:** faster-whisper (base, int8) recognizes Russian and English on the CPU and uses no VRAM. setup.bat installs faster-whisper; the model (about 148 MB) is downloaded to models/stt/ on first use. If faster-whisper is unavailable, voice input falls back to browser speech recognition.
- **Generation settings:** set a custom system prompt and adjust the temperature from 0.0 to 1.5, or reset it to the default. Works with both engines.
- **Markdown export:** save a conversation with its date, model, questions and answers as a .md file.
- **OpenAI-compatible API:** connect VS Code, Obsidian and other local clients.
- **One-click updates:** checks GitHub Releases and updates the app while preserving chats, projects and models.
- **25 built-in skills**, plus a system tray and the **Ctrl+Alt+Q** hotkey on Windows.

## Skills

Open **Skills** in the header to enable, disable, pin or edit a skill. With automatic selection enabled, the app chooses up to two matching skills for each message. Pinned skills apply to every message. The skills used appear below each answer.

Version 1.4.0 adds eight skills:

| Skill | Purpose |
|---|---|
| [frontend-design](skills/frontend-design.md) | Distinctive website and interface design |
| [security-guidance](skills/security-guidance.md) | Defensive security review and detection of leaked secrets |
| [superpowers](skills/superpowers.md) | Planning, test-driven development, debugging and verification |
| [context7-docs](skills/context7-docs.md) | Answers based on official documentation; enable **Web search** to retrieve current sources |
| [playwright-qa](skills/playwright-qa.md) | Writing automated browser tests with Playwright |
| [scrolltide-ai-studio](skills/scrolltide-ai-studio.md) | Scroll-driven websites, pinned scenes and parallax |
| [visualize](skills/visualize.md) | Interactive HTML, SVG and Canvas visualizations |
| [shorts-studio](skills/shorts-studio.md) | Vertical videos: captions, 3D cartoons, Minecraft scripts and Minecraft stories |

Skills are instructions for the local model. They do not install the corresponding external tools or give the model permission to run code. To add your own skill, click **+ New skill**, or copy an existing Markdown file in the skills/ directory, give it a unique name and edit its front matter and instructions. Keep instructions under 1600 characters so the model receives the complete skill.

## OpenAI-compatible API

Base URL: **http://127.0.0.1:7860/v1**

- GET /v1/models lists available local models.
- POST /v1/chat/completions supports streaming, temperature, max_tokens and image_url content for vision models.
- In **Continue**, use the OpenAI provider and set apiBase. In **Cline**, choose **OpenAI Compatible**. In **Obsidian**, use a plugin that supports an OpenAI-compatible provider.
- No API key is required. If a client asks for one, enter local. The server listens only on 127.0.0.1.

~~~bash
curl http://127.0.0.1:7860/v1/chat/completions -H "Content-Type: application/json" -d "{\"model\":\"gguf-qwen3-4b\",\"messages\":[{\"role\":\"user\",\"content\":\"Hello!\"}],\"stream\":true}"
~~~

## Benchmark

| Hardware | Model | Result |
|---|---|---|
| NVIDIA GeForce RTX 4050 Laptop, 6 GB VRAM | Qwen3-4B-Instruct-2507 Q4_K_M (GGUF, llama.cpp CUDA) | **About 53 tokens/s** |

Actual speed depends on context length, drivers and hardware.

## Hardware adaptation

| Hardware | llama.cpp (GGUF) | Transformers |
|---|---|---|
| NVIDIA / AMD, ≥ 12 GB VRAM | -ngl 99, context 16384, Flash Attention | 8-bit / bf16 (compute capability ≥ 8.0) or fp16 |
| GPU, 8–11 GB VRAM | -ngl 99, context 12288, Flash Attention | 4-bit NF4 (bf16 / fp16) |
| GPU, 6–7 GB VRAM (e.g. RTX 4050) | -ngl 99, context 8192, Flash Attention | 4-bit NF4 (bf16 / fp16) |
| GPU, 4–5 GB VRAM (e.g. GTX 1650) | -ngl 28 (hybrid GPU+CPU), context 4096 | 4-bit NF4 fp16 |
| Apple Silicon (Metal) | -ngl 99 with 6 GB RAM or more; context depends on unified memory | CPU float32 |
| < 4 GB VRAM or CPU only | -ngl 0, context 4096, multithreaded CPU | CPU float32 |

## Environment variables

- QWEN_STT_MODEL — offline speech recognition model: base (default) or tiny.
- QWEN_PORT — local server port (default 7860; llama-server uses the next port).
- QWEN_MODELS_DIR — additional folder containing GGUF files or Hugging Face models.
- QWEN_LLAMA_SERVER — explicit path to the llama-server binary.

## Building the Windows installer

~~~bash
python installer/build.py
~~~

Requires NSIS (makensis). The script creates both the installer and the ZIP archive in the installer output directory.

## Changelog

### v1.4.0

- Added eight built-in skills for design, security review, planned development, documentation lookup, browser testing, visualizations and short videos, bringing the total to 25.
- Added English and Russian names and descriptions for all new skills.

### v1.3.0

- Added Linux and macOS support and search across all chats.

## License

[MIT](LICENSE). Downloaded models and voices are subject to their own licenses.
