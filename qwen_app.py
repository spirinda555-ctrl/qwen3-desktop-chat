# -*- coding: utf-8 -*-
"""Локальное десктопное приложение чата для Qwen3-4B-Instruct-2507.

Только стандартная библиотека + torch / transformers / bitsandbytes.
Запуск: pythonw.exe qwen_app.py   (или launch_qwen_app.vbs)
Флаги: --no-browser  — не открывать окно браузера (для тестов)
       --port N      — другой порт (по умолчанию 7860, либо переменная QWEN_PORT)
"""
import os

os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")

import sys
import json
import time
import uuid
import threading
import traceback
import subprocess
import webbrowser
import urllib.request
import urllib.error
import shutil
import platform
import signal
import atexit
import html as _html
import re
from datetime import datetime
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, quote_plus, parse_qs, unquote

APP_VERSION = "1.4.0"
GITHUB_REPO = "spirinda555-ctrl/qwen3-desktop-chat"
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
HERETIC_MODEL_PATH = os.path.join(BASE_DIR, "models", "Qwen3-4B-Instruct-2507-heretic")


def _is_model_dir(path):
    return bool(path) and os.path.isdir(path) and os.path.isfile(os.path.join(path, "config.json"))


def _models_dir_env():
    return (os.environ.get("QWEN_MODELS_DIR") or "").strip().strip('"')


def clean_model_path():
    """Чистая Qwen3-4B-Instruct-2507.

    Порядок поиска: QWEN_MODEL_PATH, ./models/Qwen3-4B-Instruct-2507, ./model-src,
    QWEN_MODELS_DIR/Qwen3-4B-Instruct-2507, сама папка QWEN_MODELS_DIR.
    Все пути относительные или задаются переменными окружения.
    """
    env = (os.environ.get("QWEN_MODEL_PATH") or "").strip().strip('"')
    candidates = []
    if env:
        candidates.append(env)
    # Копия рядом с приложением (./models) проверяется первой: model-src может быть ссылкой на медленный внешний диск
    candidates.append(os.path.join(BASE_DIR, "models", "Qwen3-4B-Instruct-2507"))
    candidates.append(os.path.join(BASE_DIR, "model-src"))
    extra = _models_dir_env()
    if extra:
        candidates.append(os.path.join(extra, "Qwen3-4B-Instruct-2507"))
        candidates.append(extra)
    for c in candidates:
        if _is_model_dir(c):
            return os.path.abspath(c)
    # Ничего не найдено: возвращаем ожидаемый путь, чтобы сообщение об ошибке было понятным
    return os.path.abspath(env or candidates[1])


def _no_window_flags():
    return getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0


def find_llama_server():
    """Находит бинарник llama-server(.exe) рядом с приложением или в PATH."""
    env = (os.environ.get("QWEN_LLAMA_SERVER") or "").strip().strip('"')
    exe = "llama-server.exe" if os.name == "nt" else "llama-server"
    candidates = []
    if env:
        expanded = os.path.expanduser(env)
        candidates.append(expanded)
        found_env = shutil.which(env)
        if found_env:
            candidates.append(found_env)
    local = os.path.join(BASE_DIR, "llama-bin")
    candidates.extend([
        os.path.join(local, exe),
        os.path.join(local, "bin", exe),
        os.path.join(BASE_DIR, exe),
    ])
    if os.name != "nt" and os.path.isdir(local):
        import glob
        candidates.extend(sorted(glob.glob(os.path.join(glob.escape(local), "*", exe)), reverse=True))
        candidates.extend(sorted(glob.glob(os.path.join(glob.escape(local), "*", "bin", exe)), reverse=True))
    for c in candidates:
        if c and os.path.isfile(c) and (os.name == "nt" or os.access(c, os.X_OK)):
            return os.path.abspath(c)
    found = shutil.which("llama-server")
    if not found and os.name == "nt":
        found = shutil.which("llama-server.exe")
    if found:
        return os.path.abspath(found)
    if sys.platform == "darwin":
        for c in ("/opt/homebrew/bin/llama-server", "/usr/local/bin/llama-server"):
            if os.path.isfile(c) and os.access(c, os.X_OK):
                return c
    return None


def _is_gguf_file(path):
    try:
        return bool(path) and os.path.isfile(path) and path.lower().endswith(".gguf") and os.path.getsize(path) > 1024 * 1024
    except OSError:
        return False


def _is_mmproj_name(name):
    low = (name or "").lower()
    return low.endswith(".gguf") and ("mmproj" in low)


def _find_mmproj_for_model(model_path, mmproj_paths):
    """Находит подходящий mmproj*.gguf для Vision-модели в той же папке или среди доступных."""
    if not mmproj_paths:
        return None
    mname = os.path.basename(model_path).lower()
    mdir = os.path.normcase(os.path.dirname(os.path.abspath(model_path)))
    is_vl = any(k in mname for k in ("-vl-", "vl-", "vision", "llava", "minicpm-v", "pixtral", "internvl"))
    if not is_vl:
        return None
    m_tokens = set(re.findall(r"[a-z0-9]+", os.path.splitext(mname)[0])) - {"gguf", "q4", "q5", "q6", "q8", "k", "m", "s", "f16", "bf16", "instruct"}
    best, best_score = None, -1
    for mp in mmproj_paths:
        mp_dir = os.path.normcase(os.path.dirname(os.path.abspath(mp)))
        mp_name = os.path.basename(mp).lower()
        mp_tokens = set(re.findall(r"[a-z0-9]+", os.path.splitext(mp_name)[0])) - {"mmproj", "gguf", "q8", "0", "f16", "bf16", "instruct"}
        score = len(m_tokens & mp_tokens) * 10 + (5 if mp_dir == mdir else 0)
        if score > best_score:
            best_score = score
            best = mp
    return os.path.abspath(best) if best and best_score >= 10 else None


def discover_models():
    """Список локальных моделей: GGUF (llama.cpp) + HF-папки (transformers)."""
    items = []
    seen = set()
    llama_bin = find_llama_server()

    def add(mid, label, path, backend="transformers", vision=False, mmproj=""):
        key = os.path.normcase(os.path.abspath(path)) if path else mid
        if key in seen:
            return
        if mid in ("gguf-qwen3-4b", "clean", "heretic") and any(it["id"] == mid for it in items):
            return
        seen.add(key)
        if backend == "llamacpp":
            avail = bool(llama_bin) and _is_gguf_file(path)
        else:
            avail = _is_model_dir(path)
        items.append({
            "id": mid,
            "label": label,
            "path": os.path.abspath(path) if path else "",
            "backend": backend,
            "available": avail,
            "vision": bool(vision and mmproj),
            "mmproj": os.path.abspath(mmproj) if mmproj else "",
        })

    roots = [os.path.join(BASE_DIR, "models")]
    extra = (os.environ.get("QWEN_MODELS_DIR") or "").strip().strip('"')
    if extra:
        roots.append(extra)

    # 1. Сначала собираем mmproj и обычные GGUF-файлы (быстрый движок llama.cpp)
    mmproj_paths = []
    gguf_files = []
    for root in roots:
        if not os.path.isdir(root):
            continue
        try:
            names = sorted(os.listdir(root))
        except OSError:
            continue
        for name in names:
            if not name.lower().endswith(".gguf"):
                continue
            path = os.path.join(root, name)
            if not _is_gguf_file(path):
                continue
            if _is_mmproj_name(name):
                mmproj_paths.append(path)
            else:
                gguf_files.append((name, path))

    for name, path in gguf_files:
        low = name.lower()
        stem = os.path.splitext(name)[0]
        mm = _find_mmproj_for_model(path, mmproj_paths)
        if "qwen3-4b" in low and "heretic" not in low:
            add("gguf-qwen3-4b", "Qwen3-4B (GGUF · быстрый)", path, backend="llamacpp", vision=bool(mm), mmproj=mm or "")
        elif "qwen2.5-vl-3b" in low or "qwen2_5-vl-3b" in low:
            lbl = "Qwen2.5-VL-3B (GGUF · Vision)" if mm else f"{stem} (GGUF)"
            add("gguf-" + stem, lbl, path, backend="llamacpp", vision=bool(mm), mmproj=mm or "")
        else:
            lbl = f"{stem} (GGUF · Vision)" if mm else f"{stem} (GGUF)"
            add("gguf-" + stem, lbl, path, backend="llamacpp", vision=bool(mm), mmproj=mm or "")

    # 2. Затем HF-модели (transformers)
    add("clean", "Qwen3-4B (чистая)", clean_model_path(), backend="transformers")
    add("heretic", "Qwen3-4B Heretic", HERETIC_MODEL_PATH, backend="transformers")
    for root in roots:
        if not os.path.isdir(root):
            continue
        try:
            names = sorted(os.listdir(root))
        except OSError:
            continue
        for name in names:
            path = os.path.join(root, name)
            if not _is_model_dir(path):
                continue
            low = name.lower()
            if "heretic" in low:
                add("heretic", "Qwen3-4B Heretic", path, backend="transformers")
            elif low in ("qwen3-4b-instruct-2507", "model-src"):
                add("clean", "Qwen3-4B (чистая)", path, backend="transformers")
            else:
                add(name, name, path, backend="transformers")
    return items


def model_by_id(mid):
    for m in discover_models():
        if m["id"] == mid:
            return m
    return None


def selected_model_id():
    mid = (store["settings"].get("model_id") or "auto").strip()
    if mid and mid != "auto":
        found = model_by_id(mid)
        if found and found["available"]:
            return mid
    # Приоритет по умолчанию: Qwen3-4B GGUF -> любой GGUF -> чистая HF -> любая доступная
    gguf = model_by_id("gguf-qwen3-4b")
    if gguf and gguf["available"]:
        return "gguf-qwen3-4b"
    for m in discover_models():
        if m["available"] and m.get("backend") == "llamacpp":
            return m["id"]
    clean = model_by_id("clean")
    if clean and clean["available"]:
        return "clean"
    for m in discover_models():
        if m["available"]:
            return m["id"]
    return "clean"


def active_model_info():
    mid = selected_model_id()
    found = model_by_id(mid) or {"id": mid, "label": mid, "path": "", "backend": "transformers", "available": False, "vision": False, "mmproj": ""}
    return {
        "id": found["id"],
        "label": found["label"],
        "path": found["path"],
        "backend": found.get("backend", "transformers"),
        "available": found["available"],
        "vision": bool(found.get("vision") and found.get("mmproj")),
        "mmproj": found.get("mmproj") or "",
    }


MODEL_PATH = clean_model_path()
CHATS_FILE = os.path.join(BASE_DIR, "chats.json")
PROJECTS_FILE = os.path.join(BASE_DIR, "projects.json")
UI_FILE = os.path.join(BASE_DIR, "qwen_ui.html")
LOG_FILE = os.path.join(BASE_DIR, "qwen_app.log")
HOST = "127.0.0.1"
PORT = 7860
LLAMA_PORT = 7861


# ---------------------------------------------------------------- hardware & vram
_hw_cache = {"data": None, "ts": 0.0}
_vram_cache = {"data": None, "ts": 0.0}
_hw_lock = threading.Lock()


def _short_gpu_name(name):
    if not name:
        return "CPU"
    s = str(name).strip()
    for p in ("NVIDIA GeForce ", "NVIDIA ", "AMD Radeon(TM) ", "AMD Radeon ", "Intel(R) ", " Laptop GPU"):
        s = s.replace(p, "")
    return s.strip() or name


def _get_ram_gb():
    try:
        if os.name == "nt":
            import ctypes
            class MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]
            st = MEMORYSTATUSEX()
            st.dwLength = ctypes.sizeof(st)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st))
            return round(st.ullTotalPhys / (1024 ** 3), 1)
        elif sys.platform == "darwin":
            out = subprocess.check_output(["sysctl", "-n", "hw.memsize"], stderr=subprocess.DEVNULL, timeout=3)
            return round(int(out.strip()) / (1024 ** 3), 1)
        elif os.path.isfile("/proc/meminfo"):
            with open("/proc/meminfo", "r", encoding="utf-8") as f:
                for line in f:
                    if line.startswith("MemTotal:"):
                        kb = int(line.split()[1])
                        return round(kb / (1024 ** 2), 1)
    except Exception:
        pass
    return 8.0


def _query_nvidia_smi():
    """Возвращает (name, total_mb, free_mb, used_mb, compute_cap) или None."""
    try:
        out = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=name,memory.total,memory.free,memory.used,compute_cap",
             "--format=csv,noheader,nounits"],
            stderr=subprocess.DEVNULL, timeout=3, creationflags=_no_window_flags(),
        ).decode("utf-8", errors="replace").strip()
        if not out:
            return None
        first = out.splitlines()[0]
        parts = [p.strip() for p in first.split(",")]
        if len(parts) < 4:
            return None
        name = parts[0]
        total_mb = int(float(parts[1]))
        free_mb = int(float(parts[2]))
        used_mb = int(float(parts[3]))
        cc = None
        if len(parts) >= 5:
            try:
                cc = float(parts[4])
            except Exception:
                cc = None
        return name, total_mb, free_mb, used_mb, cc
    except Exception:
        return None


def get_vram_stats(force=False):
    """Актуальное состояние VRAM (кэш ~2.5 с): vram_used_mb, vram_total_mb, vram_free_mb, vram_pct."""
    now = time.time()
    if not force and _vram_cache["data"] is not None and (now - _vram_cache["ts"]) < 2.5:
        return dict(_vram_cache["data"])
    res = {"vram_used_mb": None, "vram_total_mb": None, "vram_free_mb": None,
           "vram_pct": None, "vram_used_gb": None, "vram_total_gb": None}
    nv = _query_nvidia_smi()
    if nv is not None:
        _, total_mb, free_mb, used_mb, _ = nv
        pct = round(used_mb * 100.0 / total_mb, 1) if total_mb > 0 else 0.0
        res = {
            "vram_used_mb": used_mb,
            "vram_total_mb": total_mb,
            "vram_free_mb": free_mb,
            "vram_pct": pct,
            "vram_used_gb": round(used_mb / 1024.0, 2),
            "vram_total_gb": round(total_mb / 1024.0, 1),
        }
    elif torch is not None:
        try:
            if torch.cuda.is_available():
                free_b, total_b = torch.cuda.mem_get_info(0)
                used_b = total_b - free_b
                total_mb = int(total_b / (1024 ** 2))
                free_mb = int(free_b / (1024 ** 2))
                used_mb = int(used_b / (1024 ** 2))
                pct = round(used_mb * 100.0 / total_mb, 1) if total_mb > 0 else 0.0
                res = {
                    "vram_used_mb": used_mb,
                    "vram_total_mb": total_mb,
                    "vram_free_mb": free_mb,
                    "vram_pct": pct,
                    "vram_used_gb": round(used_mb / 1024.0, 2),
                    "vram_total_gb": round(total_mb / 1024.0, 1),
                }
        except Exception:
            pass
    _vram_cache["data"] = res
    _vram_cache["ts"] = now
    return dict(res)


def _hw_command(cmd, timeout=3):
    if not shutil.which(cmd[0]):
        return ""
    try:
        return subprocess.check_output(
            cmd, stderr=subprocess.DEVNULL, timeout=timeout, creationflags=_no_window_flags()
        ).decode("utf-8", errors="replace").strip()
    except Exception:
        return ""


def _is_apple_silicon():
    if sys.platform != "darwin":
        return False
    if platform.machine().lower() in ("arm64", "aarch64"):
        return True
    # Python may run under Rosetta on an Apple Silicon Mac.
    return _hw_command(["sysctl", "-n", "hw.optional.arm64"]) == "1"


def _gpu_vendor(name):
    low = (name or "").lower()
    if any(x in low for x in ("llvmpipe", "lavapipe", "swiftshader", "software", "softpipe")):
        return "cpu"
    if "nvidia" in low:
        return "nvidia"
    if any(x in low for x in ("amd", "radeon", "advanced micro devices", "ati technologies")):
        return "amd"
    if "intel" in low:
        return "intel"
    return "other"


def _detect_posix_gpu(hw):
    ram_mb = int(float(hw.get("ram_total_gb") or 8) * 1024)
    if sys.platform == "darwin":
        if _is_apple_silicon():
            name = _hw_command(["sysctl", "-n", "machdep.cpu.brand_string"]) or "Apple Silicon"
            # Metal uses unified memory; leave part of RAM for macOS and other applications.
            budget = int(ram_mb * (0.70 if ram_mb <= 16384 else 0.75))
            hw.update({
                "vendor": "apple", "gpu_name": name, "gpu_short": name,
                "vram_total_mb": budget, "vram_free_mb": budget,
                "cuda_available": False, "vulkan_candidate": False,
                "metal": True, "unified_memory": True, "accelerator": "metal",
            })
        return

    candidates = []

    def add(name, vendor=None, vram=0, integrated=False):
        name = (name or "").strip()
        vendor = vendor or _gpu_vendor(name)
        if not name or vendor == "cpu":
            return
        candidates.append({"name": name, "vendor": vendor, "vram": max(0, int(vram or 0)),
                           "integrated": integrated})

    summary = _hw_command(["vulkaninfo", "--summary"])
    if summary:
        for block in re.split(r"(?m)^\s*GPU\d+\s*:", summary)[1:]:
            nm = re.search(r"(?m)^\s*deviceName\s*=\s*(.+)$", block)
            typ = re.search(r"(?m)^\s*deviceType\s*=\s*(.+)$", block)
            vid = re.search(r"(?m)^\s*vendorID\s*=\s*(0x[0-9a-fA-F]+|\d+)", block)
            if not nm:
                continue
            kind = typ.group(1).strip() if typ else ""
            if "CPU" in kind:
                continue
            vendor = _gpu_vendor(nm.group(1))
            if vid and vendor == "other":
                try:
                    vendor = {0x10DE: "nvidia", 0x1002: "amd", 0x8086: "intel"}.get(int(vid.group(1), 0), "other")
                except ValueError:
                    pass
            add(nm.group(1), vendor, integrated="INTEGRATED" in kind)

    drm = "/sys/class/drm"
    if os.path.isdir(drm):
        try:
            cards = sorted(os.listdir(drm))
        except OSError:
            cards = []
        for card in cards:
            if not re.fullmatch(r"card\d+", card):
                continue
            dev = os.path.join(drm, card, "device")
            try:
                with open(os.path.join(dev, "vendor"), encoding="utf-8") as f:
                    vid = f.read().strip().lower()
            except OSError:
                continue
            vendor = {"0x1002": "amd", "0x8086": "intel", "0x10de": "nvidia"}.get(vid)
            if not vendor:
                continue
            vram = 0
            try:
                with open(os.path.join(dev, "mem_info_vram_total"), encoding="utf-8") as f:
                    vram = int(f.read().strip()) // (1024 ** 2)
            except (OSError, ValueError):
                pass
            default = {"amd": "AMD Radeon GPU", "intel": "Intel GPU", "nvidia": "NVIDIA GPU"}[vendor]
            existing = next((c for c in candidates if c["vendor"] == vendor), None)
            if existing:
                existing["vram"] = max(existing["vram"], vram)
            else:
                add(default, vendor, vram, integrated=vendor == "intel")

    if not candidates:
        pci = _hw_command(["lspci"])
        for line in pci.splitlines():
            if re.search(r"VGA compatible controller|3D controller|Display controller", line, re.I):
                name = line.split(": ", 1)[-1].strip()
                vendor = _gpu_vendor(name)
                if vendor in ("amd", "intel", "nvidia"):
                    add(name, vendor, integrated=vendor == "intel")

    if not candidates and os.path.isdir("/dev/dri"):
        # A render device alone does not identify a GPU; only use it if its sysfs vendor is known.
        try:
            devices = sorted(os.listdir("/dev/dri"))
        except OSError:
            devices = []
        for device in devices:
            if not device.startswith("renderD"):
                continue
            try:
                with open(os.path.join("/sys/class/drm", device, "device", "vendor"), encoding="utf-8") as f:
                    vid = f.read().strip().lower()
            except OSError:
                continue
            vendor = {"0x1002": "amd", "0x8086": "intel", "0x10de": "nvidia"}.get(vid)
            if vendor:
                add({"amd": "AMD Radeon GPU", "intel": "Intel GPU", "nvidia": "NVIDIA GPU"}[vendor],
                    vendor, integrated=vendor == "intel")

    if not candidates:
        hw["accelerator"] = "cpu"
        return

    def score(c):
        return (0 if c["integrated"] else 1, c["vram"],
                {"nvidia": 3, "amd": 2, "intel": 1}.get(c["vendor"], 0))

    best = max(candidates, key=score)
    vram = best["vram"]
    shared = False
    if not vram:
        # Integrated GPUs and devices without a reported memory size use a conservative shared budget.
        vram = min(4096, ram_mb // 3)
        shared = True
    hw.update({
        "vendor": best["vendor"],
        "gpu_name": best["name"],
        "gpu_short": _short_gpu_name(best["name"]),
        "vram_total_mb": vram,
        "vram_free_mb": vram,
        "cuda_available": False,
        "vulkan_candidate": True,
        "unified_memory": shared or best["integrated"],
        "accelerator": "vulkan",
    })


def detect_hardware(force=False):
    """Определяет GPU (NVIDIA / Apple / AMD / Intel / CPU), VRAM, RAM и потоки CPU."""
    with _hw_lock:
        if not force and _hw_cache["data"] is not None:
            return dict(_hw_cache["data"])
        ram_gb = _get_ram_gb()
        cpu_threads = os.cpu_count() or 4
        hw = {
            "vendor": "cpu",
            "gpu_name": "CPU",
            "gpu_short": "CPU",
            "vram_total_mb": 0,
            "vram_free_mb": 0,
            "vram_used_mb": 0,
            "compute_cap": None,
            "ram_total_gb": ram_gb,
            "cpu_threads": cpu_threads,
            "cuda_available": False,
            "vulkan_candidate": False,
        }
        nv = _query_nvidia_smi()
        if nv is not None:
            name, total_mb, free_mb, used_mb, cc = nv
            hw.update({
                "vendor": "nvidia",
                "gpu_name": name,
                "gpu_short": _short_gpu_name(name),
                "vram_total_mb": total_mb,
                "vram_free_mb": free_mb,
                "vram_used_mb": used_mb,
                "compute_cap": cc,
                "cuda_available": True,
                "vulkan_candidate": False,
            })
        elif torch is not None:
            try:
                if torch.cuda.is_available():
                    props = torch.cuda.get_device_properties(0)
                    total_mb = int(props.total_memory / (1024 ** 2))
                    cc = float(f"{props.major}.{props.minor}")
                    hw.update({
                        "vendor": "nvidia",
                        "gpu_name": props.name,
                        "gpu_short": _short_gpu_name(props.name),
                        "vram_total_mb": total_mb,
                        "vram_free_mb": total_mb,
                        "compute_cap": cc,
                        "cuda_available": True,
                    })
            except Exception:
                pass
        if hw["vendor"] == "cpu" and os.name == "nt":
            try:
                out = subprocess.check_output(
                    ["powershell", "-NoProfile", "-Command",
                     "Get-CimInstance Win32_VideoController | Select-Object Name,AdapterRAM | ConvertTo-Json -Compress"],
                    stderr=subprocess.DEVNULL, timeout=5, creationflags=_no_window_flags(),
                ).decode("utf-8", errors="replace").strip()
                if out:
                    arr = json.loads(out)
                    if isinstance(arr, dict):
                        arr = [arr]
                    best = None
                    for g in arr:
                        nm = str(g.get("Name") or "").strip()
                        low = nm.lower()
                        if not nm or "basic display" in low or "virtual" in low or "remote" in low:
                            continue
                        ram_mb = int((g.get("AdapterRAM") or 0) / (1024 ** 2))
                        vendor = "nvidia" if "nvidia" in low else ("amd" if ("amd" in low or "radeon" in low) else ("intel" if "intel" in low else "other"))
                        score = (3 if vendor == "nvidia" else (2 if vendor == "amd" else (1 if vendor == "intel" else 0)), ram_mb)
                        if best is None or score > best[0]:
                            best = (score, vendor, nm, ram_mb)
                    if best is not None:
                        _, vendor, nm, ram_mb = best
                        if vendor in ("amd", "intel", "nvidia"):
                            hw.update({
                                "vendor": vendor,
                                "gpu_name": nm,
                                "gpu_short": _short_gpu_name(nm),
                                "vram_total_mb": ram_mb,
                                "vram_free_mb": ram_mb,
                                "cuda_available": vendor == "nvidia",
                                "vulkan_candidate": vendor in ("amd", "intel"),
                            })
            except Exception:
                pass
        elif hw["vendor"] == "cpu" and os.name != "nt":
            try:
                _detect_posix_gpu(hw)
            except Exception:
                log("Не удалось определить видеокарту:\n" + traceback.format_exc())
        _hw_cache["data"] = hw
        _hw_cache["ts"] = time.time()
        return dict(hw)


def compute_auto_profile(hw, backend="llamacpp", override="auto"):
    """Подбирает оптимальный профиль запуска под видеокарту/CPU пользователя."""
    vendor = (hw or {}).get("vendor", "cpu")
    vram_mb = int((hw or {}).get("vram_total_mb") or 0)
    vram_gb = vram_mb / 1024.0
    cpu_threads = max(2, int((hw or {}).get("cpu_threads") or os.cpu_count() or 4))
    threads = max(2, min(cpu_threads - 1, max(4, cpu_threads // 2)))
    cc = (hw or {}).get("compute_cap")
    has_cuda = bool((hw or {}).get("cuda_available")) and vendor == "nvidia"
    has_gpu = (vendor in ("nvidia", "amd", "intel") and vram_gb >= 3.5) or (
        vendor == "other" and bool((hw or {}).get("vulkan_candidate")) and vram_gb >= 3.5)
    ov = (override or "auto").strip().lower()

    if backend == "llamacpp":
        if vendor == "apple" and ov != "cpu":
            ram_gb = float((hw or {}).get("ram_total_gb") or 8)
            if ov == "eco":
                return {"backend": "llamacpp", "mode": "eco", "ngl": 20, "ctx_size": 4096,
                        "threads": threads, "flash_attn": False, "label": "Экономный (Metal, ngl=20)"}
            if ram_gb < 6:
                return {"backend": "llamacpp", "mode": "hybrid", "ngl": 20, "ctx_size": 4096,
                        "threads": threads, "flash_attn": False, "label": "Гибрид (Metal + CPU, ctx 4K)"}
            ctx = 16384 if ov == "max" or ram_gb >= 32 else (12288 if ram_gb >= 16 else 8192)
            if ov == "balanced":
                ctx = 8192
            return {"backend": "llamacpp", "mode": "metal", "ngl": 99, "ctx_size": ctx,
                    "threads": threads, "flash_attn": True, "label": f"Apple Silicon (Metal, ctx {ctx // 1024}K)"}
        if ov == "cpu" or not has_gpu:
            return {
                "backend": "llamacpp", "mode": "cpu", "ngl": 0, "ctx_size": 4096,
                "threads": threads, "flash_attn": False, "label": "CPU (без GPU)",
            }
        if ov == "eco":
            ngl = 20 if vram_gb >= 4.0 else 12
            return {
                "backend": "llamacpp", "mode": "eco", "ngl": ngl, "ctx_size": 4096,
                "threads": threads, "flash_attn": False, "label": f"Экономный (GPU+CPU, ngl={ngl})",
            }
        if ov == "max" or (ov == "auto" and vram_gb >= 11.5):
            return {
                "backend": "llamacpp", "mode": "max", "ngl": 99, "ctx_size": 16384,
                "threads": threads, "flash_attn": True, "label": "Максимум (GPU ≥12 ГБ, ctx 16K)",
            }
        if ov == "auto" and vram_gb >= 7.5:
            return {
                "backend": "llamacpp", "mode": "high", "ngl": 99, "ctx_size": 12288,
                "threads": threads, "flash_attn": True, "label": "Высокий (GPU 8–11 ГБ, ctx 12K)",
            }
        if ov == "balanced" or (ov == "auto" and vram_gb >= 5.5):
            return {
                "backend": "llamacpp", "mode": "balanced", "ngl": 99, "ctx_size": 8192,
                "threads": threads, "flash_attn": True, "label": "Оптимальный (GPU 6 ГБ, ctx 8K)",
            }
        # 3.5–5.5 ГБ VRAM -> гибрид GPU+CPU
        return {
            "backend": "llamacpp", "mode": "hybrid", "ngl": 28, "ctx_size": 4096,
            "threads": threads, "flash_attn": False, "label": "Гибрид (GPU 4–5 ГБ + CPU, ctx 4K)",
        }

    # transformers backend
    if ov == "cpu" or not has_cuda:
        return {
            "backend": "transformers", "mode": "cpu", "dtype": "float32",
            "load_in_4bit": False, "load_in_8bit": False, "device_map": None,
            "max_memory_gpu_gb": None, "label": "CPU (float32)",
        }
    use_bf16 = (cc is not None and cc >= 8.0)
    dtype = "bfloat16" if use_bf16 else "float16"
    if ov == "eco" or vram_gb < 4.0:
        gpu_lim = max(2, int(max(2.0, vram_gb - 1.5)))
        return {
            "backend": "transformers", "mode": "offload", "dtype": dtype,
            "load_in_4bit": True, "load_in_8bit": False, "device_map": "auto",
            "max_memory_gpu_gb": gpu_lim, "label": f"Экономный (GPU {gpu_lim} ГБ + CPU offload)",
        }
    if ov == "max" or (ov == "auto" and vram_gb >= 11.5):
        return {
            "backend": "transformers", "mode": "full_gpu", "dtype": dtype,
            "load_in_4bit": False, "load_in_8bit": True, "device_map": {"": 0},
            "max_memory_gpu_gb": None, "label": f"Максимум (8-bit {dtype})",
        }
    return {
        "backend": "transformers", "mode": "4bit_gpu", "dtype": dtype,
        "load_in_4bit": True, "load_in_8bit": False, "device_map": {"": 0},
        "max_memory_gpu_gb": None, "label": f"Оптимальный (4-bit NF4 {dtype})",
    }
APP_ID = "qwen3-4b-chat"
MAX_HISTORY_PAIRS = 12

DEFAULT_SETTINGS = {
    "system_prompt": (
        "Ты полезный и прямой ассистент. Отвечай по-русски, если не просят иначе. "
        "Пиши чётко и по делу, без воды и лишних вступлений."
    ),
    "temperature": 0.4,
    "top_p": 0.85,
    "top_k": 20,
    "repetition_penalty": 1.1,
    "max_new_tokens": 2048,
    "idle_unload_min": 0,
    "model_id": "auto",
    "hw_profile": "auto",
}

PRESETS = [
    {"name": "Универсальный", "prompt": DEFAULT_SETTINGS["system_prompt"]},
    {"name": "Программист", "prompt": (
        "Ты опытный программист. Пиши корректный, рабочий код с краткими пояснениями. "
        "Оформляй код в блоках с указанием языка. Отвечай по-русски, если не просят иначе."
    )},
    {"name": "Учёба / конспект", "prompt": (
        "Ты помощник студента. Объясняй понятно и структурированно: определения, ключевые пункты, "
        "примеры. Помогай делать конспекты и готовиться к экзаменам. Отвечай по-русски."
    )},
    {"name": "Коротко без воды", "prompt": (
        "Отвечай максимально коротко и по существу, без вступлений, повторов и воды. "
        "Если можно ответить одним словом или списком — так и отвечай."
    )},
]


def log(msg):
    line = f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {msg}"
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass
    try:
        if sys.stdout is not None:
            print(line, flush=True)
    except Exception:
        pass


# ---------------------------------------------------------------- storage
store_lock = threading.RLock()
store = {"chats": [], "settings": dict(DEFAULT_SETTINGS)}


def load_store():
    global store
    with store_lock:
        if os.path.exists(CHATS_FILE):
            try:
                with open(CHATS_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                chats = data.get("chats", []) if isinstance(data, dict) else []
                settings = dict(DEFAULT_SETTINGS)
                if isinstance(data, dict) and isinstance(data.get("settings"), dict):
                    settings.update(data["settings"])
                    # старые заводские значения (0.7 / 0.8 / 1.05) заменяем на более точные новые;
                    # значения, которые пользователь менял сам, не трогаем
                    saved = data["settings"]
                    if (saved.get("temperature") == 0.7 and saved.get("top_p") == 0.8
                            and saved.get("repetition_penalty", 1.05) == 1.05):
                        settings["temperature"] = DEFAULT_SETTINGS["temperature"]
                        settings["top_p"] = DEFAULT_SETTINGS["top_p"]
                        settings["repetition_penalty"] = DEFAULT_SETTINGS["repetition_penalty"]
                store = {"chats": [c for c in chats if isinstance(c, dict) and "id" in c],
                         "settings": sanitize_settings(settings)}
            except Exception as e:
                log(f"Не удалось прочитать chats.json: {e}")
                try:
                    os.replace(CHATS_FILE, CHATS_FILE + ".broken")
                except Exception:
                    pass


def save_store():
    with store_lock:
        tmp = CHATS_FILE + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                clean = dict(store)
                clean["chats"] = [{k: v for k, v in c.items() if k not in ("_request_system_prompt", "_request_ui_lang")}
                                  for c in store.get("chats", [])]
                json.dump(clean, f, ensure_ascii=False, indent=2)
            os.replace(tmp, CHATS_FILE)
        except Exception as e:
            log(f"Не удалось сохранить chats.json: {e}")


def sanitize_settings(s):
    out = dict(DEFAULT_SETTINGS)
    if isinstance(s.get("system_prompt"), str):
        out["system_prompt"] = s["system_prompt"][:8000]
    try:
        t = float(s.get("temperature", out["temperature"]))
        out["temperature"] = min(2.0, max(0.0, t))
    except Exception:
        pass
    try:
        m = int(s.get("max_new_tokens", out["max_new_tokens"]))
        out["max_new_tokens"] = min(4096, max(16, m))
    except Exception:
        pass
    def _num(key, lo, hi, cast=float):
        try:
            v = cast(s.get(key, out[key]))
            out[key] = min(hi, max(lo, v))
        except Exception:
            pass
    _num("top_p", 0.0, 1.0)
    _num("top_k", 0, 200, int)
    _num("repetition_penalty", 0.8, 2.0)
    if out["top_p"] <= 0:
        out["top_p"] = 1.0
    try:
        idle = int(s.get("idle_unload_min", 0) or 0)
    except Exception:
        idle = 0
    out["idle_unload_min"] = idle if idle in (0, 5, 10, 15, 30) else 0
    mid = s.get("model_id", "auto")
    out["model_id"] = mid if isinstance(mid, str) and mid.strip() else "auto"
    out["model_id"] = out["model_id"].strip()[:120]
    if isinstance(s.get("temperature_auto"), bool):
        out["temperature_auto"] = s["temperature_auto"]
    hp = str(s.get("hw_profile", "auto") or "auto").strip().lower()
    out["hw_profile"] = hp if hp in ("auto", "max", "balanced", "eco", "cpu") else "auto"
    if "auto_skills" in s:
        out["auto_skills"] = bool(s.get("auto_skills"))
    elif "skills_auto" in s:
        out["auto_skills"] = bool(s.get("skills_auto"))
    else:
        out["auto_skills"] = True
    return out


def now_iso():
    return datetime.now().isoformat(timespec="seconds")


def find_chat(cid):
    for c in store["chats"]:
        if c.get("id") == cid:
            return c
    return None


def chat_summary(c):
    text = " ".join(str(m.get("content", "")) for m in c.get("messages", []))
    return {"id": c["id"], "title": c.get("title") or "Новый чат",
            "updated": c.get("updated", ""), "count": len(c.get("messages", [])),
            "project_id": c.get("project_id") or None,
            "search": text[:20000].lower()}


def _search_message_text(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for part in content:
            if isinstance(part, str):
                parts.append(part)
            elif isinstance(part, dict) and isinstance(part.get("text"), str):
                parts.append(part["text"])
        return " ".join(parts)
    return ""


def _search_find(text, query):
    """Case-insensitive literal search that preserves offsets in the original Unicode text."""
    if not query:
        return None
    low = text.lower()
    q = query.lower()
    if len(low) == len(text):
        pos = low.find(q)
        if pos >= 0:
            return pos, pos + len(q)
    m = re.search(re.escape(query), text, re.IGNORECASE)
    if m:
        return m.start(), m.end()
    folded = text.casefold()
    fq = query.casefold()
    pos = folded.find(fq)
    if pos >= 0:
        # Map folded offsets back to the original string (for example, ß -> ss).
        mapping = []
        for i, ch in enumerate(text):
            mapping.extend([i] * len(ch.casefold()))
        if mapping:
            return mapping[pos], mapping[min(len(mapping) - 1, pos + len(fq) - 1)] + 1
    return None


def search_chats(query, limit=100):
    query = " ".join(str(query or "").split())[:500]
    results = []
    total = 0

    def snippet(text, match):
        if not match:
            return text[:160] + ("…" if len(text) > 160 else "")
        start, end = match
        left = max(0, start - 60)
        right = min(len(text), max(end + 100, left + 160))
        return ("…" if left else "") + text[left:right].strip() + ("…" if right < len(text) else "")

    with store_lock:
        chats = sorted(store.get("chats", []), key=lambda c: str(c.get("updated") or c.get("created") or ""), reverse=True)
        for c in chats:
            title = " ".join(str(c.get("title") or "Новый чат").split())
            updated = c.get("updated") or c.get("created") or ""
            messages = c.get("messages") or []
            if not query:
                total += 1
                if len(results) < limit:
                    results.append({
                        "chat_id": c["id"], "title": title, "match_type": "recent",
                        "message_index": None, "message_id": None, "role": None,
                        "snippet": "", "time": updated, "updated": updated,
                    })
                continue
            tm = _search_find(title, query)
            if tm:
                total += 1
                if len(results) < limit:
                    first = ""
                    for m in messages:
                        if isinstance(m, dict):
                            first = " ".join(_search_message_text(m.get("content")).split())
                            if first:
                                break
                    results.append({
                        "chat_id": c["id"], "title": title, "match_type": "title",
                        "message_index": None, "message_id": None, "role": None,
                        "snippet": snippet(first, None), "time": updated, "updated": updated,
                    })
            for idx, m in enumerate(messages):
                if not isinstance(m, dict):
                    continue
                text = " ".join(_search_message_text(m.get("content")).split())
                match = _search_find(text, query)
                if not match:
                    continue
                total += 1
                if len(results) < limit:
                    results.append({
                        "chat_id": c["id"], "title": title, "match_type": "message",
                        "message_index": idx, "message_id": m.get("id"), "role": m.get("role"),
                        "snippet": snippet(text, match),
                        "time": m.get("ts") or m.get("created") or updated, "updated": updated,
                    })
    # Title matches first; sorting is stable and preserves recency within each group.
    if query:
        results.sort(key=lambda r: 0 if r["match_type"] == "title" else 1)
    return {"ok": True, "query": query, "results": results, "total": total, "truncated": total > len(results)}


def make_title(text):
    t = " ".join((text or "").split())
    if not t:
        return "Новый чат"
    return t if len(t) <= 48 else t[:47].rstrip() + "…"


# ---------------------------------------------------------------- model
state = {
    "status": "loading",      # loading | ready | sleeping | error
    "message": "Определяю железо и загружаю модель...",
    "gpu": "",
    "backend": "transformers",
    "profile": None,
    "load_seconds": None,
    "vram_used_gb": None,
    "vram_total_gb": None,
}
state_lock = threading.Lock()
gen_lock = threading.Lock()
stop_event = threading.Event()
generating = {"chat_id": None}
_pending_gen = {"n": 0}  # запросы, которые готовят генерацию (в т.ч. пробуждение модели)
model_lock = threading.RLock()
last_activity = {"t": time.time()}
NO_TRAY = False


def touch():
    last_activity["t"] = time.time()

tok = None
model = None
torch = None
llama_proc = None
active_backend = "transformers"
active_profile = None


def is_model_loaded():
    if active_backend == "llamacpp":
        return llama_proc is not None and llama_proc.poll() is None
    return model is not None


def set_state(**kw):
    with state_lock:
        state.update(kw)


def _stop_llama_server():
    global llama_proc
    p = llama_proc
    llama_proc = None
    if p is None:
        return
    try:
        if p.poll() is None:
            p.terminate()
            try:
                p.wait(timeout=4)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait(timeout=2)
    except Exception:
        pass


atexit.register(_stop_llama_server)


def _start_llama_once(llama_bin, model_path, prof, timeout=90, mmproj_path=None):
    """Запускает llama-server с заданным профилем и ждёт /health."""
    global llama_proc
    _stop_llama_server()
    port = PORT + 1
    cmd = [
        llama_bin,
        "-m", model_path,
        "--host", HOST,
        "--port", str(port),
        "-ngl", str(prof["ngl"]),
        "-c", str(prof["ctx_size"]),
        "-t", str(prof["threads"]),
    ]
    if mmproj_path and os.path.isfile(mmproj_path):
        cmd.extend(["--mmproj", mmproj_path])
    if prof.get("flash_attn"):
        cmd.extend(["-fa", "on"])
    log("Запуск llama-server: " + " ".join(cmd))
    err_lines = []
    launch_opts = {}
    if os.name != "nt":
        local_root = os.path.realpath(os.path.join(BASE_DIR, "llama-bin"))
        binary_dir = os.path.dirname(os.path.realpath(llama_bin))
        if binary_dir == local_root or binary_dir.startswith(local_root + os.sep):
            env = dict(os.environ)
            key = "DYLD_LIBRARY_PATH" if sys.platform == "darwin" else "LD_LIBRARY_PATH"
            dirs = [binary_dir]
            parent_lib = os.path.join(os.path.dirname(binary_dir), "lib")
            if os.path.isdir(parent_lib):
                dirs.append(parent_lib)
            if env.get(key):
                dirs.append(env[key])
            env[key] = os.pathsep.join(dirs)
            launch_opts["env"] = env
    p = subprocess.Popen(
        cmd,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        creationflags=_no_window_flags(),
        **launch_opts,
    )
    llama_proc = p

    def _drain():
        try:
            for raw in iter(p.stderr.readline, b""):
                line = raw.decode("utf-8", errors="replace").rstrip()
                if line:
                    err_lines.append(line)
                    if len(err_lines) > 80:
                        del err_lines[:20]
        except Exception:
            pass

    threading.Thread(target=_drain, daemon=True).start()
    url = f"http://{HOST}:{port}/health"
    t0 = time.perf_counter()
    while time.perf_counter() - t0 < timeout:
        if p.poll() is not None:
            tail = " | ".join(err_lines[-6:])
            return False, f"llama-server завершился (код {p.returncode}): {tail}"
        try:
            with urllib.request.urlopen(url, timeout=1.5) as r:
                if r.status == 200:
                    data = json.loads(r.read().decode("utf-8", errors="replace"))
                    if data.get("status") == "ok":
                        return True, ""
        except Exception:
            pass
        time.sleep(0.2)
    _stop_llama_server()
    return False, "Таймаут запуска llama-server"


def _load_model_llamacpp(info, hw, t0):
    global active_backend, active_profile
    llama_bin = find_llama_server()
    if not llama_bin:
        raise RuntimeError("llama-server не найден в папке llama-bin/")
    ov = store["settings"].get("hw_profile", "auto")
    prof = compute_auto_profile(hw, backend="llamacpp", override=ov)
    gpu_short = hw.get("gpu_short") or "CPU"
    vram_gb = round((hw.get("vram_total_mb") or 0) / 1024.0, 1)
    gpu_label = f"{gpu_short} ({vram_gb:.1f} ГБ)" if hw.get("vendor") != "cpu" and vram_gb > 0 else gpu_short
    set_state(status="loading", backend="llamacpp", gpu=gpu_label,
              vram_total_gb=vram_gb if vram_gb > 0 else None,
              message=f"Загружаю GGUF на {gpu_short}...")

    # Цепочка попыток с авто-фолбэком при OOM/VRAM ошибке
    attempts = [prof]
    if prof["ngl"] > 0:
        half_ngl = max(12, prof["ngl"] // 2) if prof["ngl"] < 99 else 24
        attempts.append({**prof, "ngl": half_ngl, "ctx_size": 4096, "flash_attn": False,
                         "mode": "fallback_hybrid", "label": f"Авто-фолбэк (GPU+CPU, ngl={half_ngl})"})
        attempts.append({**prof, "ngl": 0, "ctx_size": 4096, "flash_attn": False,
                         "mode": "fallback_cpu", "label": "Авто-фолбэк (CPU)"})

    last_err = ""
    chosen = prof
    for i, cand in enumerate(attempts):
        if i > 0:
            log(f"Повтор запуска llama-server с облегчённым профилем: {cand['label']}")
            set_state(message=f"Не хватило VRAM, пробую {cand['label']}...")
        mmproj = info.get("mmproj") or None
        ok, err = _start_llama_once(llama_bin, info["path"], cand, mmproj_path=mmproj)
        if ok:
            chosen = cand
            break
        last_err = err
        low = err.lower()
        # Если ошибка связана с -fa (старая сборка), попробуем без flash_attn
        if "-fa" in low or "flash" in low or "invalid argument" in low:
            cand2 = {**cand, "flash_attn": False}
            ok2, err2 = _start_llama_once(llama_bin, info["path"], cand2, mmproj_path=mmproj)
            if ok2:
                chosen = cand2
                break
            last_err = err2
    else:
        raise RuntimeError(last_err or "Не удалось запустить llama-server")

    active_backend = "llamacpp"
    active_profile = chosen
    dt = time.perf_counter() - t0
    vs = get_vram_stats(force=True)
    touch()
    set_state(
        status="ready", backend="llamacpp", profile=chosen,
        message=f"Загружена (GGUF) · {gpu_label}",
        load_seconds=round(dt, 1),
        vram_used_gb=vs.get("vram_used_gb"),
        vram_total_gb=vs.get("vram_total_gb") or (vram_gb if vram_gb > 0 else None),
    )
    log(f"GGUF модель готова за {dt:.1f} с ({chosen['label']}), VRAM: {vs.get('vram_used_gb')} ГБ")


def _load_model_transformers(info, hw, t0):
    global tok, model, torch, active_backend, active_profile
    import torch as _torch
    torch = _torch
    from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig

    has_cuda = torch.cuda.is_available()
    hw_eff = dict(hw)
    if has_cuda:
        props = torch.cuda.get_device_properties(0)
        hw_eff["vendor"] = "nvidia"
        hw_eff["cuda_available"] = True
        hw_eff["gpu_name"] = props.name
        hw_eff["gpu_short"] = _short_gpu_name(props.name)
        hw_eff["vram_total_mb"] = int(props.total_memory / (1024 ** 2))
        hw_eff["compute_cap"] = float(f"{props.major}.{props.minor}")
    else:
        hw_eff["cuda_available"] = False

    ov = store["settings"].get("hw_profile", "auto")
    prof = compute_auto_profile(hw_eff, backend="transformers", override=ov)
    gpu_short = hw_eff.get("gpu_short") or "CPU"
    total_gb = round((hw_eff.get("vram_total_mb") or 0) / 1024.0, 1)
    gpu_label = f"{gpu_short} ({total_gb:.1f} ГБ)" if has_cuda and total_gb > 0 else "CPU"
    set_state(status="loading", backend="transformers", gpu=gpu_label,
              vram_total_gb=total_gb if has_cuda else None,
              message=f"Загружаю модель на {gpu_short}..." if has_cuda else "Видеокарта CUDA не найдена, загружаю на CPU...")

    dtype_map = {"bfloat16": torch.bfloat16, "float16": torch.float16, "float32": torch.float32}
    compute_dtype = dtype_map.get(prof["dtype"], torch.float16)
    log(f"Загрузка модели (transformers): {MODEL_PATH} | профиль={prof['label']}")
    if has_cuda and prof["mode"] != "cpu":
        torch.backends.cuda.matmul.allow_tf32 = True
        torch.backends.cudnn.allow_tf32 = True
        try:
            torch.set_float32_matmul_precision("high")
        except Exception:
            pass

    tokenizer = AutoTokenizer.from_pretrained(MODEL_PATH, local_files_only=True)
    kwargs = {"local_files_only": True}
    if prof["mode"] == "cpu":
        kwargs["device_map"] = None
        kwargs["dtype"] = torch.float32
    else:
        kwargs["device_map"] = prof["device_map"]
        kwargs["attn_implementation"] = "sdpa"
        if prof.get("max_memory_gpu_gb"):
            kwargs["max_memory"] = {0: f"{prof['max_memory_gpu_gb']}GiB", "cpu": "24GiB"}
        if prof.get("load_in_4bit"):
            kwargs["quantization_config"] = BitsAndBytesConfig(
                load_in_4bit=True,
                bnb_4bit_quant_type="nf4",
                bnb_4bit_use_double_quant=True,
                bnb_4bit_compute_dtype=compute_dtype,
            )
        elif prof.get("load_in_8bit"):
            kwargs["quantization_config"] = BitsAndBytesConfig(load_in_8bit=True)
        else:
            kwargs["dtype"] = compute_dtype

    try:
        m = AutoModelForCausalLM.from_pretrained(MODEL_PATH, **kwargs)
    except (ImportError, ValueError) as e:
        if "attn_implementation" not in kwargs:
            raise
        log(f"sdpa недоступен ({e}), загружаю со стандартным вниманием")
        kwargs.pop("attn_implementation", None)
        m = AutoModelForCausalLM.from_pretrained(MODEL_PATH, **kwargs)
    m.eval()
    try:
        m.generation_config.use_cache = True
    except Exception:
        pass
    tok, model = tokenizer, m
    active_backend = "transformers"
    active_profile = prof
    dt = time.perf_counter() - t0
    vs = get_vram_stats(force=True)
    used = vs.get("vram_used_gb")
    if used is None and has_cuda:
        used = round(torch.cuda.memory_allocated(0) / (1024 ** 3), 2)
    touch()
    set_state(status="ready", backend="transformers", profile=prof,
              message=f"Загружена · {gpu_label}",
              load_seconds=round(dt, 1), vram_used_gb=used)
    log(f"Модель готова за {dt:.1f} с, VRAM: {used} ГБ")


def load_model():
    global MODEL_PATH
    t0 = time.perf_counter()
    try:
        info = active_model_info()
        if info["path"]:
            MODEL_PATH = info["path"]
        set_state(active_model=info["id"], active_model_label=info["label"])
        hw = detect_hardware()
        if info.get("backend") == "llamacpp":
            _load_model_llamacpp(info, hw, t0)
        else:
            _load_model_transformers(info, hw, t0)
    except Exception as e:
        log("Ошибка загрузки модели:\n" + traceback.format_exc())
        set_state(status="error", message=f"Ошибка загрузки: {e}")


def unload_model():
    """Выгружает модель (llama-server или transformers) из памяти (режим сна)."""
    with model_lock:
        if gen_lock.locked() or generating.get("chat_id") or _pending_gen["n"] > 0:
            return False, "Модель сейчас отвечает"
        with state_lock:
            st = state["status"]
        if st == "loading":
            return False, "Модель ещё загружается"
        if st == "sleeping" or not is_model_loaded():
            return True, "Модель уже спит"
        _release_model_memory()
        _vram_cache["ts"] = 0.0
        set_state(status="sleeping", message="Спит · VRAM освобождена", vram_used_gb=0.0)
        log("Модель выгружена (сон)")
        return True, "Модель выгружена"


def apply_selected_model():
    """Ставит путь модели по сохранённому выбору."""
    global MODEL_PATH, active_backend
    info = active_model_info()
    if info["path"]:
        MODEL_PATH = info["path"]
    active_backend = info.get("backend", "transformers")
    set_state(active_model=info["id"], active_model_label=info["label"], backend=active_backend)
    return info


def _release_model_memory():
    global tok, model
    import gc
    _stop_llama_server()
    model = None
    tok = None
    gc.collect()
    if torch is not None and torch.cuda.is_available():
        try:
            torch.cuda.synchronize()
        except Exception:
            pass
        torch.cuda.empty_cache()
        gc.collect()
        torch.cuda.empty_cache()


def reload_with_profile(new_profile):
    """Меняет hw_profile (например на 'eco') и перезагружает модель при необходимости."""
    with model_lock:
        if gen_lock.locked() or _pending_gen["n"] > 0:
            return False, "Модель сейчас отвечает", 409
        with state_lock:
            st = state["status"]
        if st == "loading":
            return False, "Модель ещё загружается", 409
        with store_lock:
            store["settings"]["hw_profile"] = new_profile
            store["settings"] = sanitize_settings(store["settings"])
            save_store()
        was_loaded = st == "ready" and is_model_loaded()
        if was_loaded or is_model_loaded():
            set_state(status="loading", message="Перезагружаю модель в новом профиле...")
            _release_model_memory()
            load_model()
            with state_lock:
                ok = state["status"] == "ready"
            return ok, (state.get("message") or "Готово"), 200 if ok else 500
        return True, "Профиль сохранён", 200


def switch_model(mid):
    """Переключает модель. Если она загружена — выгружает её из VRAM и загружает выбранную.
    Если модель спит — только запоминает выбор."""
    global MODEL_PATH, active_backend
    target = model_by_id(mid)
    if not target or not target["available"]:
        return False, "Модель не найдена: " + str(mid), 404
    with model_lock:
        if gen_lock.locked() or _pending_gen["n"] > 0:
            return False, "Модель сейчас отвечает", 409
        with state_lock:
            st = state["status"]
        if st == "loading":
            return False, "Модель ещё загружается", 409
        current = selected_model_id()
        if current == mid and os.path.normcase(os.path.abspath(MODEL_PATH)) == os.path.normcase(target["path"]):
            return True, "Уже выбрана: " + target["label"], 200
        was_loaded = st == "ready" and is_model_loaded()
        if was_loaded or is_model_loaded():
            set_state(status="loading", message="Переключаю модель...")
            _release_model_memory()
        with store_lock:
            store["settings"]["model_id"] = mid
            save_store()
        MODEL_PATH = target["path"]
        active_backend = target.get("backend", "transformers")
        set_state(active_model=mid, active_model_label=target["label"], backend=active_backend)
        log(f"Выбрана модель: {target['label']} ({MODEL_PATH}, {active_backend})")
        if was_loaded:
            set_state(status="loading", message="Переключаю модель...")
            load_model()
            with state_lock:
                ok = state["status"] == "ready"
            return ok, ("Загружена: " + target["label"]) if ok else state.get("message", "Ошибка"), 200 if ok else 500
        if st == "sleeping":
            set_state(status="sleeping", message="Спит · выбрана " + target["label"], vram_used_gb=0.0)
        return True, "Выбрана: " + target["label"], 200


def ensure_loaded(timeout=240):
    """Если модель спит — загружает её и ждёт готовности."""
    with state_lock:
        st = state["status"]
    if st == "ready" and is_model_loaded():
        return True
    if st in ("sleeping", "error"):
        with model_lock:
            with state_lock:
                st = state["status"]
            if st in ("sleeping", "error"):
                gpu_short = detect_hardware().get("gpu_short") or "GPU"
                set_state(status="loading", message=f"Загружаю модель на {gpu_short}...")
                threading.Thread(target=load_model, daemon=True).start()
    t0 = time.time()
    while time.time() - t0 < timeout:
        with state_lock:
            st = state["status"]
        if st == "ready" and is_model_loaded():
            return True
        if st == "error":
            return False
        time.sleep(0.2)
    return False

def idle_watcher():
    while True:
        time.sleep(15)
        try:
            mins = int(store["settings"].get("idle_unload_min", 0) or 0)
            if mins <= 0:
                continue
            with state_lock:
                st = state["status"]
            if st != "ready" or gen_lock.locked():
                continue
            if time.time() - last_activity["t"] >= mins * 60:
                log(f"Простой {mins} мин — автовыгрузка модели")
                unload_model()
        except Exception:
            log("Ошибка автовыгрузки:\n" + traceback.format_exc())


def extract_pdf_text(data):
    """Извлекает текст из PDF доступной библиотекой, иначе простым разбором потоков."""
    import io
    for modname in ("pypdf", "PyPDF2"):
        try:
            mod = __import__(modname)
            reader = mod.PdfReader(io.BytesIO(data))
            t = "\n\n".join((pg.extract_text() or "") for pg in reader.pages).strip()
            if t:
                return t, modname
        except ImportError:
            continue
        except Exception as e:
            log(f"{modname} не смог прочитать PDF: {e}")
            break
    try:
        import fitz
        doc = fitz.open(stream=data, filetype="pdf")
        t = "\n\n".join(pg.get_text() for pg in doc).strip()
        if t:
            return t, "fitz"
    except ImportError:
        pass
    except Exception as e:
        log(f"fitz не смог прочитать PDF: {e}")
    # запасной разбор без библиотек: распаковка потоков и текстовые операторы
    import re, zlib
    out = []
    for m in re.finditer(rb"stream\r?\n(.*?)endstream", data, re.S):
        raw = m.group(1)
        try:
            dec = zlib.decompress(raw)
        except Exception:
            try:
                dec = zlib.decompressobj().decompress(raw)
            except Exception:
                dec = raw  # поток без сжатия
        if b"BT" not in dec:
            continue
        for tm in re.finditer(rb"\((?:\\.|[^\\)])*\)\s*(?:Tj|')|\[(.*?)\]\s*TJ", dec, re.S):
            if tm.group(1) is not None:
                parts = re.findall(rb"\((?:\\.|[^\\)])*\)", tm.group(1))
            else:
                parts = [tm.group(0)[:tm.group(0).rfind(b")") + 1]]
            buf = b""
            for pstr in parts:
                buf += pstr[1:-1]
            txt = re.sub(rb"\\([()\\])", rb"\1", buf)
            try:
                out.append(txt.decode("utf-8"))
            except UnicodeDecodeError:
                out.append(txt.decode("cp1251", "replace"))
        out.append("\n")
    text = "".join(out).strip()
    # если шрифты с собственной кодировкой — текст будет мусором
    printable = sum(1 for ch in text if ch.isalnum() or ch.isspace())
    if not text or printable < 0.6 * len(text):
        return "", "none"
    return text, "builtin"


# ---------------------------------------------------------------- universal file parser
MAX_UPLOAD_BYTES = 60 * 1024 * 1024
MAX_EXTRACT_CHARS = 400000   # извлечённый текст хранится целиком; в модель идут только нужные фрагменты
ARCHIVE_MAX_TOTAL = 200 * 1024 * 1024
ARCHIVE_MAX_MEMBER = 20 * 1024 * 1024
ARCHIVE_MAX_FILES = 500


def human_size(n):
    n = float(n or 0)
    for unit in ("Б", "КБ", "МБ", "ГБ"):
        if n < 1024 or unit == "ГБ":
            return (str(int(n)) if unit == "Б" else "{:.1f}".format(n)) + " " + unit
        n /= 1024
    return str(n)


def decode_text_bytes(data):
    """Определяет кодировку текстовых данных: UTF-8 (с BOM и без), UTF-16, cp1251."""
    if data.startswith(b"\xef\xbb\xbf"):
        return data[3:].decode("utf-8", "replace"), "utf-8-sig"
    if data.startswith(b"\xff\xfe"):
        return data[2:].decode("utf-16-le", "replace"), "utf-16"
    if data.startswith(b"\xfe\xff"):
        return data[2:].decode("utf-16-be", "replace"), "utf-16"
    sample = data[:4096]
    if sample and sample.count(b"\x00") > len(sample) // 4:
        even_nulls = sample[0::2].count(0)
        odd_nulls = sample[1::2].count(0)
        enc = "utf-16-be" if even_nulls > odd_nulls else "utf-16-le"
        return data.decode(enc, "replace"), "utf-16"
    try:
        return data.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        pass
    try:
        return data.decode("cp1251"), "cp1251"
    except UnicodeDecodeError:
        return data.decode("cp1251", "replace"), "cp1251"


def _xml_local(tag):
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def _zip_read(z, name, limit=ARCHIVE_MAX_MEMBER):
    info = z.getinfo(name)
    if info.file_size > limit:
        raise ValueError("элемент архива слишком большой")
    return z.read(name)


def _docx_text(data):
    import zipfile, io
    import xml.etree.ElementTree as ET
    z = zipfile.ZipFile(io.BytesIO(data))
    names = z.namelist()

    def para_text(p):
        parts = []
        for node in p.iter():
            t = _xml_local(node.tag)
            if t == "t" and node.text:
                parts.append(node.text)
            elif t == "tab":
                parts.append("\t")
            elif t in ("br", "cr"):
                parts.append("\n")
        return "".join(parts)

    def body_lines(body):
        lines = []
        for child in body:
            tag = _xml_local(child.tag)
            if tag == "p":
                txt = para_text(child)
                style = ""
                for st in child.iter():
                    if _xml_local(st.tag) == "pStyle":
                        style = " ".join(v for k, v in st.attrib.items() if _xml_local(k) == "val")
                        break
                if txt.strip() and style and ("Heading" in style or "heading" in style or "Заголовок" in style or style == "Title"):
                    level = "".join(ch for ch in style if ch.isdigit()) or "1"
                    txt = "#" * min(int(level), 6) + " " + txt
                lines.append(txt)
            elif tag == "tbl":
                for row in child:
                    if _xml_local(row.tag) != "tr":
                        continue
                    cells = []
                    for cell in row:
                        if _xml_local(cell.tag) != "tc":
                            continue
                        cells.append(" ".join(para_text(p).strip() for p in cell.iter() if _xml_local(p.tag) == "p").strip().replace("|", "\\|"))
                    lines.append("| " + " | ".join(cells) + " |")
                lines.append("")
            elif tag == "sdt":
                for p in child.iter():
                    if _xml_local(p.tag) == "p":
                        lines.append(para_text(p))
        return lines

    out = []
    root = ET.fromstring(_zip_read(z, "word/document.xml", 80 * 1024 * 1024))
    body = next((c for c in root if _xml_local(c.tag) == "body"), root)
    out.extend(body_lines(body))
    for extra, title in (("word/footnotes.xml", "Сноски"), ("word/endnotes.xml", "Концевые сноски")):
        if extra in names:
            try:
                r = ET.fromstring(_zip_read(z, extra))
                lines = [para_text(p).strip() for p in r.iter() if _xml_local(p.tag) == "p"]
                lines = [x for x in lines if x and x not in ("", )]
                if lines:
                    out.append("")
                    out.append(title + ":")
                    out.extend(lines)
            except Exception:
                pass
    for n in sorted(names):
        if n.startswith("word/header") or n.startswith("word/footer"):
            try:
                r = ET.fromstring(_zip_read(z, n))
                lines = [para_text(p).strip() for p in r.iter() if _xml_local(p.tag) == "p"]
                lines = [x for x in lines if x]
                if lines:
                    label = "Колонтитул (верхний)" if "header" in n else "Колонтитул (нижний)"
                    out.append("")
                    out.append(label + ": " + " / ".join(lines))
            except Exception:
                pass
    return "\n".join(out).strip(), "docx"


def _col_index(ref):
    letters = "".join(ch for ch in ref if ch.isalpha())
    n = 0
    for ch in letters:
        n = n * 26 + (ord(ch.upper()) - 64)
    return max(n - 1, 0)


def _xlsx_text(data):
    import zipfile, io
    import xml.etree.ElementTree as ET
    z = zipfile.ZipFile(io.BytesIO(data))
    names = set(z.namelist())
    shared = []
    if "xl/sharedStrings.xml" in names:
        root = ET.fromstring(_zip_read(z, "xl/sharedStrings.xml", 80 * 1024 * 1024))
        for si in root:
            if _xml_local(si.tag) != "si":
                continue
            shared.append("".join(t.text or "" for t in si.iter() if _xml_local(t.tag) == "t"))
    sheets = []
    rels = {}
    if "xl/_rels/workbook.xml.rels" in names:
        rr = ET.fromstring(_zip_read(z, "xl/_rels/workbook.xml.rels"))
        for rel in rr:
            target = rel.attrib.get("Target", "")
            if target.startswith("/"):
                target = target[1:]
            elif not target.startswith("xl/"):
                target = "xl/" + target
            rels[rel.attrib.get("Id")] = target
    if "xl/workbook.xml" in names:
        wb = ET.fromstring(_zip_read(z, "xl/workbook.xml"))
        for sh in wb.iter():
            if _xml_local(sh.tag) != "sheet":
                continue
            rid = None
            for k, v in sh.attrib.items():
                if _xml_local(k) == "id":
                    rid = v
            sheets.append((sh.attrib.get("name", "Лист"), rels.get(rid)))
    if not sheets:
        sheets = [(n, n) for n in sorted(names) if n.startswith("xl/worksheets/") and n.endswith(".xml")]
    out = []
    for title, path in sheets:
        if not path or path not in names:
            continue
        root = ET.fromstring(_zip_read(z, path, 80 * 1024 * 1024))
        rows = []
        for row in root.iter():
            if _xml_local(row.tag) != "row":
                continue
            cells = {}
            pos = 0
            for c in row:
                if _xml_local(c.tag) != "c":
                    continue
                idx = _col_index(c.attrib.get("r", "")) if c.attrib.get("r") else pos
                pos = idx + 1
                ctype = c.attrib.get("t", "")
                val = ""
                if ctype == "inlineStr":
                    val = "".join(t.text or "" for t in c.iter() if _xml_local(t.tag) == "t")
                else:
                    v = next((x for x in c if _xml_local(x.tag) == "v"), None)
                    if v is not None and v.text is not None:
                        val = v.text
                        if ctype == "s":
                            try:
                                val = shared[int(val)]
                            except Exception:
                                pass
                        elif ctype == "b":
                            val = "ИСТИНА" if val == "1" else "ЛОЖЬ"
                cells[idx] = val.replace("\n", " ").replace("|", "\\|")
            if cells:
                width = max(cells) + 1
                rows.append([cells.get(i, "") for i in range(width)])
            if len(rows) >= 5000:
                rows.append(["… лист обрезан после 5000 строк"])
                break
        out.append("## Лист: " + title)
        if rows:
            width = max(len(r) for r in rows)
            rows = [r + [""] * (width - len(r)) for r in rows]
            out.append("| " + " | ".join(rows[0]) + " |")
            out.append("| " + " | ".join(["---"] * width) + " |")
            for r in rows[1:]:
                out.append("| " + " | ".join(r) + " |")
        else:
            out.append("(пустой лист)")
        out.append("")
    return "\n".join(out).strip(), "xlsx"


def _pptx_text(data):
    import zipfile, io, re
    import xml.etree.ElementTree as ET
    z = zipfile.ZipFile(io.BytesIO(data))
    names = z.namelist()

    def num(n):
        m = re.search(r"(\d+)\.xml$", n)
        return int(m.group(1)) if m else 0

    slides = sorted([n for n in names if re.match(r"ppt/slides/slide\d+\.xml$", n)], key=num)

    def slide_content(root):
        table_paras = set()
        tables = []
        for el in root.iter():
            if _xml_local(el.tag) == "tbl":
                for p in el.iter():
                    table_paras.add(id(p))
                for row in el:
                    if _xml_local(row.tag) != "tr":
                        continue
                    cells = []
                    for cell in row:
                        if _xml_local(cell.tag) == "tc":
                            cells.append(" ".join((t.text or "") for t in cell.iter() if _xml_local(t.tag) == "t").strip())
                    tables.append("| " + " | ".join(cells) + " |")
        paras = []
        for p in root.iter():
            if _xml_local(p.tag) == "p" and id(p) not in table_paras:
                txt = "".join((t.text or "") for t in p.iter() if _xml_local(t.tag) == "t").strip()
                if txt:
                    paras.append(txt)
        return paras, tables

    out = []
    for i, s in enumerate(slides, 1):
        root = ET.fromstring(_zip_read(z, s))
        paras, tables = slide_content(root)
        out.append("## Слайд " + str(num(s) or i))
        out.extend(paras)
        out.extend(tables)
        rel = "ppt/slides/_rels/" + s.rsplit("/", 1)[-1] + ".rels"
        if rel in names:
            try:
                rr = ET.fromstring(_zip_read(z, rel))
                for r in rr:
                    tgt = r.attrib.get("Target", "")
                    if "notesSlide" in tgt:
                        npath = "ppt/notesSlides/" + tgt.rsplit("/", 1)[-1]
                        if npath in names:
                            nr = ET.fromstring(_zip_read(z, npath))
                            notes = []
                            for sp in nr.iter():
                                if _xml_local(sp.tag) != "sp":
                                    continue
                                is_body = any(_xml_local(ph.tag) == "ph" and ph.attrib.get("type") == "body" for ph in sp.iter())
                                if is_body:
                                    for p in sp.iter():
                                        if _xml_local(p.tag) == "p":
                                            t = "".join((x.text or "") for x in p.iter() if _xml_local(x.tag) == "t").strip()
                                            if t and not t.isdigit():
                                                notes.append(t)
                            if notes:
                                out.append("Заметки докладчика: " + " ".join(notes))
            except Exception:
                pass
        out.append("")
    return "\n".join(out).strip(), "pptx"


def _odf_text(data, kind):
    import zipfile, io
    import xml.etree.ElementTree as ET
    z = zipfile.ZipFile(io.BytesIO(data))
    root = ET.fromstring(_zip_read(z, "content.xml", 80 * 1024 * 1024))
    out = []

    def text_of(el):
        parts = []
        if el.text:
            parts.append(el.text)
        for ch in el:
            t = _xml_local(ch.tag)
            if t == "s":
                cnt = 1
                for k, v in ch.attrib.items():
                    if _xml_local(k) == "c":
                        cnt = int(v)
                parts.append(" " * cnt)
            elif t == "tab":
                parts.append("\t")
            elif t == "line-break":
                parts.append("\n")
            else:
                parts.append(text_of(ch))
            if ch.tail:
                parts.append(ch.tail)
        return "".join(parts)

    def cell_text(cell):
        return " ".join(text_of(p).strip() for p in cell.iter() if _xml_local(p.tag) in ("p", "h")).strip()

    if kind == "ods":
        for table in root.iter():
            if _xml_local(table.tag) != "table":
                continue
            name = next((v for k, v in table.attrib.items() if _xml_local(k) == "name"), "Лист")
            out.append("## Лист: " + name)
            count = 0
            for row in table:
                if _xml_local(row.tag) != "table-row":
                    continue
                cells = []
                for cell in row:
                    if _xml_local(cell.tag) not in ("table-cell", "covered-table-cell"):
                        continue
                    crep = 1
                    for k, v in cell.attrib.items():
                        if _xml_local(k) == "number-columns-repeated":
                            crep = int(v)
                    cells.extend([cell_text(cell)] * min(crep, 50))
                while cells and not cells[-1]:
                    cells.pop()
                if not cells:
                    continue
                out.append("| " + " | ".join(c.replace("|", "\\|") for c in cells) + " |")
                count += 1
                if count > 5000:
                    out.append("… лист обрезан")
                    break
            out.append("")
        return "\n".join(out).strip(), kind

    table_ps = set()
    for tbl in root.iter():
        if _xml_local(tbl.tag) == "table":
            for p in tbl.iter():
                table_ps.add(id(p))
    slide_no = 0
    for el in root.iter():
        t = _xml_local(el.tag)
        if kind == "odp" and t == "page":
            slide_no += 1
            out.append("## Слайд " + str(slide_no))
        if t in ("h", "p") and id(el) not in table_ps:
            txt = text_of(el)
            if t == "h" and txt.strip():
                lvl = 1
                for k, v in el.attrib.items():
                    if _xml_local(k) == "outline-level":
                        lvl = int(v)
                txt = "#" * min(lvl, 6) + " " + txt
            out.append(txt)
        elif t == "table":
            for row in el:
                if _xml_local(row.tag) == "table-row":
                    cells = [cell_text(c) for c in row if _xml_local(c.tag) == "table-cell"]
                    out.append("| " + " | ".join(cells) + " |")
    return "\n".join(out).strip(), kind


def html_to_text(raw):
    import re, html as htmlmod
    raw = re.sub(r"(?is)<(script|style|noscript)[^>]*>.*?</\1>", " ", raw)
    raw = re.sub(r"(?i)<br\s*/?>", "\n", raw)
    raw = re.sub(r"(?i)</(p|div|h[1-6]|li|tr|table|section|article|header|footer|blockquote|pre)>", "\n", raw)
    raw = re.sub(r"(?i)</t[dh]>", " | ", raw)
    raw = re.sub(r"<[^>]+>", "", raw)
    raw = htmlmod.unescape(raw)
    raw = re.sub(r"[ \t]+\n", "\n", raw)
    raw = re.sub(r"\n{3,}", "\n\n", raw)
    return raw.strip()


def _epub_text(data):
    import zipfile, io
    import xml.etree.ElementTree as ET
    z = zipfile.ZipFile(io.BytesIO(data))
    names = z.namelist()
    order = []
    try:
        container = ET.fromstring(_zip_read(z, "META-INF/container.xml"))
        opf = next(v for el in container.iter() for k, v in el.attrib.items() if _xml_local(k) == "full-path")
        base = opf.rsplit("/", 1)[0] + "/" if "/" in opf else ""
        pkg = ET.fromstring(_zip_read(z, opf))
        manifest = {}
        spine = []
        for el in pkg.iter():
            t = _xml_local(el.tag)
            if t == "item":
                manifest[el.attrib.get("id")] = el.attrib.get("href")
            elif t == "itemref":
                spine.append(el.attrib.get("idref"))
        for sid in spine:
            href = manifest.get(sid)
            if href:
                order.append(base + href.split("#")[0])
    except Exception:
        order = []
    if not order:
        order = sorted(n for n in names if n.lower().endswith((".xhtml", ".html", ".htm")))
    out = []
    for n in order:
        if n in names:
            raw, _ = decode_text_bytes(_zip_read(z, n))
            out.append(html_to_text(raw))
    return "\n\n".join(x for x in out if x.strip()).strip(), "epub"


def _fb2_text(data):
    import zipfile, io, re
    import xml.etree.ElementTree as ET
    if data[:2] == b"PK":
        z = zipfile.ZipFile(io.BytesIO(data))
        inner = next((n for n in z.namelist() if n.lower().endswith(".fb2")), None)
        if inner:
            data = _zip_read(z, inner, 80 * 1024 * 1024)
    head = data[:300].decode("ascii", "ignore").lower()
    if "windows-1251" in head or "cp1251" in head:
        text = data.decode("cp1251", "replace")
    else:
        text, _ = decode_text_bytes(data)
    text = text.lstrip("\ufeff")
    text = re.sub(r"<\?xml[^>]*\?>", "", text, count=1)
    root = ET.fromstring(text.encode("utf-8"))
    out = []
    for body in root.iter():
        if _xml_local(body.tag) != "body":
            continue
        for el in body.iter():
            t = _xml_local(el.tag)
            if t in ("p", "v", "subtitle", "text-author"):
                s = "".join(el.itertext()).strip()
                if s:
                    out.append(s)
    return "\n".join(out).strip(), "fb2"


def _rtf_text(data):
    import re
    text = data.decode("latin-1")
    # убираем служебные группы: таблицы шрифтов, цветов, стилей, списков
    skip_heads = ("\\fonttbl", "\\colortbl", "\\stylesheet", "\\info", "\\listtable",
                  "\\listoverridetable", "\\rsidtbl", "\\generator", "\\*", "\\pict", "\\themedata", "\\colorschememapping")
    out_chars = []
    i = 0
    depth_skip = 0
    while i < len(text):
        ch = text[i]
        if ch == "{" and depth_skip == 0:
            j = i + 1
            head = text[j:j + 24]
            if any(head.startswith(h) for h in skip_heads):
                depth_skip = 1
                i += 1
                continue
        if depth_skip:
            if ch == chr(92) and i + 1 < len(text):
                i += 2
                continue
            if ch == "{":
                depth_skip += 1
            elif ch == "}":
                depth_skip -= 1
            i += 1
            continue
        out_chars.append(ch)
        i += 1
    text = "".join(out_chars)

    def uni(m):
        n = int(m.group(1))
        if n < 0:
            n += 65536
        return chr(n)
    text = re.sub(r"\\u(-?\d+)(?:\\'[0-9a-fA-F]{2}|[^\\{}\s])?", uni, text)

    def hexch(m):
        b = bytes([int(m.group(1), 16)])
        try:
            return b.decode("cp1251")
        except Exception:
            return b.decode("latin-1")
    text = re.sub(r"\\'([0-9a-fA-F]{2})", hexch, text)
    for _ in range(3):
        text = re.sub(r"\{\\\*[^{}]*\}", "", text)
    text = re.sub(r"\\par[d]?\b", "\n", text)
    text = re.sub(r"\\line\b", "\n", text)
    text = re.sub(r"\\tab\b", "\t", text)
    text = re.sub(r"\\[a-zA-Z]+-?\d* ?", "", text)
    text = text.replace("\\{", "{").replace("\\}", "}").replace("\\\\", "\\")
    text = text.replace("{", "").replace("}", "")
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip(), "rtf"


def _cfb_streams(data):
    """Минимальный разбор OLE Compound File: возвращает {имя потока: bytes}."""
    import struct
    if not data.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
        raise ValueError("not ole")
    sector_shift = struct.unpack_from("<H", data, 30)[0]
    mini_shift = struct.unpack_from("<H", data, 32)[0]
    sector_size = 1 << sector_shift
    mini_size = 1 << mini_shift
    num_fat = struct.unpack_from("<I", data, 44)[0]
    first_dir = struct.unpack_from("<I", data, 48)[0]
    mini_cutoff = struct.unpack_from("<I", data, 56)[0]
    first_minifat = struct.unpack_from("<I", data, 60)[0]
    num_minifat = struct.unpack_from("<I", data, 64)[0]
    first_difat = struct.unpack_from("<I", data, 68)[0]
    num_difat = struct.unpack_from("<I", data, 72)[0]
    ENDOFCHAIN = 0xFFFFFFFE
    FREESECT = 0xFFFFFFFF

    def sector(n):
        off = 512 + n * sector_size
        return data[off:off + sector_size]

    difat = list(struct.unpack_from("<109I", data, 76))
    difat = [x for x in difat if x != FREESECT]
    sec = first_difat
    seen = set()
    per = sector_size // 4 - 1
    while sec not in (ENDOFCHAIN, FREESECT) and sec not in seen and len(seen) < num_difat + 2:
        seen.add(sec)
        vals = struct.unpack_from("<%dI" % (sector_size // 4), sector(sec), 0)
        difat.extend(x for x in vals[:per] if x != FREESECT)
        sec = vals[per]
    fat = []
    for fs in difat[:num_fat] if num_fat else difat:
        blob = sector(fs)
        if len(blob) < sector_size:
            break
        fat.extend(struct.unpack_from("<%dI" % (sector_size // 4), blob, 0))

    def chain(start, table):
        out = []
        cur = start
        guard = set()
        while cur not in (ENDOFCHAIN, FREESECT) and cur < len(table) and cur not in guard:
            guard.add(cur)
            out.append(cur)
            cur = table[cur]
        return out

    dir_data = b"".join(sector(n) for n in chain(first_dir, fat))
    entries = []
    for off in range(0, len(dir_data) - 127, 128):
        nlen = struct.unpack_from("<H", dir_data, off + 64)[0]
        typ = dir_data[off + 66]
        if typ not in (1, 2, 5) or nlen < 2:
            continue
        name = dir_data[off:off + nlen - 2].decode("utf-16-le", "ignore")
        start = struct.unpack_from("<I", dir_data, off + 116)[0]
        size = struct.unpack_from("<Q", dir_data, off + 120)[0]
        if sector_size == 512:
            size = size & 0xFFFFFFFF
        entries.append((name, typ, start, size))

    minifat = []
    if num_minifat and first_minifat not in (ENDOFCHAIN, FREESECT):
        blob = b"".join(sector(n) for n in chain(first_minifat, fat))
        minifat = list(struct.unpack_from("<%dI" % (len(blob) // 4), blob, 0))
    root = next((e for e in entries if e[1] == 5), None)
    ministream = b""
    if root:
        ministream = b"".join(sector(n) for n in chain(root[2], fat))[:root[3]]

    streams = {}
    for name, typ, start, size in entries:
        if typ != 2:
            continue
        if size < mini_cutoff:
            parts = []
            for n in chain(start, minifat):
                parts.append(ministream[n * mini_size:(n + 1) * mini_size])
            blob = b"".join(parts)
        else:
            blob = b"".join(sector(n) for n in chain(start, fat))
        streams[name] = blob[:size]
    return streams


def _doc_piece_text(streams):
    import struct
    wd = streams.get("WordDocument")
    if not wd or len(wd) < 0x1AA:
        return None
    flags = struct.unpack_from("<H", wd, 0x0A)[0]
    table_name = "1Table" if flags & 0x0200 else "0Table"
    table = streams.get(table_name) or streams.get("1Table") or streams.get("0Table")
    if not table:
        return None
    fc_clx, lcb_clx = struct.unpack_from("<II", wd, 0x01A2)
    clx = table[fc_clx:fc_clx + lcb_clx]
    pos = 0
    while pos < len(clx) and clx[pos] == 0x01:
        cb = struct.unpack_from("<H", clx, pos + 1)[0]
        pos += 3 + cb
    if pos >= len(clx) or clx[pos] != 0x02:
        return None
    lcb = struct.unpack_from("<I", clx, pos + 1)[0]
    plc = clx[pos + 5:pos + 5 + lcb]
    n = (len(plc) - 4) // 12
    if n <= 0:
        return None
    cps = struct.unpack_from("<%dI" % (n + 1), plc, 0)
    out = []
    for i in range(n):
        pcd_off = 4 * (n + 1) + i * 8
        fc = struct.unpack_from("<I", plc, pcd_off + 2)[0]
        count = cps[i + 1] - cps[i]
        if count <= 0 or count > 10_000_000:
            continue
        if fc & 0x40000000:
            start = (fc & 0x3FFFFFFF) // 2
            raw = wd[start:start + count]
            out.append(raw.decode("cp1252", "replace"))
        else:
            start = fc & 0x3FFFFFFF
            raw = wd[start:start + count * 2]
            out.append(raw.decode("utf-16-le", "replace"))
    text = "".join(out)
    text = text.replace("\r", "\n").replace("\x07", "\t").replace("\x0b", "\n").replace("\x0c", "\n")
    text = "".join(ch for ch in text if ch in "\n\t" or ord(ch) >= 32)
    return text.strip()


def _biff_string(buf, pos, cch=None, continued=None):
    """Читает XLUnicodeString. Возвращает (строка, новая позиция)."""
    import struct
    if cch is None:
        cch = struct.unpack_from("<H", buf, pos)[0]
        pos += 2
    flags = buf[pos]
    pos += 1
    rich = 0
    ext = 0
    if flags & 0x08:
        rich = struct.unpack_from("<H", buf, pos)[0]
        pos += 2
    if flags & 0x04:
        ext = struct.unpack_from("<I", buf, pos)[0]
        pos += 4
    wide = bool(flags & 0x01)
    chars = []
    left = cch
    while left > 0:
        if pos >= len(buf):
            break
        if wide:
            take = min(left, (len(buf) - pos) // 2)
            chars.append(buf[pos:pos + take * 2].decode("utf-16-le", "replace"))
            pos += take * 2
        else:
            take = min(left, len(buf) - pos)
            chars.append(buf[pos:pos + take].decode("latin-1"))
            pos += take
        left -= take
        if left > 0:
            break
    pos += rich * 4 + ext
    return "".join(chars), pos


def _xls_text(streams):
    import struct
    wb = streams.get("Workbook") or streams.get("Book")
    if not wb:
        return None
    records = []
    pos = 0
    while pos + 4 <= len(wb):
        rtype, rlen = struct.unpack_from("<HH", wb, pos)
        records.append((rtype, wb[pos + 4:pos + 4 + rlen]))
        pos += 4 + rlen
    sheets = []
    sst = []
    cells = {}  # sheet index -> list of (row, col, value)
    sheet_names = []
    current = -1
    i = 0
    bof_seen = 0
    while i < len(records):
        rtype, body = records[i]
        if rtype == 0x0085 and len(body) >= 8:
            cch = body[6]
            flags = body[7]
            raw = body[8:]
            name = raw[:cch * 2].decode("utf-16-le", "replace") if flags & 1 else raw[:cch].decode("latin-1")
            sheet_names.append(name)
        elif rtype == 0x00FC:
            blob = body
            j = i + 1
            conts = []
            while j < len(records) and records[j][0] == 0x003C:
                conts.append(records[j][1])
                j += 1
            sst = _parse_sst(blob, conts)
            i = j - 1
        elif rtype == 0x0809:
            if len(body) >= 4 and struct.unpack_from("<H", body, 2)[0] == 0x0010:
                current += 1
                cells.setdefault(current, [])
        elif current >= 0 and rtype == 0x00FD and len(body) >= 10:
            row, col = struct.unpack_from("<HH", body, 0)
            idx = struct.unpack_from("<I", body, 6)[0]
            val = sst[idx] if idx < len(sst) else ""
            cells[current].append((row, col, val))
        elif current >= 0 and rtype == 0x0204 and len(body) >= 8:
            row, col = struct.unpack_from("<HH", body, 0)
            try:
                val, _ = _biff_string(body, 6)
            except Exception:
                val = ""
            cells[current].append((row, col, val))
        elif current >= 0 and rtype == 0x0203 and len(body) >= 14:
            row, col = struct.unpack_from("<HH", body, 0)
            num = struct.unpack_from("<d", body, 6)[0]
            cells[current].append((row, col, _fmt_num(num)))
        elif current >= 0 and rtype == 0x027E and len(body) >= 10:
            row, col = struct.unpack_from("<HH", body, 0)
            cells[current].append((row, col, _fmt_num(_rk(struct.unpack_from("<I", body, 6)[0]))))
        elif current >= 0 and rtype == 0x00BD and len(body) >= 6:
            row, col_first = struct.unpack_from("<HH", body, 0)
            col_last = struct.unpack_from("<H", body, len(body) - 2)[0]
            p = 4
            for col in range(col_first, col_last + 1):
                if p + 6 > len(body) - 2:
                    break
                rk = struct.unpack_from("<I", body, p + 2)[0]
                cells[current].append((row, col, _fmt_num(_rk(rk))))
                p += 6
        elif current >= 0 and rtype == 0x0006 and len(body) >= 14:
            row, col = struct.unpack_from("<HH", body, 0)
            # formula cached result
            if body[12:14] == b"\xff\xff":
                pass
            else:
                num = struct.unpack_from("<d", body, 6)[0]
                cells[current].append((row, col, _fmt_num(num)))
        i += 1
    if not cells:
        return None
    out = []
    for si in sorted(cells):
        name = sheet_names[si] if si < len(sheet_names) else "Лист " + str(si + 1)
        out.append("### Лист: " + name)
        rows = {}
        for row, col, val in cells[si]:
            rows.setdefault(row, {})[col] = val
        for row in sorted(rows):
            cols = rows[row]
            width = max(cols) + 1
            out.append("\t".join(str(cols.get(c, "")) for c in range(width)).rstrip())
    return "\n".join(out).strip()


def _fmt_num(num):
    if num == int(num) and abs(num) < 1e15:
        return str(int(num))
    return ("%.10g" % num)


def _rk(v):
    import struct
    if v & 0x02:
        num = float(v >> 2 if v < 0x80000000 else (v >> 2) - (1 << 30))
        if v & 0x80000000:
            num = float((v >> 2) - (1 << 30))
        else:
            num = float(v >> 2)
    else:
        num = struct.unpack("<d", struct.pack("<II", 0, v & 0xFFFFFFFC))[0]
    if v & 0x01:
        num /= 100.0
    return num


def _parse_sst(blob, conts):
    import struct
    if len(blob) < 8:
        return []
    unique = struct.unpack_from("<I", blob, 4)[0]
    chunks = [blob] + list(conts)
    ci = 0
    pos = 8
    strings = []

    def advance_chunk():
        nonlocal ci, pos
        ci += 1
        pos = 0
        return ci < len(chunks)

    for _ in range(min(unique, 200000)):
        while ci < len(chunks) and pos >= len(chunks[ci]):
            if not advance_chunk():
                return strings
        if ci >= len(chunks):
            break
        buf = chunks[ci]
        if pos + 3 > len(buf):
            # header split is rare; stop
            break
        cch = struct.unpack_from("<H", buf, pos)[0]
        pos += 2
        flags = buf[pos]
        pos += 1
        rich = ext = 0
        if flags & 0x08:
            if pos + 2 > len(buf):
                break
            rich = struct.unpack_from("<H", buf, pos)[0]
            pos += 2
        if flags & 0x04:
            if pos + 4 > len(buf):
                break
            ext = struct.unpack_from("<I", buf, pos)[0]
            pos += 4
        wide = bool(flags & 0x01)
        chars = []
        left = cch
        while left > 0:
            if pos >= len(chunks[ci]):
                if not advance_chunk():
                    break
                if pos < len(chunks[ci]):
                    wide = bool(chunks[ci][pos] & 0x01)
                    pos += 1
                continue
            buf = chunks[ci]
            if wide:
                take = min(left, (len(buf) - pos) // 2)
                chars.append(buf[pos:pos + take * 2].decode("utf-16-le", "replace"))
                pos += take * 2
            else:
                take = min(left, len(buf) - pos)
                chars.append(buf[pos:pos + take].decode("latin-1"))
                pos += take
            left -= take
        # skip rich/ext, possibly across continues
        skip = rich * 4 + ext
        while skip > 0 and ci < len(chunks):
            avail = len(chunks[ci]) - pos
            if avail <= 0:
                if not advance_chunk():
                    break
                continue
            step = min(skip, avail)
            pos += step
            skip -= step
        strings.append("".join(chars))
    return strings


def _ole_text(data, ext):
    """Старые .doc/.xls/.ppt: сначала структурный разбор, иначе читаемые строки из OLE-контейнера."""
    import re
    try:
        streams = _cfb_streams(data)
    except Exception:
        streams = None
    if streams and ext == ".doc":
        try:
            text = _doc_piece_text(streams)
        except Exception:
            text = None
        if text:
            return text, "doc", ""
    if streams and ext == ".xls":
        try:
            text = _xls_text(streams)
        except Exception:
            text = None
        if text:
            return text, "xls", ""
    pieces = []
    for m in re.finditer(rb"(?:[\x09\x0a\x0d\x20-\x7e\x80-\xff][\x00-\x04]|[\x00-\xff][\x04]){6,}", data):
        pieces.append(m.group(0).decode("utf-16-le", "ignore"))
    for m in re.finditer(rb"[\x09\x0a\x0d\x20-\x7e\xc0-\xff\xa8\xb8\xab\xbb\x96\x97\x85]{8,}", data):
        pieces.append(m.group(0).decode("cp1251", "ignore"))
    cleaned = []
    seen = set()
    junk = ("Microsoft", "Times New Roman", "Calibri", "Arial", "Root Entry", "SummaryInformation",
            "DocumentSummaryInformation", "WordDocument", "CompObj", "Normal.dot", "KSOProductBuildVer",
            "WpsCustomData", "PowerPoint Document", "Current User")
    for s in pieces:
        s = s.replace("\r", "\n").strip()
        if len(s) < 6 or s in seen:
            continue
        if any(j in s for j in junk):
            continue
        letters = sum(ch.isalpha() for ch in s)
        if letters < 0.5 * len(s):
            continue
        seen.add(s)
        cleaned.append(s)
    text = "\n".join(cleaned).strip()
    note = "Старый бинарный формат " + ext + ": текст извлечён приблизительно, форматирование и порядок фрагментов могут отличаться."
    return text, "ole", note


def _ipynb_text(data):
    import json as _json
    raw, _ = decode_text_bytes(data)
    nb = _json.loads(raw)
    out = []
    for i, cell in enumerate(nb.get("cells", []), 1):
        src = cell.get("source", "")
        if isinstance(src, list):
            src = "".join(src)
        kind = cell.get("cell_type", "")
        if kind == "markdown":
            out.append("### Ячейка " + str(i) + " (Markdown)")
            out.append(src.rstrip())
        elif kind == "code":
            out.append("### Ячейка " + str(i) + " (код)")
            out.append("\x60\x60\x60python\n" + src.rstrip() + "\n\x60\x60\x60")
            outs = []
            for o in cell.get("outputs", []) or []:
                if "text" in o:
                    t = o["text"]
                    outs.append("".join(t) if isinstance(t, list) else str(t))
                elif "data" in o:
                    d = o["data"]
                    if "text/plain" in d:
                        t = d["text/plain"]
                        outs.append("".join(t) if isinstance(t, list) else str(t))
                    else:
                        outs.append("[вывод: " + ", ".join(d.keys()) + "]")
                elif o.get("output_type") == "error":
                    tb = o.get("traceback") or []
                    outs.append("\n".join(tb[-5:]) if tb else o.get("evalue", ""))
            if outs:
                joined = "\n".join(outs).rstrip()
                if len(joined) > 1500:
                    joined = joined[:1500] + "\n… вывод обрезан"
                out.append("Вывод:\n" + joined)
        else:
            out.append(src.rstrip())
        out.append("")
    return "\n".join(out).strip(), "ipynb"


def _sqlite_text(data):
    import sqlite3, tempfile, os as _os
    fd, path = tempfile.mkstemp(suffix=".sqlite")
    try:
        with _os.fdopen(fd, "wb") as f:
            f.write(data)
        con = sqlite3.connect(path)
        try:
            cur = con.cursor()
            tables = cur.execute("SELECT name, sql FROM sqlite_master WHERE type='table' ORDER BY name").fetchall()
            out = ["Таблиц: " + str(len(tables))]
            for name, sql in tables:
                qn = '"' + name.replace('"', '""') + '"'
                out.append("")
                out.append("## Таблица " + name)
                if sql:
                    out.append(sql)
                try:
                    cnt = cur.execute("SELECT COUNT(*) FROM " + qn).fetchone()[0]
                    out.append("Строк: " + str(cnt))
                    q = cur.execute("SELECT * FROM " + qn + " LIMIT 10")
                    cols = [d[0] for d in q.description]
                    rows = q.fetchall()
                    if rows:
                        out.append("| " + " | ".join(cols) + " |")
                        out.append("| " + " | ".join(["---"] * len(cols)) + " |")
                        for r in rows:
                            vals = []
                            for v in r:
                                if isinstance(v, bytes):
                                    vals.append("<blob " + str(len(v)) + " байт>")
                                else:
                                    vals.append(str(v).replace("\n", " ").replace("|", "\\|")[:200] if v is not None else "")
                            out.append("| " + " | ".join(vals) + " |")
                except Exception as e:
                    out.append("Не удалось прочитать таблицу: " + str(e))
            views = cur.execute("SELECT name FROM sqlite_master WHERE type='view' ORDER BY name").fetchall()
            if views:
                out.append("")
                out.append("Представления: " + ", ".join(v[0] for v in views))
            return "\n".join(out).strip(), "sqlite"
        finally:
            con.close()
    finally:
        try:
            _os.remove(path)
        except Exception:
            pass


def _csv_text(data, delim):
    import csv, io
    text, enc = decode_text_bytes(data)
    rows = list(csv.reader(io.StringIO(text), delimiter=delim))
    if not rows:
        return "", "csv"
    width = max(len(r) for r in rows[:2000])
    out = []
    for i, r in enumerate(rows[:2000]):
        r = [c.replace("|", "\\|").replace("\n", " ") for c in r] + [""] * (width - len(r))
        out.append("| " + " | ".join(r) + " |")
        if i == 0:
            out.append("| " + " | ".join(["---"] * width) + " |")
    if len(rows) > 2000:
        out.append("… показаны первые 2000 строк из " + str(len(rows)))
    return "\n".join(out), "csv/" + enc


TEXT_EXTS = {
    ".txt", ".md", ".markdown", ".rst", ".log", ".json", ".jsonl", ".ndjson", ".xml", ".yaml", ".yml",
    ".toml", ".ini", ".cfg", ".conf", ".sql", ".py", ".pyw", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".cpp", ".cc",
    ".cxx", ".c", ".h", ".hpp", ".cs", ".java", ".kt", ".go", ".rs", ".php", ".rb", ".sh", ".bash", ".ps1", ".bat", ".cmd",
    ".css", ".scss", ".less", ".tex", ".lua", ".r", ".swift", ".dart", ".pl", ".vb", ".asm", ".s", ".gradle", ".cmake",
    ".mk", ".env", ".srt", ".vtt", ".svg", ".vue", ".scala", ".pas",
}


def _looks_text(data):
    if not data:
        return True
    sample = data[:8192]
    if b"\x00" in sample:
        return sample.count(b"\x00") > len(sample) // 4
    bad = sum(1 for b in sample if b < 9 or (13 < b < 32))
    return bad < 0.05 * len(sample)


def _archive_text(data, name, depth=0):
    import zipfile, tarfile, gzip, io, os as _os
    entries = []
    extracted = []
    total = 0
    lower = (name or "").lower()
    bomb = False

    def handle_member(fname, size, reader):
        nonlocal total
        entries.append((fname, size))
        if depth >= 1 or len(extracted) >= 40 or bomb:
            return
        base = fname.lower()
        ext = _os.path.splitext(base)[1]
        interesting = ext in TEXT_EXTS or ext in (".docx", ".xlsx", ".pptx", ".odt", ".ods", ".odp", ".html", ".htm",
                                                   ".pdf", ".ipynb", ".rtf", ".epub", ".fb2", ".csv", ".tsv")
        if not interesting or size > 2 * 1024 * 1024:
            return
        if total + size > ARCHIVE_MAX_TOTAL:
            return
        try:
            content = reader()
        except Exception:
            return
        total += len(content)
        try:
            res = parse_file_bytes(fname, content, depth=depth + 1)
            if res.get("text"):
                extracted.append("### " + fname + "\n" + res["text"][:8000])
        except Exception:
            pass

    if data[:2] == b"PK":
        z = zipfile.ZipFile(io.BytesIO(data))
        infos = z.infolist()
        declared = sum(i.file_size for i in infos)
        bomb = declared > ARCHIVE_MAX_TOTAL or (declared > 50 * 1024 * 1024 and declared / max(len(data), 1) > 200)
        for info in infos[:ARCHIVE_MAX_FILES]:
            if info.is_dir():
                continue
            handle_member(info.filename, info.file_size, lambda info=info: _zip_read(z, info.filename))
        kind = "zip"
    elif data[:2] == b"\x1f\x8b" and not lower.endswith((".tar.gz", ".tgz")):
        import zlib
        d = zlib.decompressobj(16 + zlib.MAX_WBITS)
        raw = d.decompress(data, ARCHIVE_MAX_MEMBER)
        if raw[257:262] == b"ustar":
            return _archive_text(raw, lower + ".tar", depth)
        inner = _os.path.basename(lower)
        inner = inner[:-3] if inner.endswith(".gz") else (inner or "содержимое")
        entries.append((inner, len(raw)))
        res = parse_file_bytes(inner, raw, depth=depth + 1)
        if res.get("text"):
            extracted.append("### " + inner + "\n" + res["text"][:20000])
        kind = "gz"
    else:
        tf = tarfile.open(fileobj=io.BytesIO(data), mode="r:*")
        for m in tf.getmembers()[:ARCHIVE_MAX_FILES]:
            if not m.isfile():
                continue
            handle_member(m.name, m.size, lambda m=m: tf.extractfile(m).read(ARCHIVE_MAX_MEMBER))
        kind = "tar"
    out = ["Файлов в архиве: " + str(len(entries)), ""]
    for fname, size in entries:
        out.append("- " + fname + " (" + human_size(size) + ")")
    if len(entries) >= ARCHIVE_MAX_FILES:
        out.append("… показаны первые " + str(ARCHIVE_MAX_FILES) + " файлов")
    if bomb:
        out.append("")
        out.append("Архив похож на zip-bomb (слишком большое распакованное содержимое), содержимое файлов не извлекалось.")
    if extracted:
        out.append("")
        out.append("## Содержимое текстовых файлов")
        out.extend(extracted)
    return "\n".join(out).strip(), kind


IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".ico", ".tiff", ".tif"}


def _image_text(data, name):
    import io
    lines = []
    try:
        from PIL import Image, ExifTags
        img = Image.open(io.BytesIO(data))
        lines.append("Изображение: " + name)
        lines.append("Формат: " + str(img.format))
        lines.append("Размер: " + str(img.width) + "×" + str(img.height) + " px")
        lines.append("Цветовой режим: " + str(img.mode))
        try:
            exif = img.getexif()
            items = []
            for k, v in exif.items():
                tag = ExifTags.TAGS.get(k, str(k))
                if tag in ("MakerNote", "UserComment", "PrintImageMatching"):
                    continue
                sv = str(v)
                if len(sv) > 120:
                    sv = sv[:120] + "…"
                items.append(str(tag) + ": " + sv)
            if items:
                lines.append("EXIF: " + "; ".join(items[:25]))
        except Exception:
            pass
        if getattr(img, "n_frames", 1) > 1:
            lines.append("Кадров: " + str(img.n_frames))
    except Exception as e:
        lines.append("Изображение: " + name + " (не удалось прочитать метаданные: " + str(e) + ")")
    lines.append("")
    lines.append("Примечание: это изображение. Для анализа содержимого выберите Vision-модель (например, Qwen2.5-VL-3B Vision).")
    return "\n".join(lines), "image"


def _binary_text(data, name):
    import hashlib, re
    sigs = [
        (b"MZ", "исполняемый файл Windows (PE)"),
        (b"\x7fELF", "исполняемый файл ELF"),
        (b"%PDF", "PDF"),
        (b"PK", "ZIP-контейнер"),
        (b"\xd0\xcf\x11\xe0", "OLE-контейнер Microsoft Office"),
        (b"SQLite format 3", "база SQLite"),
        (b"Rar!", "архив RAR"),
        (b"7z\xbc\xaf\x27\x1c", "архив 7z"),
    ]
    kind = "неизвестный бинарный файл"
    for sig, label in sigs:
        if data.startswith(sig):
            kind = label
            break
    lines = [
        "Файл: " + name,
        "Тип: " + kind,
        "Размер: " + human_size(len(data)),
        "SHA-256: " + hashlib.sha256(data).hexdigest(),
        "Первые байты: " + " ".join("{:02x}".format(b) for b in data[:32]),
    ]
    if data.startswith(b"MZ") and len(data) > 0x40:
        pe = int.from_bytes(data[0x3C:0x40], "little")
        if 0 < pe < len(data) - 6 and data[pe:pe + 4] == b"PE\x00\x00":
            machine = int.from_bytes(data[pe + 4:pe + 6], "little")
            lines.append("PE machine: " + {0x14C: "x86", 0x8664: "x64", 0xAA64: "ARM64"}.get(machine, hex(machine)))
    if (name or "").lower().endswith(".stl") and len(data) >= 84 and not data.startswith(b"solid"):
        lines.append("Треугольников: " + str(int.from_bytes(data[80:84], "little")))
    strings = []
    for m in re.finditer(rb"[\x20-\x7e]{6,}", data[:5 * 1024 * 1024]):
        strings.append(m.group(0).decode("ascii"))
        if len(strings) >= 150:
            break
    for m in re.finditer(rb"(?:[\x20-\x7e\xc0-\xff][\x04]){6,}", data[:5 * 1024 * 1024]):
        try:
            strings.append(m.group(0).decode("utf-16-le"))
        except Exception:
            pass
        if len(strings) >= 250:
            break
    if strings:
        lines.append("")
        lines.append("Читаемые строки (фрагмент):")
        lines.extend("- " + s.strip()[:200] for s in strings[:250] if s.strip())
    lines.append("")
    lines.append("Примечание: это бинарный файл, показаны только служебные сведения и найденные строки.")
    return "\n".join(lines), "binary"


def _pdf_objects(data):
    """Собирает объекты PDF: обычные и внутри объектных потоков (/ObjStm)."""
    import re, zlib
    objs = {}

    def inflate(raw):
        try:
            return zlib.decompress(raw)
        except Exception:
            try:
                return zlib.decompressobj().decompress(raw)
            except Exception:
                return raw

    for m in re.finditer(rb"(?<!\d)(\d+)\s+(\d+)\s+obj\b(.*?)endobj", data, re.S):
        num = int(m.group(1))
        body = m.group(3)
        sm = re.search(rb"stream\r?\n(.*?)endstream", body, re.S)
        stream = None
        head = body
        if sm:
            head = body[:sm.start()]
            stream = sm.group(1)
            if b"/FlateDecode" in head:
                stream = inflate(stream)
        objs[num] = (head, stream)
    # объектные потоки
    for num, (head, stream) in list(objs.items()):
        if stream is None or b"/ObjStm" not in head:
            continue
        try:
            n = int(re.search(rb"/N\s+(\d+)", head).group(1))
            first = int(re.search(rb"/First\s+(\d+)", head).group(1))
            header = stream[:first].split()
            for i in range(n):
                onum = int(header[2 * i])
                off = int(header[2 * i + 1])
                end = first + int(header[2 * i + 3]) if i + 1 < n else len(stream)
                objs.setdefault(onum, (stream[first + off:end], None))
        except Exception:
            continue
    return objs


def _pdf_cmap_parse(dec):
    import re
    cmap = {}
    width = 1
    cs = re.search(rb"begincodespacerange(.*?)endcodespacerange", dec, re.S)
    if cs:
        hs = re.findall(rb"<([0-9A-Fa-f]+)>", cs.group(1))
        if hs:
            width = max(1, len(hs[0]) // 2)
    for blk in re.finditer(rb"beginbfchar(.*?)endbfchar", dec, re.S):
        for a, b in re.findall(rb"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", blk.group(1)):
            try:
                cmap[bytes.fromhex(a.decode())] = bytes.fromhex(b.decode()).decode("utf-16-be", "ignore")
            except Exception:
                pass
    for blk in re.finditer(rb"beginbfrange(.*?)endbfrange", dec, re.S):
        body = blk.group(1)
        for a, b, c in re.findall(rb"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", body):
            try:
                start, end = int(a, 16), int(b, 16)
                w = len(a) // 2
                base_bytes = bytes.fromhex(c.decode())
                if end - start > 65535:
                    continue
                if len(base_bytes) == 2:
                    base = int.from_bytes(base_bytes, "big")
                    for i in range(end - start + 1):
                        cmap[(start + i).to_bytes(w, "big")] = chr(base + i)
                else:
                    prefix = base_bytes[:-2]
                    base = int.from_bytes(base_bytes[-2:], "big")
                    for i in range(end - start + 1):
                        cmap[(start + i).to_bytes(w, "big")] = (prefix + (base + i).to_bytes(2, "big")).decode("utf-16-be", "ignore")
            except Exception:
                pass
        for a, b, arr in re.findall(rb"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*\[(.*?)\]", body, re.S):
            try:
                start = int(a, 16)
                w = len(a) // 2
                for i, h in enumerate(re.findall(rb"<([0-9A-Fa-f]+)>", arr)):
                    cmap[(start + i).to_bytes(w, "big")] = bytes.fromhex(h.decode()).decode("utf-16-be", "ignore")
            except Exception:
                pass
    return cmap, width


def _pdf_unescape_literal(b):
    import re
    out = bytearray()
    i = 0
    while i < len(b):
        c = b[i]
        if c == 0x5C and i + 1 < len(b):
            n = b[i + 1]
            mp = {0x6E: 10, 0x72: 13, 0x74: 9, 0x62: 8, 0x66: 12, 0x28: 40, 0x29: 41, 0x5C: 92}
            if n in mp:
                out.append(mp[n]); i += 2; continue
            m = re.match(rb"[0-7]{1,3}", b[i + 1:i + 4])
            if m:
                out.append(int(m.group(0), 8) & 0xFF); i += 1 + len(m.group(0)); continue
            if n in (10, 13):
                i += 2; continue
            out.append(n); i += 2; continue
        out.append(c); i += 1
    return bytes(out)


def extract_pdf_builtin(data):
    """Разбор PDF без библиотек: потоки FlateDecode, шрифты и их карты ToUnicode."""
    import re
    objs = _pdf_objects(data)

    def resolve_dict_fonts(res_body):
        fonts = {}
        m = re.search(rb"/Font\s*(\d+)\s+0\s+R", res_body)
        fdict = None
        if m and int(m.group(1)) in objs:
            fdict = objs[int(m.group(1))][0]
        else:
            m2 = re.search(rb"/Font\s*<<(.*?)>>", res_body, re.S)
            if m2:
                fdict = m2.group(1)
        if fdict is None:
            return fonts
        for name, num in re.findall(rb"/([^\s/<>\[\]]+)\s+(\d+)\s+0\s+R", fdict):
            fobj = objs.get(int(num))
            if not fobj:
                continue
            tu = re.search(rb"/ToUnicode\s+(\d+)\s+0\s+R", fobj[0])
            cmap, width = {}, 1
            if tu and int(tu.group(1)) in objs and objs[int(tu.group(1))][1]:
                cmap, width = _pdf_cmap_parse(objs[int(tu.group(1))][1])
            fonts[name.decode("latin-1")] = (cmap, width)
        return fonts

    pages = []
    for num, (head, stream) in objs.items():
        if re.search(rb"/Type\s*/Page\b", head) and not re.search(rb"/Type\s*/Pages\b", head):
            pages.append((num, head))
    pages.sort()

    def page_contents(head):
        m = re.search(rb"/Contents\s*(\d+)\s+0\s+R", head)
        if m:
            o = objs.get(int(m.group(1)))
            if not o:
                return b""
            if o[1] is not None:
                return o[1]
            parts = []
            for r in re.findall(rb"(\d+)\s+0\s+R", o[0]):
                oo = objs.get(int(r))
                if oo and oo[1] is not None:
                    parts.append(oo[1])
            return b"\n".join(parts)
        m = re.search(rb"/Contents\s*\[(.*?)\]", head, re.S)
        if m:
            parts = []
            for r in re.findall(rb"(\d+)\s+0\s+R", m.group(1)):
                oo = objs.get(int(r))
                if oo and oo[1] is not None:
                    parts.append(oo[1])
            return b"\n".join(parts)
        return b""

    def page_fonts(head):
        m = re.search(rb"/Resources\s+(\d+)\s+0\s+R", head)
        if m and int(m.group(1)) in objs:
            return resolve_dict_fonts(objs[int(m.group(1))][0])
        return resolve_dict_fonts(head)
        return {}

    out_pages = []
    for num, head in pages:
        content = page_contents(head)
        fonts = page_fonts(head)
        if not content:
            continue
        cur = ({}, 1)
        pieces = []

        def decode_bytes(b):
            cmap, width = cur
            if cmap:
                res = []
                for i in range(0, len(b), width):
                    res.append(cmap.get(b[i:i + width], ""))
                return "".join(res)
            if b[:2] in (b"\xfe\xff",):
                return b[2:].decode("utf-16-be", "ignore")
            try:
                return b.decode("utf-8")
            except UnicodeDecodeError:
                return b.decode("cp1251", "replace")

        token_re = re.compile(
            rb"/(?P<font>[^\s/<>\[\]()]+)\s+[\d.]+\s+Tf"
            rb"|\((?P<lit>(?:\\.|[^\\)])*)\)\s*(?:Tj|'|\")"
            rb"|<(?P<hex>[0-9A-Fa-f\s]*)>\s*(?:Tj|'|\")"
            rb"|\[(?P<arr>.*?)\]\s*TJ"
            rb"|(?P<nl>T\*|Td|TD|Tm)",
            re.S)
        for tm in token_re.finditer(content):
            if tm.group("font") is not None:
                cur = fonts.get(tm.group("font").decode("latin-1"), ({}, 1))
            elif tm.group("lit") is not None:
                pieces.append(decode_bytes(_pdf_unescape_literal(tm.group("lit"))))
            elif tm.group("hex") is not None:
                h = re.sub(rb"\s", b"", tm.group("hex"))
                if len(h) % 2:
                    h += b"0"
                pieces.append(decode_bytes(bytes.fromhex(h.decode())))
            elif tm.group("arr") is not None:
                arr = tm.group("arr")
                for it in re.finditer(rb"\((?:\\.|[^\\)])*\)|<[0-9A-Fa-f\s]*>|-?\d+(?:\.\d+)?", arr):
                    t = it.group(0)
                    if t.startswith(b"("):
                        pieces.append(decode_bytes(_pdf_unescape_literal(t[1:-1])))
                    elif t.startswith(b"<"):
                        h = re.sub(rb"\s", b"", t[1:-1])
                        if len(h) % 2:
                            h += b"0"
                        pieces.append(decode_bytes(bytes.fromhex(h.decode())))
                    else:
                        try:
                            if float(t) <= -180:
                                pieces.append(" ")
                        except Exception:
                            pass
            elif tm.group("nl") is not None:
                if pieces and not pieces[-1].endswith("\n"):
                    pieces.append("\n")
        out_pages.append("".join(pieces).strip())
    return "\n\n".join(p for p in out_pages if p).strip()


def parse_file_bytes(name, data, depth=0):
    """Возвращает dict: ok, text, kind, note. Не бросает исключение наружу."""
    import os as _os, zipfile, io
    ext = _os.path.splitext(name or "")[1].lower()
    if (name or "").lower().endswith(".tar.gz"):
        ext = ".tar.gz"
    note = ""
    kind = ext.lstrip(".") or "file"
    text = ""
    try:
        if ext in (".docx", ".docm", ".dotx"):
            text, kind = _docx_text(data)
        elif ext in (".xlsx", ".xlsm", ".xltx"):
            text, kind = _xlsx_text(data)
        elif ext in (".pptx", ".pptm", ".ppsx"):
            text, kind = _pptx_text(data)
        elif ext in (".odt", ".ods", ".odp"):
            text, kind = _odf_text(data, ext[1:])
        elif ext == ".epub":
            text, kind = _epub_text(data)
        elif ext == ".fb2" or (name or "").lower().endswith(".fb2.zip"):
            text, kind = _fb2_text(data)
        elif ext == ".rtf":
            text, kind = _rtf_text(data)
        elif ext in (".doc", ".xls", ".ppt"):
            if data[:2] == b"PK":
                text, kind = {".doc": _docx_text, ".xls": _xlsx_text, ".ppt": _pptx_text}[ext](data)
            elif data.lstrip()[:5] == b"{\\rtf":
                text, kind = _rtf_text(data)
            else:
                text, kind, note = _ole_text(data, ext)
        elif ext == ".pdf" or data[:4] == b"%PDF":
            text, how = extract_pdf_text(data)
            try:
                hx = extract_pdf_builtin(data)
            except Exception:
                hx = ""
            def cyr(s):
                return sum(1 for ch in s if "\u0400" <= ch <= "\u04ff")
            if hx and (not text or cyr(hx) > cyr(text) or len(hx) > 1.5 * len(text or "")):
                text, how = hx, "builtin-tounicode"
            kind = "pdf/" + str(how)
            if not text:
                note = "Не удалось извлечь текст из PDF: возможно, это скан или шрифты без карты символов."
        elif ext == ".ipynb":
            text, kind = _ipynb_text(data)
        elif data[:15] == b"SQLite format 3":
            text, kind = _sqlite_text(data)
        elif ext in (".zip", ".whl", ".jar", ".tar", ".gz", ".tgz", ".tar.gz"):
            text, kind = _archive_text(data, name or "", depth)
        elif ext in IMAGE_EXTS or data[:8] == b"\x89PNG\r\n\x1a\n" or data[:3] == b"\xff\xd8\xff":
            text, kind = _image_text(data, name or "")
        elif ext in (".html", ".htm", ".xhtml"):
            raw, enc = decode_text_bytes(data)
            text, kind = html_to_text(raw), "html/" + enc
        elif ext in (".csv", ".tsv"):
            text, kind = _csv_text(data, "\t" if ext == ".tsv" else ",")
        elif data.startswith((b"MZ", b"\x7fELF", b"Rar!", b"7z\xbc\xaf\x27\x1c", b"\xd0\xcf\x11\xe0")):
            text, kind = _binary_text(data, name or "")
        elif ext in TEXT_EXTS or _looks_text(data):
            raw, enc = decode_text_bytes(data)
            if ext == ".json":
                try:
                    import json as _json
                    raw = _json.dumps(_json.loads(raw), ensure_ascii=False, indent=2)
                except Exception:
                    pass
            text, kind = raw, "text/" + enc
        elif data[:2] == b"PK":
            z = zipfile.ZipFile(io.BytesIO(data))
            ns = set(z.namelist())
            if "word/document.xml" in ns:
                text, kind = _docx_text(data)
            elif "xl/workbook.xml" in ns:
                text, kind = _xlsx_text(data)
            elif any(n.startswith("ppt/slides/") for n in ns):
                text, kind = _pptx_text(data)
            elif "content.xml" in ns:
                text, kind = _odf_text(data, "odt")
            else:
                text, kind = _archive_text(data, (name or "") + ".zip", depth)
        else:
            text, kind = _binary_text(data, name or "")
    except Exception as e:
        try:
            text, kind = _binary_text(data, name or "")
            note = "Не удалось разобрать файл как " + (ext or "известный тип") + " (" + str(e)[:200] + "), показаны служебные сведения."
        except Exception:
            text, kind = "", "error"
            note = "Не удалось прочитать файл: " + str(e)[:200]
    text = (text or "").replace("\x00", "")
    truncated = False
    if len(text) > MAX_EXTRACT_CHARS:
        text = text[:MAX_EXTRACT_CHARS]
        truncated = True
        note = (note + " " if note else "") + "Текст файла обрезан до " + str(MAX_EXTRACT_CHARS) + " символов, текст сохранён частично."
    return {"ok": True, "name": name, "text": text, "kind": kind, "note": note.strip(),
            "truncated": truncated, "size": len(data), "chars": len(text)}



# ---------------------------------------------------------------- smart file reading
UPLOADS_DIR = os.path.join(BASE_DIR, "uploads")
SMALL_FILE_CHARS = 5000          # файлы до этого размера передаются модели целиком
FILE_CONTEXT_BUDGET = 7200       # максимум символов фрагментов файлов в одном запросе
RETRIEVE_TOP_K = 6
UPLOAD_ORPHAN_SECONDS = 24 * 3600
_FID_RE = re.compile(r"^[0-9a-f]{8,32}$")
uploads_lock = threading.RLock()
_upload_cache = {}


def _upload_path(fid):
    return os.path.join(UPLOADS_DIR, fid + ".json")


def _is_heading(line):
    s = line.strip()
    if not s or len(s) > 120:
        return False
    if s.startswith("#"):
        return True
    if re.match(r"^(раздел|глава|часть|section|chapter|слайд|slide|лист|sheet|таблица)\b", s, re.I):
        return True
    if re.match(r"^\d{1,3}(\.\d{1,3})*[.)]?\s+\S", s) and not s.endswith((".", ",", ";")):
        return True
    if re.match(r"^(===|---|\[).{0,110}$", s) and len(s) < 100:
        return True
    letters = [ch for ch in s if ch.isalpha()]
    if len(letters) >= 4 and all(ch.isupper() for ch in letters) and len(s) <= 80:
        return True
    return False


def split_into_chunks(text, target=1050, max_len=1250, overlap=140):
    """Режет текст на фрагменты по абзацам/разделам ~900–1200 символов с перекрытием."""
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text:
        return []
    # единицы: абзацы; заголовок начинает новую единицу
    units = []
    for para in re.split(r"\n\s*\n", text):
        para = para.strip("\n")
        if not para.strip():
            continue
        cur = []
        for line in para.split("\n"):
            if cur and _is_heading(line):
                units.append("\n".join(cur))
                cur = []
            cur.append(line)
        if cur:
            units.append("\n".join(cur))
    # слишком длинные единицы режем по строкам/предложениям
    pieces = []
    for u in units:
        if len(u) <= max_len:
            pieces.append(u)
            continue
        buf = ""
        parts = []
        for line in u.split("\n"):
            if len(line) > max_len:
                parts.extend(s for s in re.split(r"(?<=[.!?])\s+", line) if s)
            else:
                parts.append(line)
        for p in parts:
            while len(p) > max_len:
                pieces.append(p[:max_len])
                p = p[max_len - overlap:]
            if buf and len(buf) + 1 + len(p) > max_len:
                pieces.append(buf)
                buf = p
            else:
                buf = buf + "\n" + p if buf else p
        if buf:
            pieces.append(buf)
    chunks = []
    buf = ""
    for p in pieces:
        starts_section = _is_heading(p.split("\n", 1)[0])
        if buf and (len(buf) + 2 + len(p) > max_len or (starts_section and len(buf) >= target * 0.6)):
            chunks.append(buf.strip())
            tail = buf[-overlap:]
            cut = tail.find(" ")
            if 0 <= cut < len(tail) - 20:
                tail = tail[cut + 1:]
            buf = (tail.strip() + "\n\n" + p) if (tail.strip() and not starts_section) else p
        else:
            buf = buf + "\n\n" + p if buf else p
    if buf.strip():
        chunks.append(buf.strip())
    # крошечный хвост приклеиваем к предыдущему, если влезает
    if len(chunks) >= 2 and len(chunks[-1]) < 200 and len(chunks[-2]) + len(chunks[-1]) <= max_len + 200:
        chunks[-2] = chunks[-2] + "\n\n" + chunks[-1]
        chunks.pop()
    return chunks


def chunk_heading(chunk):
    for line in chunk.split("\n")[:3]:
        if _is_heading(line):
            return line.strip().lstrip("#").strip()[:120]
    first = next((l.strip() for l in chunk.split("\n") if l.strip()), "")
    return first[:80]


def file_outline(text, limit=45):
    heads = []
    for line in (text or "").split("\n"):
        if _is_heading(line):
            h = line.strip().lstrip("#").strip()[:100]
            if h and (not heads or heads[-1] != h):
                heads.append(h)
        if len(heads) >= limit:
            break
    return heads


def _save_image_asset(fid, raw_bytes, name):
    """Сохраняет уменьшенную копию изображения (до 1280px) в uploads/<fid>.jpg для Vision и превью."""
    import io
    os.makedirs(UPLOADS_DIR, exist_ok=True)
    try:
        from PIL import Image
        img = Image.open(io.BytesIO(raw_bytes))
        if img.mode not in ("RGB", "L"):
            bg = Image.new("RGB", img.size, (255, 255, 255))
            if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
                img_rgba = img.convert("RGBA")
                bg.paste(img_rgba, mask=img_rgba.split()[-1])
                img = bg
            else:
                img = img.convert("RGB")
        elif img.mode == "L":
            img = img.convert("RGB")
        max_dim = 1280
        if max(img.size) > max_dim:
            img.thumbnail((max_dim, max_dim))
        fname = fid + ".jpg"
        out_path = os.path.join(UPLOADS_DIR, fname)
        tmp = out_path + ".tmp"
        img.save(tmp, format="JPEG", quality=88, optimize=True)
        os.replace(tmp, out_path)
        return fname, "image/jpeg"
    except Exception:
        ext = os.path.splitext(name or "")[1].lower()
        if ext not in (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"):
            ext = ".jpg"
        mime_map = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
                    ".webp": "image/webp", ".bmp": "image/bmp", ".gif": "image/gif"}
        fname = fid + ext
        out_path = os.path.join(UPLOADS_DIR, fname)
        with open(out_path, "wb") as f:
            f.write(raw_bytes)
        return fname, mime_map.get(ext, "image/jpeg")


def save_upload(res, raw_bytes=None):
    """Сохраняет извлечённый текст и фрагменты в uploads/<id>.json, возвращает метаданные."""
    text = res.get("text") or ""
    chunks = split_into_chunks(text)
    fid = uuid.uuid4().hex[:16]
    is_img = (res.get("kind") == "image") and bool(raw_bytes)
    img_file, img_mime = ("", "")
    if is_img:
        img_file, img_mime = _save_image_asset(fid, raw_bytes, res.get("name") or "image.jpg")
    rec = {
        "id": fid, "name": res.get("name") or "file", "kind": res.get("kind") or "",
        "size": res.get("size"), "chars": len(text), "note": res.get("note") or "",
        "truncated": bool(res.get("truncated")), "created": time.time(),
        "text": text,
        "is_image": bool(is_img and img_file),
        "image_file": img_file,
        "image_mime": img_mime,
        "chunks": [{"i": i, "heading": chunk_heading(c), "text": c} for i, c in enumerate(chunks)],
        "outline": file_outline(text),
    }
    os.makedirs(UPLOADS_DIR, exist_ok=True)
    with uploads_lock:
        tmp = _upload_path(fid) + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(rec, f, ensure_ascii=False)
        os.replace(tmp, _upload_path(fid))
        _upload_cache[fid] = rec
    return rec


def load_upload(fid):
    if not isinstance(fid, str) or not _FID_RE.match(fid):
        return None
    with uploads_lock:
        if fid in _upload_cache:
            return _upload_cache[fid]
        p = _upload_path(fid)
        if not os.path.isfile(p):
            return None
        try:
            with open(p, "r", encoding="utf-8") as f:
                rec = json.load(f)
        except Exception:
            return None
        _upload_cache[fid] = rec
        return rec


def upload_meta(rec):
    text = rec.get("text") or ""
    preview = text[:700]
    is_img = bool(rec.get("is_image") or (rec.get("kind") == "image" and rec.get("image_file")))
    return {"ok": True, "id": rec["id"], "name": rec.get("name"), "kind": rec.get("kind"),
            "size": rec.get("size"), "chars": rec.get("chars", len(text)),
            "chunks": len(rec.get("chunks") or []), "chunks_count": len(rec.get("chunks") or []),
            "preview": preview, "note": rec.get("note") or "", "truncated": bool(rec.get("truncated")),
            "is_image": is_img, "image_url": f"/api/files/{rec['id']}/raw" if is_img else ""}


def attachment_meta(rec):
    m = upload_meta(rec)
    return {"id": m["id"], "name": m["name"], "kind": m["kind"], "size": m["size"],
            "chars": m["chars"], "chunks_count": m["chunks_count"],
            "is_image": m["is_image"], "image_url": m["image_url"]}


def resolve_attachments(raw):
    out = []
    if not isinstance(raw, list):
        return out
    for a in raw[:20]:
        fid = a.get("id") if isinstance(a, dict) else a
        rec = load_upload(fid) if isinstance(fid, str) else None
        if rec and all(x["id"] != rec["id"] for x in out):
            out.append(attachment_meta(rec))
    return out


# ---------------------------------------------------------------- projects
projects_lock = threading.RLock()
projects_store = {"projects": []}


def load_projects():
    global projects_store
    with projects_lock:
        if os.path.exists(PROJECTS_FILE):
            try:
                with open(PROJECTS_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                plist = data.get("projects", []) if isinstance(data, dict) else []
                projects_store = {"projects": [p for p in plist if isinstance(p, dict) and p.get("id")]}
            except Exception as e:
                log(f"Не удалось прочитать projects.json: {e}")
                projects_store = {"projects": []}
        else:
            projects_store = {"projects": []}


def save_projects():
    with projects_lock:
        tmp = PROJECTS_FILE + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(projects_store, f, ensure_ascii=False, indent=2)
            os.replace(tmp, PROJECTS_FILE)
        except Exception as e:
            log(f"Не удалось сохранить projects.json: {e}")


def find_project(pid):
    if not pid:
        return None
    with projects_lock:
        for p in projects_store["projects"]:
            if p.get("id") == pid:
                return p
    return None


def project_upload_ids():
    ids = set()
    with projects_lock:
        for p in projects_store["projects"]:
            for a in p.get("files") or []:
                if isinstance(a, dict) and a.get("id"):
                    ids.add(a["id"])
    return ids


# ---------------------------------------------------------------- web search
def _strip_tags(s):
    return _html.unescape(re.sub(r"<[^>]+>", " ", s or "")).strip()


def _clean_ddg_url(href):
    if not href:
        return ""
    href = _html.unescape(href).strip()
    if href.startswith("//"):
        href = "https:" + href
    try:
        u = urlparse(href)
        if "duckduckgo.com" in (u.netloc or "") and u.path.startswith("/l/"):
            qs = parse_qs(u.query)
            if qs.get("uddg"):
                return unquote(qs["uddg"][0])
    except Exception:
        pass
    return href


def _parse_ddg_html(raw, max_results=5):
    out = []
    seen = set()
    blocks = re.split(r'<div[^>]+class="[^"]*result\b[^"]*results_links', raw)
    for blk in blocks[1:]:
        m = re.search(r'<a[^>]+class="[^"]*result__a[^"]*"[^>]+href="([^"]+)"[^>]*>(.*?)</a>', blk, re.S)
        if not m:
            continue
        url = _clean_ddg_url(m.group(1))
        title = " ".join(_strip_tags(m.group(2)).split())
        if not url.startswith("http") or not title or url in seen:
            continue
        sm = re.search(r'class="[^"]*result__snippet[^"]*"[^>]*>(.*?)</(?:a|div|span)>', blk, re.S)
        snippet = " ".join(_strip_tags(sm.group(1)).split()) if sm else ""
        seen.add(url)
        out.append({"title": title[:160], "url": url, "snippet": snippet[:320]})
        if len(out) >= max_results:
            break
    return out


def _parse_ddg_lite(raw, max_results=5):
    out = []
    seen = set()
    links = re.findall(r'<a[^>]+class="result-link"[^>]+href="([^"]+)"[^>]*>(.*?)</a>', raw, re.S)
    snips = re.findall(r'<td[^>]+class="result-snippet"[^>]*>(.*?)</td>', raw, re.S)
    for i, (href, t_raw) in enumerate(links):
        url = _clean_ddg_url(href)
        title = " ".join(_strip_tags(t_raw).split())
        if not url.startswith("http") or not title or url in seen:
            continue
        snippet = " ".join(_strip_tags(snips[i]).split()) if i < len(snips) else ""
        seen.add(url)
        out.append({"title": title[:160], "url": url, "snippet": snippet[:320]})
        if len(out) >= max_results:
            break
    return out


def _clean_search_query(query):
    q = " ".join((query or "").split())
    # Берём первое предложение/вопрос, если пользователь дописал инструкции вроде "Ответь кратко..."
    m = re.split(r"(?<=[?!.])\s+", q, maxsplit=1)
    if m and len(m[0]) >= 8:
        q = m[0]
    q = re.sub(r"\s*(ответь|напиши|расскажи|приведи|объясни)\s+(кратко|подробно|в\s+\d+.*|со\s+ссылками).*$", "", q, flags=re.I)
    return q.strip(" ?.!,:;")[:140]


def web_search(query, max_results=5, timeout=8):
    """Бесплатный веб-поиск без API-ключей (DuckDuckGo HTML -> DDG Lite -> Bing RSS -> Wikipedia fallback)."""
    q = _clean_search_query(query)
    if not q:
        return []
    ua = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    try:
        req = urllib.request.Request(
            "https://html.duckduckgo.com/html/?q=" + quote_plus(q),
            headers={"User-Agent": ua, "Accept-Language": "ru-RU,ru;q=0.9,en;q=0.8"},
        )
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read(400000).decode("utf-8", errors="replace")
        res = _parse_ddg_html(raw, max_results=max_results)
        if res:
            return res
    except Exception as e:
        log(f"web_search DDG HTML ошибка: {e}")

    try:
        req = urllib.request.Request(
            "https://lite.duckduckgo.com/lite/?q=" + quote_plus(q),
            headers={"User-Agent": ua, "Accept-Language": "ru-RU,ru;q=0.9,en;q=0.8"},
        )
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read(300000).decode("utf-8", errors="replace")
        res = _parse_ddg_lite(raw, max_results=max_results)
        if res:
            return res
    except Exception as e:
        log(f"web_search DDG Lite ошибка: {e}")

    # 2b. Резервный вариант: Bing RSS (стабильно работает без API-ключей)
    try:
        req = urllib.request.Request(
            "https://www.bing.com/search?format=rss&q=" + quote_plus(q),
            headers={"User-Agent": ua, "Accept-Language": "ru-RU,ru;q=0.9,en;q=0.8"},
        )
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read(300000).decode("utf-8", errors="replace")
        out = []
        seen = set()
        for blk in re.findall(r"<item>(.*?)</item>", raw, re.S):
            tm = re.search(r"<title>(.*?)</title>", blk, re.S)
            lm = re.search(r"<link>(.*?)</link>", blk, re.S)
            dm = re.search(r"<description>(.*?)</description>", blk, re.S)
            if not tm or not lm:
                continue
            title = " ".join(_strip_tags(tm.group(1)).split())
            url = _html.unescape(lm.group(1)).strip()
            snip = " ".join(_strip_tags(dm.group(1)).split()) if dm else ""
            if url.startswith("http") and title and url not in seen:
                seen.add(url)
                out.append({"title": title[:160], "url": url, "snippet": snip[:320]})
                if len(out) >= max_results:
                    break
        if out:
            return out
    except Exception as e:
        log(f"web_search Bing RSS ошибка: {e}")

    try:
        url = "https://ru.wikipedia.org/w/api.php?action=opensearch&format=json&limit=" + str(max_results) + "&search=" + quote_plus(q)
        req = urllib.request.Request(url, headers={"User-Agent": "Qwen3DesktopChat/1.0"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read(200000).decode("utf-8", errors="replace"))
        if isinstance(data, list) and len(data) >= 4:
            out = []
            for t, d, u in zip(data[1], data[2], data[3]):
                out.append({"title": str(t)[:160], "url": str(u), "snippet": str(d)[:320]})
            if out:
                return out
    except Exception as e:
        log(f"web_search Wikipedia fallback ошибка: {e}")
    return []


def referenced_upload_ids(exclude_chat=None):
    ids = project_upload_ids()
    for c in store["chats"]:
        if exclude_chat is not None and c.get("id") == exclude_chat:
            continue
        for m in c.get("messages", []):
            for a in m.get("attachments") or []:
                if isinstance(a, dict) and a.get("id"):
                    ids.add(a["id"])
    return ids


def delete_uploads(ids, keep=None):
    keep = keep or set()
    n = 0
    with uploads_lock:
        for fid in ids:
            if fid in keep or not isinstance(fid, str) or not _FID_RE.match(fid):
                continue
            try:
                os.remove(_upload_path(fid))
                n += 1
            except Exception:
                pass
            for ext in (".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif"):
                try:
                    os.remove(os.path.join(UPLOADS_DIR, fid + ext))
                except Exception:
                    pass
            _upload_cache.pop(fid, None)
    return n


def chat_upload_ids(chat):
    ids = set()
    for m in (chat or {}).get("messages", []):
        for a in m.get("attachments") or []:
            if isinstance(a, dict) and a.get("id"):
                ids.add(a["id"])
    return ids


def cleanup_orphan_uploads():
    """Удаляет загруженные, но так и не отправленные файлы старше суток."""
    if not os.path.isdir(UPLOADS_DIR):
        return
    with store_lock:
        used = referenced_upload_ids()
    now = time.time()
    for fn in os.listdir(UPLOADS_DIR):
        if not fn.endswith(".json"):
            continue
        fid = fn[:-5]
        if fid in used:
            continue
        p = os.path.join(UPLOADS_DIR, fn)
        try:
            if now - os.path.getmtime(p) > UPLOAD_ORPHAN_SECONDS:
                delete_uploads([fid])
        except Exception:
            pass


# --- поиск по фрагментам (BM25, русский + английский)
_RU_SUFFIXES = sorted([
    "иями", "ями", "ами", "ого", "его", "ому", "ему", "ыми", "ими", "ться", "ешь", "ишь",
    "ала", "яла", "али", "яли", "ует", "уют", "ает", "ают", "ени", "ения", "ение", "ений",
    "ов", "ев", "ей", "ий", "ый", "ой", "ая", "яя", "ое", "ее", "ые", "ие", "ым", "им",
    "ом", "ем", "ах", "ях", "ую", "юю", "ам", "ям", "ах", "ть", "ла", "ло", "ли", "ет",
    "ут", "ют", "ит", "ат", "ят", "ия", "ии", "ию", "ья", "ью",
    "а", "я", "о", "е", "ы", "и", "у", "ю", "й", "ь",
], key=len, reverse=True)
_EN_SUFFIXES = ["ingly", "edly", "ing", "ies", "ied", "ed", "es", "ly", "s"]
_STOP = set("""
и в во не что он на я с со как а то все она так его но да ты к у же вы за бы по только ее её мне было вот
от меня еще ещё нет о из ему теперь когда даже ну вдруг ли если уже или ни быть был него до вас нибудь опять
уж вам ведь там потом себя ничего ей может они тут где есть надо ней для мы тебя их чем была сам чтоб без
будто чего раз тоже себе под будет ж тогда кто этот того потому этого какой совсем ним здесь этом один почти
мой тем чтобы нее неё сейчас были куда зачем всех никогда можно при наконец два об другой хоть после над
больше тот через эти нас про всего них какая много разве три эту моя впрочем хорошо свою этой перед иногда
лучше чуть том нельзя такой им более всегда конечно всю между это файл файле файла файлу документ документе
the a an and or of to in on at for is are was were be been it this that with as by from what which who how
please tell me about file document
""".split())


def _stem(w):
    w = w.lower().replace("ё", "е")
    if w.isdigit() or len(w) <= 3:
        return w
    if re.search(r"[а-я]", w):
        for s in _RU_SUFFIXES:
            if w.endswith(s) and len(w) - len(s) >= 3:
                return w[:-len(s)]
        return w
    for s in _EN_SUFFIXES:
        if w.endswith(s) and len(w) - len(s) >= 3:
            return w[:-len(s)]
    return w


def search_tokens(text, keep_stop=False):
    out = []
    for w in re.findall(r"[0-9A-Za-zА-Яа-яЁё]+", text or ""):
        lw = w.lower().replace("ё", "е")
        if not keep_stop and lw in _STOP:
            continue
        out.append(_stem(lw))
    return out


_GENERAL_RE = re.compile(
    r"(о\s+ч[её]м|про\s+что|переска|кратк\w*\s+(содержан|пересказ|изложен)|содержани|резюм|summary|summar|"
    r"проанализир|анализ|обзор|конспект|выжимк|основн\w*\s+(мысл|иде|тезис|положен)|"
    r"опиши\s+(этот\s+|мне\s+)?(файл|документ|текст)|что\s+(в|за)\s+(этом\s+)?(файле|документе)|"
    r"прочитай|структур|план\s+документ|ключев\w*\s+(мысл|момент|тезис)|в\s+целом|целиком|весь\s+(файл|документ))",
    re.I)


def _section_numbers(query):
    nums = set()
    for m in re.finditer(r"(?:раздел\w*|глав\w*|пункт\w*|част\w*|section|chapter|part|№|#)\s*(\d{1,3})", query or "", re.I):
        nums.add(m.group(1))
    return nums


def bm25_rank(query_tokens, docs_tokens, k1=1.5, b=0.75):
    import math
    from collections import Counter
    n = len(docs_tokens)
    if not n or not query_tokens:
        return [0.0] * n
    avgdl = sum(len(d) for d in docs_tokens) / n or 1.0
    df = Counter()
    for d in docs_tokens:
        df.update(set(d))
    scores = []
    qset = list(dict.fromkeys(query_tokens))
    for d in docs_tokens:
        tf = Counter(d)
        dl = len(d) or 1
        s = 0.0
        for t in qset:
            f = tf.get(t, 0)
            if not f:
                continue
            idf = math.log(1 + (n - df[t] + 0.5) / (df[t] + 0.5))
            s += idf * f * (k1 + 1) / (f + k1 * (1 - b + b * dl / avgdl))
        scores.append(s)
    return scores


def _even_indices(n, k):
    if n <= k:
        return list(range(n))
    if k <= 1:
        return [0]
    idx = sorted(set(int(round(i * (n - 1) / (k - 1))) for i in range(k)))
    return idx


def select_file_context(files, query):
    """files: список записей uploads. Возвращает (текст_контекста, статистика)."""
    stats = []
    blocks = []
    total_chars = sum(len(f.get("text") or "") for f in files)
    q = (query or "").strip()
    general = (not q) or bool(_GENERAL_RE.search(q))
    qtok = search_tokens(q)
    sec_nums = _section_numbers(q)

    if total_chars <= SMALL_FILE_CHARS:
        for f in files:
            ch = f.get("chunks") or []
            blocks.append("=== Файл: " + str(f.get("name")) + " (полностью) ===\n" + (f.get("text") or "").strip())
            stats.append({"id": f["id"], "name": f.get("name"), "used": len(ch), "total": len(ch), "mode": "full"})
        return "\n\n".join(blocks), stats

    # собираем все фрагменты всех файлов
    pool = []
    for fi, f in enumerate(files):
        for c in f.get("chunks") or []:
            pool.append((fi, c))
    docs = [search_tokens((c.get("heading") or "") + "\n" + c.get("text", "")) for _, c in pool]
    scores = bm25_rank(qtok, docs)
    for j, (fi, c) in enumerate(pool):
        head = (c.get("heading") or "")
        htok = set(search_tokens(head))
        if qtok and htok:
            scores[j] += 0.8 * len(htok & set(qtok))
        if sec_nums:
            m = re.match(r"^\D{0,12}?(\d{1,3})\b", head)
            if m and m.group(1) in sec_nums:
                scores[j] += 6.0
        # имя файла в запросе
        ntok = set(search_tokens(os.path.splitext(str(files[fi].get("name") or ""))[0]))
        if ntok and qtok and ntok & set(qtok) and len(files) > 1:
            scores[j] += 0.5
    best = max(scores) if scores else 0.0
    matched = sum(1 for s in scores if s > 0)
    use_general = general or best < 1.2 or not qtok

    chosen = {}  # fi -> list of chunk indices
    if not use_general:
        order = sorted(range(len(pool)), key=lambda j: scores[j], reverse=True)
        budget = FILE_CONTEXT_BUDGET
        picked = 0
        for j in order:
            if picked >= RETRIEVE_TOP_K or scores[j] <= 0:
                break
            fi, c = pool[j]
            ln = len(c.get("text", "")) + 40
            if ln > budget:
                continue
            budget -= ln
            chosen.setdefault(fi, []).append(c["i"])
            picked += 1
        # если нашли мало — добираем соседей лучшего фрагмента
        if picked and picked < 3 and order:
            j0 = order[0]
            fi, c = pool[j0]
            chs = files[fi].get("chunks") or []
            for nb in (c["i"] + 1, c["i"] - 1):
                if 0 <= nb < len(chs) and nb not in chosen.get(fi, []) and len(chs[nb]["text"]) + 40 <= budget:
                    chosen.setdefault(fi, []).append(nb)
                    budget -= len(chs[nb]["text"]) + 40
        mode = "relevant"
    else:
        mode = "overview"
        per_file_budget = FILE_CONTEXT_BUDGET // max(1, len(files))
        for fi, f in enumerate(files):
            chs = f.get("chunks") or []
            if not chs:
                continue
            avg = sum(len(c["text"]) for c in chs) / len(chs) + 30
            k = max(2, min(RETRIEVE_TOP_K, int(per_file_budget // avg)))
            outline_len = sum(len(h) + 3 for h in (f.get("outline") or []))
            k = max(2, min(k, int(max(per_file_budget - outline_len, 1500) // avg)))
            chosen[fi] = _even_indices(len(chs), k)

    for fi, f in enumerate(files):
        chs = f.get("chunks") or []
        ids = sorted(set(chosen.get(fi, [])))
        lines = ["=== Файл: " + str(f.get("name")) + " (" + str(f.get("kind") or "файл") + ", "
                 + str(f.get("chars", 0)) + " символов, фрагментов: " + str(len(chs)) + ") ==="]
        outline = f.get("outline") or []
        if outline and (mode == "overview" or len(files) >= 1) and len(chs) > 1:
            ol = "; ".join(outline[:40])
            lines.append("Структура (заголовки): " + ol[:1800])
        if len(f.get("text") or "") <= SMALL_FILE_CHARS:
            lines.append((f.get("text") or "").strip())
            ids = list(range(len(chs)))
            fmode = "full"
        else:
            fmode = mode
            for ci in ids:
                c = chs[ci]
                lines.append("[фрагмент " + str(ci + 1) + " из " + str(len(chs)) + "]\n" + c["text"])
            if not ids:
                lines.append("(по этому вопросу подходящих фрагментов не найдено)")
        blocks.append("\n\n".join(lines))
        stats.append({"id": f["id"], "name": f.get("name"), "used": len(ids), "total": len(chs), "mode": fmode})
    return "\n\n".join(blocks), stats


def chat_files_for_prompt(msgs):
    files = []
    seen = set()
    for m in msgs:
        if m.get("role") != "user":
            continue
        for a in m.get("attachments") or []:
            fid = a.get("id") if isinstance(a, dict) else None
            if fid and fid not in seen:
                seen.add(fid)
                rec = load_upload(fid)
                if rec:
                    files.append(rec)
    return files


# ---------------------------------------------------------------- skills
SKILLS_DIR = os.path.join(BASE_DIR, "skills")
MAX_AUTO_SKILLS = 2
MAX_SKILL_CHARS = 1600
skills_lock = threading.RLock()
_SKILL_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_\-]{0,63}$")


def _parse_frontmatter(raw):
    meta, body = {}, raw
    text = raw.lstrip("\ufeff")
    if text.startswith("---"):
        end = text.find("\n---", 3)
        if end > 0:
            head = text[3:end]
            body = text[end + 4:].lstrip("\n")
            for line in head.split("\n"):
                if ":" not in line:
                    continue
                k, v = line.split(":", 1)
                meta[k.strip().lower()] = v.strip().strip('"').strip("'")
    return meta, body.strip()


def _as_bool(v, default=True):
    if isinstance(v, bool):
        return v
    if v is None or v == "":
        return default
    return str(v).strip().lower() in ("1", "true", "yes", "on", "да")


def _split_triggers(v):
    if isinstance(v, list):
        items = v
    else:
        s = str(v or "").strip()
        if s.startswith("[") and s.endswith("]"):
            s = s[1:-1]
        items = s.split(",")
    out = []
    for t in items:
        t = str(t).strip().strip('"').strip("'").lower()
        if t and t not in out:
            out.append(t)
    return out


def load_skills():
    out = []
    if not os.path.isdir(SKILLS_DIR):
        return out
    with skills_lock:
        for fn in sorted(os.listdir(SKILLS_DIR)):
            if not fn.lower().endswith(".md"):
                continue
            try:
                with open(os.path.join(SKILLS_DIR, fn), "r", encoding="utf-8") as f:
                    raw = f.read()
            except Exception:
                continue
            meta, body = _parse_frontmatter(raw)
            name = (meta.get("name") or os.path.splitext(fn)[0]).strip().lower()
            if not _SKILL_NAME_RE.match(name):
                continue
            out.append({
                "name": name, "file": fn,
                "title": meta.get("title") or name,
                "description": meta.get("description") or "",
                "category": meta.get("category") or "Другие навыки",
                "triggers": _split_triggers(meta.get("triggers")),
                "enabled": _as_bool(meta.get("enabled"), True),
                "pinned": _as_bool(meta.get("pinned"), False),
                "builtin": _as_bool(meta.get("builtin"), True),
                "content": body,
            })
    return out


def save_skill(sk):
    os.makedirs(SKILLS_DIR, exist_ok=True)
    fn = sk.get("file") or (sk["name"] + ".md")
    def q(s):
        return str(s or "").replace("\n", " ").strip()
    head = ["---", "name: " + sk["name"], "title: " + q(sk.get("title")),
            "category: " + q(sk.get("category") or "Другие навыки"),
            "description: " + q(sk.get("description")),
            "triggers: " + ", ".join(sk.get("triggers") or []),
            "enabled: " + ("true" if sk.get("enabled", True) else "false"),
            "pinned: " + ("true" if sk.get("pinned") else "false"),
            "builtin: " + ("true" if sk.get("builtin", False) else "false"),
            "---", ""]
    with skills_lock:
        tmp = os.path.join(SKILLS_DIR, fn + ".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            f.write("\n".join(head) + (sk.get("content") or "").strip() + "\n")
        os.replace(tmp, os.path.join(SKILLS_DIR, fn))


def skills_auto_enabled():
    return bool(store["settings"].get("auto_skills", store["settings"].get("skills_auto", True)))


def _trigger_hits(trigger, text_low):
    t = trigger.replace("ё", "е")
    if not t:
        return False
    if len(t) <= 3 or " " in t:
        return re.search(r"(?<!\w)" + re.escape(t) + r"(?!\w)" if len(t) <= 3 else re.escape(t), text_low) is not None
    return re.search(r"(?<!\w)" + re.escape(t), text_low) is not None


def select_skills(query, has_files=False):
    """Закреплённые навыки + до MAX_AUTO_SKILLS автоподобранных. Возвращает список навыков."""
    skills = load_skills()
    by_name = {s["name"]: s for s in skills}
    chosen = [s for s in skills if s["enabled"] and s["pinned"]]
    names = {s["name"] for s in chosen}
    low = (query or "").lower().replace("ё", "е")
    if skills_auto_enabled():
        scored = []
        for s in skills:
            if not s["enabled"] or s["name"] in names or s["name"] == "doc-analyst":
                continue
            hits = [t for t in s["triggers"] if _trigger_hits(t, low)]
            if hits:
                scored.append((sum(len(h) for h in hits) + 2 * len(hits), s))
        scored.sort(key=lambda x: x[0], reverse=True)
        # правка текста: «без воды» здесь про стиль, а не про короткий ответ
        edit_names = {"humanizer-ru", "slopmonster-ru", "slopmonster"}
        if any(s["name"] in edit_names for _, s in scored) and not re.search(r"коротк|кратк|суть|caveman", low):
            scored = [(sc, s) for sc, s in scored if s["name"] != "caveman"]
        for _, s in scored[:MAX_AUTO_SKILLS]:
            chosen.append(s)
            names.add(s["name"])
        da = by_name.get("doc-analyst")
        if has_files and da and da["enabled"] and "doc-analyst" not in names:
            chosen.append(da)
    return chosen


def skills_prompt_block(chosen):
    if not chosen:
        return ""
    parts = ["Подключённые навыки. Следуй их правилам в этом ответе:"]
    for s in chosen:
        body = (s.get("content") or "").strip()
        if len(body) > MAX_SKILL_CHARS:
            body = body[:MAX_SKILL_CHARS].rsplit("\n", 1)[0]
        parts.append("### " + (s.get("title") or s["name"]) + "\n" + body)
    return "\n\n".join(parts)


def skill_public(s):
    return {k: s[k] for k in ("name", "title", "description", "category", "triggers", "enabled", "pinned", "builtin", "content")}

LAST_PROMPT_INFO = threading.local()


def _image_data_uri(rec):
    import base64
    if not rec or not rec.get("image_file"):
        return None
    p = os.path.join(UPLOADS_DIR, rec["image_file"])
    if not os.path.isfile(p):
        return None
    try:
        with open(p, "rb") as f:
            b64 = base64.b64encode(f.read()).decode("ascii")
        mime = rec.get("image_mime") or "image/jpeg"
        return f"data:{mime};base64,{b64}"
    except Exception:
        return None


def _msg_text_len(content):
    if isinstance(content, str):
        return len(content)
    if isinstance(content, list):
        return sum(len(p.get("text", "")) for p in content if isinstance(p, dict) and p.get("type") == "text")
    return 0


def build_prompt_messages(chat, web_results=None, vision_enabled=False):
    """Собирает промпт: системный промпт + правила проекта + навыки + контекст файлов и веб-поиска + история."""
    all_msgs = [m for m in chat.get("messages", []) if m.get("role") in ("user", "assistant")]
    msgs = all_msgs
    limit = MAX_HISTORY_PAIRS * 2
    if len(msgs) > limit:
        msgs = msgs[-limit:]
    while msgs and msgs[0].get("role") != "user":
        msgs = msgs[1:]
    sys_prompt = (store["settings"].get("system_prompt") or "").strip()
    override = (chat.get("_request_system_prompt") or "").strip()
    if override:
        sys_prompt = override
    elif chat.get("_request_ui_lang") == "en" and sys_prompt == DEFAULT_SETTINGS["system_prompt"]:
        sys_prompt = "You are a helpful and direct assistant. Reply in English unless asked otherwise. Write clearly and concisely, without unnecessary introductions."

    proj = find_project(chat.get("project_id")) if chat else None
    proj_block = ""
    proj_files = []
    if proj:
        instr = (proj.get("instructions") or "").strip()
        if instr:
            proj_block = f"[Правила проекта «{proj.get('name', 'Проект')}»]\n{instr}"
        for pf in proj.get("files") or []:
            fid = pf.get("id") if isinstance(pf, dict) else None
            if fid:
                rec = load_upload(fid)
                if rec:
                    proj_files.append(rec)

    last_user_idx = None
    for i in range(len(msgs) - 1, -1, -1):
        if msgs[i].get("role") == "user":
            last_user_idx = i
            break
    query = (msgs[last_user_idx].get("content") or "") if last_user_idx is not None else ""

    chat_files = chat_files_for_prompt(all_msgs)
    seen_fids = set()
    files = []
    for rec in proj_files + chat_files:
        fid = rec.get("id")
        if fid and fid in seen_fids:
            continue
        if fid:
            seen_fids.add(fid)
        files.append(rec)

    file_block, file_stats = "", []
    text_files = [rec for rec in files if not (vision_enabled and rec.get("is_image") and rec.get("image_file"))]
    if text_files:
        rq = query
        if len(search_tokens(rq)) < 3:
            prev_users = [m.get("content") or "" for m in all_msgs[:-1] if m.get("role") == "user"]
            if prev_users:
                rq = prev_users[-1] + " " + rq
        file_block, file_stats = select_file_context(text_files, rq)

    chosen = select_skills(query, has_files=bool(files))
    skill_block = skills_prompt_block(chosen)

    out = []
    if override and (proj_block or skill_block):
        system_parts = [p for p in (proj_block, skill_block, override) if p]
    else:
        system_parts = [p for p in (sys_prompt, proj_block, skill_block) if p]
    if system_parts:
        out.append({"role": "system", "content": "\n\n".join(system_parts)})
    msg_images = {}
    for i, m in enumerate(msgs):
        content = m.get("content", "") or ""
        if m.get("role") == "user":
            atts = [a for a in (m.get("attachments") or []) if isinstance(a, dict)]
            imgs = []
            non_img_names = []
            for a in atts:
                rec = load_upload(a.get("id")) if a.get("id") else None
                if vision_enabled and rec and rec.get("is_image") and rec.get("image_file"):
                    uri = _image_data_uri(rec)
                    if uri:
                        imgs.append(uri)
                        continue
                non_img_names.append(str(a.get("name") or "файл"))
            if non_img_names:
                content = (content + "\n\n" if content.strip() else "") + "[Прикреплён файл: " + ", ".join(non_img_names) + "]"
            if i == last_user_idx and not content.strip():
                content = "Опиши подробно, что изображено на этой картинке, и прочитай весь текст, если он есть." if imgs else "Прочитай прикреплённый файл и кратко расскажи, о чём он."
            if imgs:
                msg_images[len(out)] = imgs
        out.append({"role": m["role"], "content": content})

    if last_user_idx is not None:
        off = 1 if out and out[0]["role"] == "system" else 0
        j = last_user_idx + off
        prefixes = []
        if file_block:
            prefixes.append("[Скрытый контекст из прикреплённых файлов и базы знаний проекта. Пользователь его не видит, не пересказывай его целиком без просьбы.]\n"
                            + file_block + "\n[Конец контекста файлов]")
        if web_results:
            lines = ["[Результаты поиска в интернете. Отвечай по этим фактам и вставляй кликабельные Markdown-ссылки [Название](URL) на источники:]"]
            for idx, r in enumerate(web_results, 1):
                lines.append(f"{idx}. {r['title']} — {r['url']}\n   {r.get('snippet', '')}")
            lines.append("[Конец результатов поиска]")
            prefixes.append("\n".join(lines))
        if prefixes:
            out[j] = {"role": "user", "content": "\n\n".join(prefixes) + "\n\n" + out[j]["content"]}

    for idx_out, uris in msg_images.items():
        parts = [{"type": "text", "text": out[idx_out]["content"]}]
        for uri in uris:
            parts.append({"type": "image_url", "image_url": {"url": uri}})
        out[idx_out] = {"role": "user", "content": parts}

    info = {
        "skills": [{"name": s["name"], "title": s.get("title") or s["name"],
                    "pinned": bool(s.get("pinned")), "auto": not bool(s.get("pinned"))} for s in chosen],
        "file_read": file_stats,
        "web_sources": web_results or [],
        "project": {"id": proj["id"], "name": proj.get("name", "")} if proj else None,
        "prompt_chars": sum(_msg_text_len(m["content"]) for m in out),
    }
    LAST_PROMPT_INFO.value = info
    if file_stats:
        log("Файлы в контексте: " + "; ".join(
            "%s: %s %s/%s фрагм." % (f["name"], f["mode"], f["used"], f["total"]) for f in file_stats)
            + f"; промпт {info['prompt_chars']} симв.")
    if chosen:
        log("Навыки: " + ", ".join(s["name"] for s in chosen))
    return out



def is_oom(e):
    name = type(e).__name__
    return "OutOfMemory" in name or "out of memory" in str(e).lower()



def find_token_loop(ids):
    """Ищет зацикливание в конце списка токенов.

    Возвращает индекс начала второго повтора цикла (место, где ответ можно обрезать)
    или None. Цикл — фрагмент длиной p, повторённый подряд несколько раз.
    """
    n = len(ids)
    for p in range(1, 41):
        if p == 1:
            reps = 6
        elif p <= 3:
            reps = 4
        elif p <= 8:
            reps = 3
        else:
            reps = 3
        need = p * reps
        if n < need:
            continue
        tail_start = n - need
        ok = True
        for i in range(tail_start + p, n):
            if ids[i] != ids[i - p]:
                ok = False
                break
        if not ok:
            continue
        # расширяем цикл назад до его первого появления
        start = tail_start
        while start - 1 >= 0 and ids[start - 1] == ids[start - 1 + p]:
            start -= 1
        return min(n, start + p)
    return None



def find_degeneration(ids):
    """Замечает распад ответа раньше строгого цикла.

    В окне последних 32 токенов у нормального текста обычно больше 15 разных токенов.
    Если разнообразие падает или один токен занимает треть окна, ответ уже ушёл в мусор.
    Возвращает индекс начала такого окна или None.
    """
    W = 32
    if len(ids) < W:
        return None
    from collections import Counter
    window = ids[-W:]
    counts = Counter(window)
    if len(counts) <= 14 or counts.most_common(1)[0][1] >= 11:
        return len(ids) - W
    return None


def trim_to_sentence_end(text):
    """После обрезки мусора убирает оборванный хвост до конца последнего предложения."""
    if not text:
        return text
    best = -1
    for mark in (".", "!", "?", "…", "\n"):
        i = text.rfind(mark)
        if i > best:
            best = i
    if best >= 40:
        return text[:best + 1].rstrip()
    return text.rstrip()


_LOOP_TEXT_RE = None


def trim_degenerate_tail(text):
    """Обрезает хвост ответа, если короткая фраза повторяется подряд много раз."""
    global _LOOP_TEXT_RE
    if not text or len(text) < 40:
        return text
    if _LOOP_TEXT_RE is None:
        import re
        _LOOP_TEXT_RE = re.compile(r"(.{1,60}?)\1{3,}", re.S)
    best = None
    for m in _LOOP_TEXT_RE.finditer(text):
        unit = m.group(1)
        if not unit.strip():
            continue
        if best is None or m.start() < best:
            best = m.start()
    if best is None or best < 10:
        return text
    cut = text[:best].rstrip()
    return cut if len(cut) >= 10 else text

def generate_stream_llamacpp(chat, settings, web_results=None):
    """Потоковая генерация через локальный llama-server (/v1/chat/completions)."""
    minfo = active_model_info()
    messages = build_prompt_messages(chat, web_results=web_results, vision_enabled=bool(minfo.get("vision") and minfo.get("mmproj")))
    prompt_info = getattr(LAST_PROMPT_INFO, "value", None) or {}
    payload = {
        "messages": messages,
        "stream": True,
        "stream_options": {"include_usage": True},
        "temperature": float(settings["temperature"]),
        "top_p": float(settings["top_p"]),
        "top_k": int(settings["top_k"]),
        "repeat_penalty": float(settings["repetition_penalty"]),
        "max_tokens": int(settings["max_new_tokens"]),
    }
    url = f"http://{HOST}:{PORT + 1}/v1/chat/completions"
    req = urllib.request.Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    t0 = time.perf_counter()
    parts = []
    n_tokens = None
    chunks = 0
    try:
        with urllib.request.urlopen(req, timeout=300) as resp:
            for raw in resp:
                if stop_event.is_set():
                    break
                line = raw.decode("utf-8", errors="replace").strip()
                if not line.startswith("data:"):
                    continue
                data_str = line[5:].strip()
                if data_str == "[DONE]":
                    break
                try:
                    ev = json.loads(data_str)
                except Exception:
                    continue
                usage = ev.get("usage")
                if isinstance(usage, dict) and usage.get("completion_tokens"):
                    n_tokens = int(usage["completion_tokens"])
                timings = ev.get("timings")
                if isinstance(timings, dict) and timings.get("predicted_n"):
                    n_tokens = int(timings["predicted_n"])
                choices = ev.get("choices") or []
                if choices:
                    delta = (choices[0].get("delta") or {}).get("content")
                    if delta:
                        parts.append(delta)
                        chunks += 1
                        yield {"type": "token", "text": delta}
    except Exception as e:
        if not stop_event.is_set():
            yield {"type": "error", "message": f"Ошибка llama.cpp: {e}", "text": "".join(parts)}
            return
    elapsed = max(time.perf_counter() - t0, 0.01)
    answer = "".join(parts)
    loop_cut = False
    trimmed = trim_degenerate_tail(answer)
    if trimmed != answer:
        answer = trim_to_sentence_end(trimmed)
        loop_cut = True
    n = n_tokens if n_tokens is not None else max(chunks, len(answer) // 4)
    yield {
        "type": "done", "text": answer, "tokens": n, "seconds": round(elapsed, 2),
        "skills": prompt_info.get("skills") or [],
        "file_read": prompt_info.get("file_read") or [],
        "web_sources": prompt_info.get("web_sources") or [],
        "project": prompt_info.get("project"),
        "prompt_chars": prompt_info.get("prompt_chars"),
        "tps": round(n / elapsed, 1), "stopped": stop_event.is_set(), "loop_cut": loop_cut,
    }


def generate_stream(chat, settings, web_results=None):
    """Генератор событий SSE: token / done / error."""
    if active_backend == "llamacpp":
        yield from generate_stream_llamacpp(chat, settings, web_results=web_results)
        return
    from transformers import TextIteratorStreamer, StoppingCriteria, StoppingCriteriaList

    loop_state = {"cut": None, "checked": 0}

    class StopFlag(StoppingCriteria):
        def __call__(self, input_ids, scores, **kwargs):
            if stop_event.is_set():
                return True
            gen = input_ids[0, prompt_len_box[0]:].tolist()
            # проверяем не на каждом токене, а каждые 2 — дешевле
            if len(gen) >= 6 and len(gen) - loop_state["checked"] >= 2:
                loop_state["checked"] = len(gen)
                cut = find_token_loop(gen)
                if cut is None:
                    cut = find_degeneration(gen)
                if cut is not None:
                    loop_state["cut"] = cut
                    return True
            return False

    prompt_len_box = [0]

    messages = build_prompt_messages(chat, web_results=web_results)
    prompt_info = getattr(LAST_PROMPT_INFO, "value", None) or {}
    temperature = float(settings.get("temperature", 0.7))
    max_new = int(settings.get("max_new_tokens", 2048))

    inputs = tok.apply_chat_template(
        messages, add_generation_prompt=True, return_tensors="pt", return_dict=True,
    ).to(model.device)
    prompt_len = int(inputs["input_ids"].shape[-1])
    prompt_len_box[0] = prompt_len

    streamer = TextIteratorStreamer(tok, skip_prompt=True, skip_special_tokens=True, timeout=600)
    result = {"error": None, "new_tokens": None}

    top_p = float(settings.get("top_p", 0.8))
    top_k = int(settings.get("top_k", 20))
    rep = float(settings.get("repetition_penalty", 1.05))
    gen_kwargs = dict(
        max_new_tokens=max_new,
        repetition_penalty=rep,
        pad_token_id=tok.pad_token_id if tok.pad_token_id is not None else 151643,
        eos_token_id=[151645, 151643],
        use_cache=True,
        streamer=streamer,
        stopping_criteria=StoppingCriteriaList([StopFlag()]),
    )
    if temperature > 0.01:
        gen_kwargs.update(do_sample=True, temperature=temperature, top_p=top_p, top_k=top_k)
    else:
        gen_kwargs.update(do_sample=False)

    def _run():
        try:
            with torch.inference_mode():
                out = model.generate(**inputs, **gen_kwargs)
            result["new_tokens"] = int(out.shape[-1]) - prompt_len
            result["ids"] = out[0][prompt_len:].tolist()
        except Exception as e:
            result["error"] = e
            log("Ошибка генерации:\n" + traceback.format_exc())
            try:
                streamer.end()
            except Exception:
                pass

    th = threading.Thread(target=_run, daemon=True)
    t0 = time.perf_counter()
    th.start()
    pieces = []
    try:
        for piece in streamer:
            if piece:
                pieces.append(piece)
                yield {"type": "token", "text": piece}
    except Exception as e:  # таймаут стримера и т.п.
        result["error"] = result["error"] or e
    finally:
        if th.is_alive() and result["error"] is None and stop_event.is_set():
            pass
    th.join()
    elapsed = max(time.perf_counter() - t0, 1e-6)
    answer = "".join(pieces)
    loop_cut = False
    ids = result.get("ids")
    if ids and result["error"] is None:
        cut = loop_state["cut"]
        if cut is None:
            cut = find_token_loop(ids)
        if cut is None:
            # первое окно, где текст уже распался
            for end in range(32, len(ids) + 1):
                c = find_degeneration(ids[:end])
                if c is not None:
                    cut = c
                    break
        if cut is not None and cut < len(ids):
            kept = [t for t in ids[:cut] if t not in (151645, 151643)]
            answer = tok.decode(kept, skip_special_tokens=True)
            loop_cut = True
            log(f"Обнаружено зацикливание: обрезано {len(ids) - cut} из {len(ids)} токенов")
    trimmed = trim_degenerate_tail(answer)
    if trimmed != answer:
        answer = trimmed
        loop_cut = True
    if loop_cut:
        answer = trim_to_sentence_end(answer)

    if result["error"] is not None:
        err = result["error"]
        if torch is not None and torch.cuda.is_available():
            torch.cuda.empty_cache()
        if is_oom(err):
            yield {"type": "error", "message": "Не хватило видеопамяти. Сократите историю или max_new_tokens.",
                   "text": answer}
        else:
            yield {"type": "error", "message": f"Ошибка генерации: {err}", "text": answer}
        return

    n = result["new_tokens"]
    if n is None:
        n = len(tok.encode(answer, add_special_tokens=False))
    # последний токен может быть EOS — не считаем его как текст, но для скорости это неважно
    yield {"type": "done", "text": answer, "tokens": n, "seconds": round(elapsed, 2),
           "skills": prompt_info.get("skills") or [], "file_read": prompt_info.get("file_read") or [],
           "web_sources": prompt_info.get("web_sources") or [], "project": prompt_info.get("project"),
           "prompt_chars": prompt_info.get("prompt_chars"),
           "tps": round(n / elapsed, 1), "stopped": stop_event.is_set(), "loop_cut": loop_cut}


FAVICON_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32">'
    '<rect width="32" height="32" rx="7" fill="#615CED"/>'
    '<text x="16" y="22.5" font-family="Segoe UI,Arial,sans-serif" font-size="19" '
    'font-weight="600" text-anchor="middle" fill="#FFFFFF">Q</text></svg>'
).encode("utf-8")


# ---------------------------------------------------------------- http
server_ref = {"server": None}


def open_app_window():
    url = f"http://{HOST}:{PORT}/"
    if os.name != "nt":
        if sys.platform.startswith("linux") and not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
            log(f"Графическая сессия не обнаружена. Откройте в браузере: {url}")
            return
        try:
            if sys.platform == "darwin":
                subprocess.Popen(["open", url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            elif shutil.which("xdg-open"):
                subprocess.Popen(["xdg-open", url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            else:
                webbrowser.open(url)
            log("Открыт браузер по умолчанию")
        except Exception:
            try:
                webbrowser.open(url)
            except Exception:
                log(f"Не удалось открыть браузер. Откройте вручную: {url}")
        return
    candidates = [
        os.path.expandvars(r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"),
        os.path.expandvars(r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe"),
        os.path.expandvars(r"%LocalAppData%\Microsoft\Edge\Application\msedge.exe"),
        os.path.expandvars(r"%ProgramFiles%\Google\Chrome\Application\chrome.exe"),
        os.path.expandvars(r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"),
        os.path.expandvars(r"%LocalAppData%\Google\Chrome\Application\chrome.exe"),
    ]
    for exe in candidates:
        if exe and os.path.isfile(exe):
            try:
                subprocess.Popen([exe, f"--app={url}", "--window-size=1180,780"],
                                 close_fds=True)
                log(f"Открыто окно приложения: {exe}")
                return
            except Exception as e:
                log(f"Не удалось запустить {exe}: {e}")
    webbrowser.open(url)
    log("Открыт браузер по умолчанию")


def probe_existing():
    try:
        with urllib.request.urlopen(f"http://{HOST}:{PORT}/api/status", timeout=2) as r:
            data = json.loads(r.read().decode("utf-8"))
            return data.get("app") == APP_ID
    except Exception:
        return False


class QuietThreadingHTTPServer(ThreadingHTTPServer):
    """Не пишет traceback, когда браузер закрывает keep-alive соединение (WinError 10054 и т.п.)."""
    daemon_threads = True

    def handle_error(self, request, client_address):
        e = sys.exc_info()[1]
        if isinstance(e, (ConnectionResetError, ConnectionAbortedError, BrokenPipeError, TimeoutError)):
            return
        log("Ошибка обработки запроса:\n" + traceback.format_exc())



# ---------------------------------------------------------------- model catalog & downloader
MODEL_CATALOG = [
    {
        "id": "qwen3-4b-instruct-q4",
        "name": "Qwen3-4B-Instruct-2507 (Q4_K_M)",
        "desc": "Быстрая универсальная модель по умолчанию (50+ ток/с на RTX 4050, от 4 ГБ VRAM)",
        "size_gb": 2.5,
        "vram_gb": 4,
        "vision": False,
        "files": [
            {
                "filename": "Qwen3-4B-Instruct-2507-Q4_K_M.gguf",
                "alt_filenames": ["Qwen_Qwen3-4B-Instruct-2507-Q4_K_M.gguf"],
                "url": "https://huggingface.co/bartowski/Qwen_Qwen3-4B-Instruct-2507-GGUF/resolve/main/Qwen_Qwen3-4B-Instruct-2507-Q4_K_M.gguf",
            }
        ],
    },
    {
        "id": "qwen25-vl-3b-q4",
        "name": "Qwen2.5-VL-3B-Instruct (Vision · Q4_K_M)",
        "desc": "Зрение (Vision): понимает скриншоты, фото, таблицы и текст на картинках (GGUF + mmproj, от 4 ГБ VRAM)",
        "size_gb": 2.8,
        "vram_gb": 4,
        "vision": True,
        "files": [
            {
                "filename": "Qwen2.5-VL-3B-Instruct-Q4_K_M.gguf",
                "url": "https://huggingface.co/ggml-org/Qwen2.5-VL-3B-Instruct-GGUF/resolve/main/Qwen2.5-VL-3B-Instruct-Q4_K_M.gguf",
            },
            {
                "filename": "mmproj-Qwen2.5-VL-3B-Instruct-Q8_0.gguf",
                "url": "https://huggingface.co/ggml-org/Qwen2.5-VL-3B-Instruct-GGUF/resolve/main/mmproj-Qwen2.5-VL-3B-Instruct-Q8_0.gguf",
            },
        ],
    },
    {
        "id": "qwen3-8b-q4",
        "name": "Qwen3-8B (Q4_K_M)",
        "desc": "Старшая модель для сложного кода, анализа и текстов (рекомендуется 8+ ГБ VRAM)",
        "size_gb": 5.0,
        "vram_gb": 8,
        "vision": False,
        "files": [
            {
                "filename": "Qwen_Qwen3-8B-Q4_K_M.gguf",
                "url": "https://huggingface.co/bartowski/Qwen_Qwen3-8B-GGUF/resolve/main/Qwen_Qwen3-8B-Q4_K_M.gguf",
            }
        ],
    },
    {
        "id": "deepseek-r1-7b-q4",
        "name": "DeepSeek-R1-Distill-Qwen-7B (Q4_K_M)",
        "desc": "Модель для пошаговых рассуждений, математики и логических задач (рекомендуется 8+ ГБ VRAM)",
        "size_gb": 4.7,
        "vram_gb": 8,
        "vision": False,
        "files": [
            {
                "filename": "DeepSeek-R1-Distill-Qwen-7B-Q4_K_M.gguf",
                "url": "https://huggingface.co/bartowski/DeepSeek-R1-Distill-Qwen-7B-GGUF/resolve/main/DeepSeek-R1-Distill-Qwen-7B-Q4_K_M.gguf",
            }
        ],
    },
]

_dl_lock = threading.Lock()
_dl_cancel_event = threading.Event()
_dl_state = {
    "status": "idle",
    "catalog_id": "",
    "current_file": "",
    "file_index": 0,
    "file_count": 0,
    "downloaded_bytes": 0,
    "total_bytes": 0,
    "percent": 0.0,
    "speed_mbps": 0.0,
    "error": "",
}


def _models_dir():
    d = os.path.join(BASE_DIR, "models")
    os.makedirs(d, exist_ok=True)
    return d


def _normalize_gguf_url(raw_url):
    u = (raw_url or "").strip()
    if not u.startswith("https://"):
        raise ValueError("Разрешены только безопасные HTTPS-ссылки (https://...)")
    parsed = urlparse(u)
    if not parsed.netloc:
        raise ValueError("Некорректный URL")
    if parsed.netloc.lower() in ("huggingface.co", "www.huggingface.co") and "/blob/" in parsed.path:
        u = u.replace("/blob/", "/resolve/", 1)
        parsed = urlparse(u)
    path_name = unquote(os.path.basename(parsed.path))
    if not path_name.lower().endswith(".gguf"):
        raise ValueError("Ссылка должна указывать на файл .gguf")
    safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", path_name).strip("._")
    if not safe_name.lower().endswith(".gguf"):
        safe_name += ".gguf"
    return u, safe_name


def _find_installed_file(fentry):
    mdir = _models_dir()
    cands = [fentry["filename"]] + list(fentry.get("alt_filenames") or [])
    for fn in cands:
        p = os.path.join(mdir, fn)
        if _is_gguf_file(p):
            return fn, os.path.getsize(p)
    return None, 0


def get_models_catalog_payload():
    mdir = _models_dir()
    active = active_model_info()
    active_paths = {os.path.normcase(os.path.abspath(p)) for p in (active.get("path"), active.get("mmproj")) if p}
    cat = []
    for item in MODEL_CATALOG:
        all_ok = True
        total_sz = 0
        installed_names = []
        for fe in item["files"]:
            fn, sz = _find_installed_file(fe)
            if fn:
                total_sz += sz
                installed_names.append(fn)
            else:
                all_ok = False
        is_active = any(os.path.normcase(os.path.abspath(os.path.join(mdir, fn))) in active_paths for fn in installed_names)
        cat.append({
            "id": item["id"],
            "name": item["name"],
            "desc": item["desc"],
            "size_gb": item["size_gb"],
            "vram_gb": item["vram_gb"],
            "vision": item["vision"],
            "installed": all_ok,
            "active": is_active,
            "primary_filename": installed_names[0] if installed_names else item["files"][0]["filename"],
            "installed_files": installed_names,
            "size_mb": round(total_sz / (1024 * 1024), 1) if total_sz else 0,
        })
    local = []
    try:
        for name in sorted(os.listdir(mdir)):
            if not name.lower().endswith(".gguf"):
                continue
            p = os.path.join(mdir, name)
            if not _is_gguf_file(p):
                continue
            norm = os.path.normcase(os.path.abspath(p))
            local.append({
                "filename": name,
                "size_mb": round(os.path.getsize(p) / (1024 * 1024), 1),
                "is_mmproj": _is_mmproj_name(name),
                "active": norm in active_paths,
            })
    except OSError:
        pass
    with _dl_lock:
        dl = dict(_dl_state)
    return {"ok": True, "catalog": cat, "local_gguf": local, "download": dl}


def _download_worker(jobs, catalog_id=""):
    mdir = _models_dir()
    try:
        for idx, job in enumerate(jobs):
            if _dl_cancel_event.is_set():
                with _dl_lock:
                    _dl_state.update({"status": "cancelled", "speed_mbps": 0.0, "error": ""})
                return
            url = job["url"]
            filename = job["filename"]
            final_path = os.path.join(mdir, filename)
            part_path = final_path + ".part"
            if _is_gguf_file(final_path):
                continue
            with _dl_lock:
                _dl_state.update({
                    "status": "downloading",
                    "catalog_id": catalog_id,
                    "current_file": filename,
                    "file_index": idx + 1,
                    "file_count": len(jobs),
                    "downloaded_bytes": 0,
                    "total_bytes": 0,
                    "percent": 0.0,
                    "speed_mbps": 0.0,
                    "error": "",
                })
            req = urllib.request.Request(url, headers={"User-Agent": f"qwen3-desktop-chat/{APP_VERSION}"})
            t_start = time.perf_counter()
            done_bytes = 0
            try:
                with urllib.request.urlopen(req, timeout=30) as resp:
                    total = int(resp.headers.get("Content-Length") or 0)
                    with _dl_lock:
                        _dl_state["total_bytes"] = total
                    with open(part_path, "wb") as out:
                        while True:
                            if _dl_cancel_event.is_set():
                                break
                            chunk = resp.read(262144)
                            if not chunk:
                                break
                            out.write(chunk)
                            done_bytes += len(chunk)
                            dt = max(time.perf_counter() - t_start, 0.05)
                            pct = round(done_bytes * 100.0 / total, 1) if total > 0 else 0.0
                            spd = round((done_bytes / (1024 * 1024)) / dt, 2)
                            with _dl_lock:
                                _dl_state["downloaded_bytes"] = done_bytes
                                _dl_state["percent"] = min(100.0, pct)
                                _dl_state["speed_mbps"] = spd
                if _dl_cancel_event.is_set():
                    try:
                        os.remove(part_path)
                    except OSError:
                        pass
                    with _dl_lock:
                        _dl_state.update({"status": "cancelled", "speed_mbps": 0.0, "error": ""})
                    return
                if os.path.getsize(part_path) < 1024 * 1024:
                    raise RuntimeError("Скачанный файл слишком мал (возможно, неверная ссылка)")
                os.replace(part_path, final_path)
                log(f"Модель скачана: {filename}")
            except Exception:
                try:
                    if os.path.exists(part_path):
                        os.remove(part_path)
                except OSError:
                    pass
                raise
        with _dl_lock:
            _dl_state.update({"status": "done", "percent": 100.0, "speed_mbps": 0.0, "error": ""})
    except Exception as e:
        log(f"Ошибка скачивания модели: {e}")
        with _dl_lock:
            _dl_state.update({"status": "error", "speed_mbps": 0.0, "error": str(e)[:300]})


def start_model_download(catalog_id="", raw_url="", mmproj_url=""):
    with _dl_lock:
        if _dl_state["status"] == "downloading":
            return False, "Уже идёт загрузка другой модели", 409
    jobs = []
    if catalog_id:
        item = next((c for c in MODEL_CATALOG if c["id"] == catalog_id), None)
        if not item:
            return False, "Модель не найдена в каталоге", 404
        for fe in item["files"]:
            fn, _ = _find_installed_file(fe)
            if not fn:
                jobs.append({"url": fe["url"], "filename": fe["filename"]})
        if not jobs:
            return True, "Модель уже скачана", 200
    elif raw_url:
        try:
            u, fn = _normalize_gguf_url(raw_url)
        except ValueError as e:
            return False, str(e), 400
        jobs.append({"url": u, "filename": fn})
        if mmproj_url:
            try:
                mu, mfn = _normalize_gguf_url(mmproj_url)
            except ValueError as e:
                return False, "mmproj: " + str(e), 400
            jobs.append({"url": mu, "filename": mfn})
    else:
        return False, "Укажите модель из каталога или ссылку на .gguf", 400

    _dl_cancel_event.clear()
    with _dl_lock:
        _dl_state.update({
            "status": "downloading",
            "catalog_id": catalog_id or "",
            "current_file": jobs[0]["filename"],
            "file_index": 1,
            "file_count": len(jobs),
            "downloaded_bytes": 0,
            "total_bytes": 0,
            "percent": 0.0,
            "speed_mbps": 0.0,
            "error": "",
        })
    threading.Thread(target=_download_worker, args=(jobs, catalog_id or ""), daemon=True).start()
    return True, "Загрузка начата", 200


def delete_local_model_file(filename):
    if not filename or "/" in filename or "\\" in filename or ".." in filename or not filename.lower().endswith(".gguf"):
        return False, "Некорректное имя файла", 400
    mdir = _models_dir()
    target = os.path.abspath(os.path.join(mdir, filename))
    if os.path.normcase(os.path.dirname(target)) != os.path.normcase(os.path.abspath(mdir)):
        return False, "Некорректный путь", 400
    if not os.path.isfile(target):
        return False, "Файл не найден", 404
    active = active_model_info()
    active_paths = {os.path.normcase(os.path.abspath(p)) for p in (active.get("path"), active.get("mmproj")) if p}
    if os.path.normcase(target) in active_paths and is_model_loaded():
        return False, "Эта модель сейчас активна. Сначала переключитесь на другую модель или выгрузите VRAM.", 409
    try:
        os.remove(target)
        log(f"Удалена модель: {filename}")
        return True, "Удалено", 200
    except Exception as e:
        return False, f"Не удалось удалить: {e}", 500


# ---------------------------------------------------------------- auto-updater (GitHub Releases)
_ALLOWED_UPDATE_ROOT_FILES = {
    "qwen_app.py", "qwen_ui.html", "setup.bat", "run-chat-app.bat",
    "launch_qwen_app.vbs", "setup.sh", "run.sh", "requirements.txt", "README.md", "README.ru.md", "LICENSE", "qwen_app.ico",
}


def _parse_semver(v):
    nums = [int(x) for x in re.findall(r"\d+", str(v or ""))[:3]]
    while len(nums) < 3:
        nums.append(0)
    return tuple(nums)


def check_github_update():
    url = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
    req = urllib.request.Request(url, headers={
        "User-Agent": f"qwen3-desktop-chat/{APP_VERSION}",
        "Accept": "application/vnd.github+json",
    })
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return {"ok": True, "current": APP_VERSION, "latest": APP_VERSION, "has_update": False,
                    "release_url": f"https://github.com/{GITHUB_REPO}/releases", "notes": "Релизы ещё не опубликованы.", "zip_url": ""}
        return {"ok": False, "current": APP_VERSION, "error": f"GitHub HTTP {e.code}"}
    except Exception as e:
        return {"ok": False, "current": APP_VERSION, "error": f"Нет связи с GitHub: {str(e)[:140]}"}

    tag = str(data.get("tag_name") or "").strip()
    latest = tag.lstrip("vV") or APP_VERSION
    has_upd = _parse_semver(latest) > _parse_semver(APP_VERSION)
    zip_url = ""
    for asset in data.get("assets") or []:
        aname = str(asset.get("name") or "").lower()
        dl = str(asset.get("browser_download_url") or "")
        if aname.endswith(".zip") and dl.startswith("https://"):
            zip_url = dl
            break
    if not zip_url:
        zip_url = str(data.get("zipball_url") or "")
    return {
        "ok": True,
        "current": APP_VERSION,
        "latest": latest,
        "has_update": has_upd,
        "release_url": str(data.get("html_url") or f"https://github.com/{GITHUB_REPO}/releases"),
        "notes": str(data.get("body") or "")[:2000],
        "zip_url": zip_url,
    }


def apply_github_update(zip_url=""):
    import io, zipfile
    if not zip_url:
        chk = check_github_update()
        if not chk.get("ok"):
            return False, chk.get("error") or "Не удалось проверить релиз", []
        zip_url = chk.get("zip_url") or ""
    if not zip_url.startswith("https://"):
        return False, "Некорректная ссылка на архив обновления", []
    host = urlparse(zip_url).netloc.lower()
    if not (host.endswith("github.com") or host.endswith("githubusercontent.com")):
        return False, "Разрешены обновления только с GitHub", []

    req = urllib.request.Request(zip_url, headers={"User-Agent": f"qwen3-desktop-chat/{APP_VERSION}"})
    try:
        with urllib.request.urlopen(req, timeout=45) as resp:
            raw = resp.read(50 * 1024 * 1024 + 1)
        if len(raw) > 50 * 1024 * 1024:
            return False, "Архив обновления слишком большой", []
    except Exception as e:
        return False, f"Ошибка скачивания обновления: {e}", []

    updated = []
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            names = [n for n in zf.namelist() if not n.endswith("/")]
            prefix = ""
            top_dirs = {n.split("/", 1)[0] for n in names if "/" in n}
            if len(top_dirs) == 1 and all("/" in n for n in names):
                cand = next(iter(top_dirs)) + "/"
                if any(n == cand + "qwen_app.py" for n in names):
                    prefix = cand
            for member in names:
                rel = member[len(prefix):] if prefix and member.startswith(prefix) else member
                rel = rel.replace("\\", "/").lstrip("/")
                if ".." in rel.split("/"):
                    continue
                allowed = False
                if rel in _ALLOWED_UPDATE_ROOT_FILES:
                    allowed = True
                elif rel.startswith("skills/") and rel.count("/") == 1 and rel.lower().endswith(".md"):
                    allowed = True
                if not allowed:
                    continue
                dst = os.path.join(BASE_DIR, *rel.split("/"))
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                content = zf.read(member)
                if os.path.isfile(dst):
                    try:
                        shutil.copy2(dst, dst + ".bak")
                    except Exception:
                        pass
                tmp = dst + ".tmp"
                with open(tmp, "wb") as f:
                    f.write(content)
                if os.name != "nt" and rel in ("setup.sh", "run.sh"):
                    os.chmod(tmp, 0o755)
                os.replace(tmp, dst)
                updated.append(rel)
    except Exception as e:
        return False, f"Ошибка распаковки архива: {e}", updated

    if not updated:
        return False, "В архиве не найдено файлов приложения для обновления", []
    log(f"Обновление применено ({len(updated)} файлов): {', '.join(updated[:10])}")
    return True, "Обновлено! Перезапустите приложение.", updated


def _restart_app_async():
    def _do():
        time.sleep(0.5)
        try:
            waiter = "import os, sys, time, subprocess\npid = int(sys.argv[1])\nif os.name == 'nt':\n    import ctypes\n    k = ctypes.WinDLL('kernel32', use_last_error=True)\n    k.OpenProcess.restype = ctypes.c_void_p\n    k.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_ulong]\n    k.CloseHandle.argtypes = [ctypes.c_void_p]\n    h = k.OpenProcess(0x00100000, False, pid)\n    if h:\n        k.WaitForSingleObject(h, 30000)\n        k.CloseHandle(h)\nelse:\n    for _ in range(300):\n        try:\n            os.kill(pid, 0)\n        except OSError:\n            break\n        time.sleep(0.1)\ntime.sleep(0.3)\nflags = getattr(subprocess, 'CREATE_NO_WINDOW', 0) if os.name == 'nt' else 0\nsubprocess.Popen([sys.executable] + sys.argv[2:], cwd=os.path.dirname(os.path.abspath(sys.argv[2])), creationflags=flags)"
            subprocess.Popen([sys.executable, "-c", waiter, str(os.getpid()), os.path.abspath(__file__)] + sys.argv[1:],
                             cwd=BASE_DIR, creationflags=_no_window_flags(),
                             **({"start_new_session": True} if os.name != "nt" else {}))
        except Exception as e:
            log(f"Ошибка перезапуска: {e}")
        shutdown_later()
    threading.Thread(target=_do, daemon=True).start()


# ---------------------------------------------------------------- OpenAI-compatible API
import math as _math
import base64 as _base64
import queue as _queue

_openai_serial = threading.Lock()


class _ApiError(Exception):
    def __init__(self, status, message, code="invalid_request_error", param=None):
        super().__init__(message)
        self.status = status
        self.message = message
        self.code = code
        self.param = param


def _openai_models():
    active = selected_model_id()
    data = []
    for m in discover_models():
        if not m["available"]:
            continue
        data.append({
            "id": m["id"],
            "object": "model",
            "created": 0,
            "owned_by": "local",
            "name": m["label"],
            "backend": m["backend"],
            "vision": bool(m.get("vision")),
            "active": m["id"] == active,
        })
    data.sort(key=lambda m: not m["active"])
    return {"object": "list", "data": data}


def _openai_resolve_model(requested):
    if requested is None or requested == "":
        return None
    if not isinstance(requested, str):
        raise _ApiError(400, "'model' must be a string.", param="model")
    if requested.lower() in ("auto", "default", "local"):
        return None
    models = [m for m in discover_models() if m["available"]]
    low = requested.strip().lower()
    for m in models:
        names = {m["id"].lower(), m["label"].lower()}
        if m["path"]:
            base = os.path.basename(m["path"])
            names.add(base.lower())
            if base.lower().endswith(".gguf"):
                names.add(base[:-5].lower())
        if low in names:
            return m["id"]
    raise _ApiError(404, f"The model '{requested}' does not exist locally. See GET /v1/models.",
                    code="model_not_found", param="model")


def _openai_image_url(part):
    img = part.get("image_url")
    url = img.get("url") if isinstance(img, dict) else img
    if not isinstance(url, str) or not url:
        raise _ApiError(400, "image_url must contain a URL.", param="messages")
    if url.startswith("data:image/"):
        try:
            head, b64 = url.split(",", 1)
            if ";base64" not in head:
                raise ValueError("not base64")
            raw = _base64.b64decode(b64, validate=False)
            if not raw:
                raise ValueError("empty")
        except Exception:
            raise _ApiError(400, "Invalid base64 image.", param="messages")
        return url
    parsed = urlparse(url)
    if parsed.scheme in ("http", "https") and parsed.netloc:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": f"qwen3-desktop-chat/{APP_VERSION}"})
            with urllib.request.urlopen(req, timeout=15) as r:
                ctype = (r.headers.get("Content-Type") or "").split(";")[0].strip().lower()
                raw = r.read(20 * 1024 * 1024 + 1)
            if len(raw) > 20 * 1024 * 1024:
                raise ValueError("image too large")
            if not ctype.startswith("image/"):
                raise ValueError("URL did not return an image")
            return f"data:{ctype};base64," + _base64.b64encode(raw).decode("ascii")
        except Exception as e:
            raise _ApiError(400, f"Could not load image: {e}", param="messages")
    raise _ApiError(400, "Images must be base64 data URIs or http(s) URLs.", param="messages")


def _openai_number(body, key, default, lo, hi, integer=False):
    v = body.get(key)
    if v is None:
        return default
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not _math.isfinite(v):
        raise _ApiError(400, f"'{key}' must be a number.", param=key)
    if integer:
        if int(v) != v:
            raise _ApiError(400, f"'{key}' must be an integer.", param=key)
        v = int(v)
    if v < lo or v > hi:
        raise _ApiError(400, f"'{key}' must be between {lo} and {hi}.", param=key)
    return v


def _openai_parse(body):
    messages = body.get("messages")
    if not isinstance(messages, list) or not messages:
        raise _ApiError(400, "'messages' must be a non-empty array.", param="messages")
    stream = body.get("stream", False)
    if stream is None:
        stream = False
    if not isinstance(stream, bool):
        raise _ApiError(400, "'stream' must be a boolean.", param="stream")
    if body.get("n") not in (None, 1):
        raise _ApiError(400, "Only n=1 is supported.", param="n")
    settings = dict(store["settings"])
    temperature = _openai_number(body, "temperature", float(settings.get("temperature", 0.7)), 0, 2)
    key = "max_completion_tokens" if body.get("max_completion_tokens") is not None else "max_tokens"
    max_tokens = _openai_number(body, key, int(settings.get("max_new_tokens", 2048)), 1, 131072, integer=True)
    top_p = _openai_number(body, "top_p", float(settings.get("top_p", 0.85)), 0, 1)
    stop = body.get("stop")
    if stop is None:
        stops = []
    elif isinstance(stop, str):
        stops = [stop] if stop else []
    elif isinstance(stop, list) and all(isinstance(x, str) for x in stop):
        stops = [x for x in stop if x]
    else:
        raise _ApiError(400, "'stop' must be a string or an array of strings.", param="stop")

    out = []
    has_images = False
    for m in messages:
        if not isinstance(m, dict):
            raise _ApiError(400, "Each message must be an object.", param="messages")
        role = m.get("role")
        if role not in ("system", "developer", "user", "assistant", "tool", "function"):
            raise _ApiError(400, f"Unsupported message role: {role}", param="messages")
        content = m.get("content")
        msg = {"role": "system" if role == "developer" else role}
        if content is None:
            msg["content"] = None if m.get("tool_calls") else ""
        elif isinstance(content, str):
            msg["content"] = content
        elif isinstance(content, list):
            parts = []
            for p in content:
                if not isinstance(p, dict):
                    raise _ApiError(400, "Content parts must be objects.", param="messages")
                typ = p.get("type")
                if typ in ("text", "input_text"):
                    if not isinstance(p.get("text"), str):
                        raise _ApiError(400, "Text part must contain text.", param="messages")
                    parts.append({"type": "text", "text": p["text"]})
                elif typ == "image_url":
                    parts.append({"type": "image_url", "image_url": {"url": _openai_image_url(p)}})
                    has_images = True
                else:
                    raise _ApiError(400, f"Unsupported content part type: {typ}", param="messages")
            if any(p["type"] == "image_url" for p in parts):
                msg["content"] = parts
            else:
                msg["content"] = "\n".join(p["text"] for p in parts)
        else:
            raise _ApiError(400, "Message content must be a string or an array.", param="messages")
        for k in ("name", "tool_calls", "tool_call_id", "function_call"):
            if k in m:
                msg[k] = m[k]
        out.append(msg)

    payload = {
        "messages": out,
        "stream": stream,
        "temperature": temperature,
        "top_p": top_p,
        "max_tokens": max_tokens,
    }
    if stops:
        payload["stop"] = stops
    for k in ("tools", "tool_choice", "parallel_tool_calls", "response_format", "seed",
              "frequency_penalty", "presence_penalty", "stream_options", "chat_template_kwargs"):
        if body.get(k) is not None:
            payload[k] = body[k]
    return payload, has_images


def _openai_transformers(payload, cancel):
    """Generate from the Transformers backend, yielding text pieces and a final metadata dict."""
    from transformers import TextIteratorStreamer, StoppingCriteria, StoppingCriteriaList

    msgs = []
    for m in payload["messages"]:
        content = m.get("content")
        if isinstance(content, list):
            raise _ApiError(400, "The Transformers backend does not support images. Use a Vision GGUF model.")
        text = content or ""
        if m.get("tool_calls"):
            text += "\n" + json.dumps(m["tool_calls"], ensure_ascii=False)
        role = m["role"]
        if role in ("tool", "function"):
            role = "user"
            text = "[Tool result]\n" + text
        msgs.append({"role": role, "content": text})
    if payload.get("tools"):
        tool_text = "Available tools:\n" + json.dumps(payload["tools"], ensure_ascii=False)
        if msgs and msgs[0]["role"] == "system":
            msgs[0]["content"] += "\n\n" + tool_text
        else:
            msgs.insert(0, {"role": "system", "content": tool_text})

    inputs = tok.apply_chat_template(msgs, add_generation_prompt=True, return_tensors="pt", return_dict=True).to(model.device)
    prompt_len = int(inputs["input_ids"].shape[-1])
    max_new = int(payload["max_tokens"])
    stops = payload.get("stop") or []
    flags = {"stop": False}

    class StopFlag(StoppingCriteria):
        def __call__(self, input_ids, scores, **kwargs):
            if cancel.is_set() or stop_event.is_set():
                return True
            if stops:
                tail = tok.decode(input_ids[0, prompt_len:], skip_special_tokens=True)
                if any(s in tail for s in stops):
                    flags["stop"] = True
                    return True
            return False

    streamer = TextIteratorStreamer(tok, skip_prompt=True, skip_special_tokens=True, timeout=600)
    eos = getattr(model.generation_config, "eos_token_id", None)
    if eos is None:
        eos = tok.eos_token_id
    kwargs = dict(max_new_tokens=max_new, streamer=streamer,
                  stopping_criteria=StoppingCriteriaList([StopFlag()]),
                  pad_token_id=tok.pad_token_id if tok.pad_token_id is not None else tok.eos_token_id,
                  eos_token_id=eos,
                  repetition_penalty=float(store["settings"].get("repetition_penalty", 1.0)),
                  use_cache=True)
    temperature = float(payload["temperature"])
    if temperature > 0.01:
        kwargs.update(do_sample=True, temperature=temperature,
                      top_p=float(payload["top_p"]) or 1.0,
                      top_k=int(store["settings"].get("top_k", 20)))
    else:
        kwargs.update(do_sample=False)
    result = {"error": None, "ids": []}

    def run():
        try:
            with torch.inference_mode():
                generated = model.generate(**inputs, **kwargs)
            result["ids"] = generated[0, prompt_len:].tolist()
        except Exception as e:
            result["error"] = e
            log("OpenAI API Transformers error:\n" + traceback.format_exc())
        finally:
            try:
                streamer.end()
            except Exception:
                pass

    th = threading.Thread(target=run, daemon=True)
    th.start()
    pending = ""
    stopped = False
    hold = max([len(s) for s in stops] or [1]) - 1
    try:
        for piece in streamer:
            if not piece:
                continue
            pending += piece
            positions = [pending.find(s) for s in stops if s in pending]
            if positions:
                cut = min(positions)
                if cut:
                    yield {"text": pending[:cut]}
                pending = ""
                stopped = True
                break
            if len(pending) > hold:
                emit = pending[:len(pending) - hold] if hold else pending
                pending = pending[len(emit):]
                if emit:
                    yield {"text": emit}
        if pending and not stopped:
            yield {"text": pending}
    finally:
        if th.is_alive():
            cancel.set()
        th.join()
    if result["error"] is not None:
        raise result["error"]
    ids = result["ids"]
    eos_ids = set(eos if isinstance(eos, (list, tuple)) else [eos])
    finish = "length" if len(ids) >= max_new and not stopped and not flags["stop"] and (not ids or ids[-1] not in eos_ids) else "stop"
    yield {"final": True, "finish_reason": finish,
           "usage": {"prompt_tokens": prompt_len, "completion_tokens": len(ids),
                     "total_tokens": prompt_len + len(ids)}}


# ---------------------------------------------------------------- Piper offline TTS
import hashlib as _hashlib
import importlib.util as _importlib_util
import tempfile as _tempfile
import wave as _wave
import zipfile as _zipfile

_TTS_VOICES = {
    "ru": {
        "id": "ru_RU-irina-medium",
        "path": "ru/ru_RU/irina/medium/ru_RU-irina-medium",
        "size": 63221984,
        "sha256": "4b728cb782e535c3042df35a7f29c08a720e72ceb3ad681d5bc786db4011fadd",
    },
    "en": {
        "id": "en_US-lessac-medium",
        "path": "en/en_US/lessac/medium/en_US-lessac-medium",
        "size": 63201294,
        "sha256": "5efe09e69902187827af646e1a6e9d269dee769f9877d17b16b1b46eeaaf019f",
    },
}
_PIPER_PACKAGE = "piper-tts==1.9.2"
_tts_lock = threading.Lock()
_tts_state = {"state": "idle", "message": "", "downloaded": 0, "total": 0, "lang": ""}


def _tts_dir():
    d = os.path.join(_models_dir(), "tts")
    os.makedirs(d, exist_ok=True)
    return d


def _tts_console_python():
    exe = sys.executable
    if os.name == "nt" and os.path.basename(exe).lower() == "pythonw.exe":
        alt = os.path.join(os.path.dirname(exe), "python.exe")
        if os.path.isfile(alt):
            return alt
    return exe


def _piper_python_dir():
    return os.path.join(_models_dir(), "tts", "piper-python")


def _find_piper():
    local = _piper_python_dir()
    if os.path.isfile(os.path.join(local, "piper_tts", "__init__.py")) or os.path.isfile(os.path.join(local, "piper", "__init__.py")):
        return {"kind": "python", "path": _tts_console_python(), "lib": local}
    try:
        if _importlib_util.find_spec("piper_tts") is not None or _importlib_util.find_spec("piper") is not None:
            return {"kind": "python", "path": _tts_console_python(), "lib": ""}
    except Exception:
        pass
    return None


def _tts_voice_files(lang):
    base = os.path.join(_models_dir(), "tts", _TTS_VOICES[lang]["id"] + ".onnx")
    return base, base + ".json"


def _tts_voice_ready(lang):
    model_path, cfg = _tts_voice_files(lang)
    try:
        return (os.path.isfile(model_path) and os.path.getsize(model_path) == _TTS_VOICES[lang]["size"]
                and os.path.isfile(cfg) and os.path.getsize(cfg) > 0)
    except OSError:
        return False


def _tts_can_autoinstall():
    try:
        if _importlib_util.find_spec("pip") is not None or _importlib_util.find_spec("ensurepip") is not None:
            return True
    except Exception:
        pass
    return bool(shutil.which("uv"))


def tts_status():
    engine = _find_piper()
    voices = {}
    for lang, v in _TTS_VOICES.items():
        voices[lang] = {"id": v["id"], "downloaded": _tts_voice_ready(lang), "size": v["size"]}
    can_install = bool(engine) or _tts_can_autoinstall()
    return {
        "ok": True,
        "installed": bool(engine),
        "available": can_install,
        "engine": "piper" if engine else ("browser" if not can_install else "piper"),
        "engine_type": engine["kind"] if engine else None,
        "device": "cpu",
        "vram_mb": 0,
        "fallback": "browser",
        "voices": voices,
        "downloaded_voices": [v["id"] for v in voices.values() if v["downloaded"]],
        "progress": dict(_tts_state),
    }


def _tts_download(url, dest, expected_size=None, sha256=None):
    tmp = dest + ".part"
    h = _hashlib.sha256()
    done = 0
    try:
        req = urllib.request.Request(url, headers={"User-Agent": f"qwen3-desktop-chat/{APP_VERSION}"})
        with urllib.request.urlopen(req, timeout=30) as r, open(tmp, "wb") as f:
            total = int(r.headers.get("Content-Length") or expected_size or 0)
            _tts_state.update(downloaded=0, total=total)
            while True:
                chunk = r.read(256 * 1024)
                if not chunk:
                    break
                f.write(chunk)
                h.update(chunk)
                done += len(chunk)
                _tts_state["downloaded"] = done
        if done == 0:
            raise RuntimeError("Скачан пустой файл")
        if expected_size and done != expected_size:
            raise RuntimeError("Файл скачан не полностью")
        if sha256 and h.hexdigest() != sha256:
            raise RuntimeError("Контрольная сумма скачанного файла не совпадает")
        os.replace(tmp, dest)
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass


def _ensure_piper():
    engine = _find_piper()
    if engine:
        return engine
    if not _tts_can_autoinstall():
        raise RuntimeError("Piper не установлен")
    d = _tts_dir()
    py = _tts_console_python()
    _tts_state.update(state="downloading", message="Устанавливаю Piper...", downloaded=0, total=0)
    errors = []
    with _tempfile.TemporaryDirectory(prefix="piper-", dir=d) as staging:
        target = os.path.join(staging, "lib")
        commands = []
        if _importlib_util.find_spec("pip") is not None:
            commands.append([py, "-m", "pip", "install", "--disable-pip-version-check", "--no-input",
                             "--only-binary=:all:", "--target", target, _PIPER_PACKAGE])
        uv = shutil.which("uv")
        if uv:
            commands.append([uv, "pip", "install", "--python", py, "--only-binary", ":all:",
                             "--target", target, _PIPER_PACKAGE])
        if not commands and _importlib_util.find_spec("ensurepip") is not None:
            boot = subprocess.run([py, "-m", "ensurepip", "--upgrade"], stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, timeout=120, creationflags=_no_window_flags())
            if boot.returncode == 0:
                commands.append([py, "-m", "pip", "install", "--disable-pip-version-check", "--no-input",
                                 "--only-binary=:all:", "--target", target, _PIPER_PACKAGE])
        installed = False
        for cmd in commands:
            try:
                proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                      timeout=600, creationflags=_no_window_flags())
                if proc.returncode == 0 and (os.path.isdir(os.path.join(target, "piper_tts")) or os.path.isdir(os.path.join(target, "piper"))):
                    installed = True
                    break
                errors.append(proc.stderr.decode("utf-8", errors="replace")[-500:])
            except Exception as e:
                errors.append(str(e))
        if not installed:
            raise RuntimeError("Не удалось установить Piper: " + " | ".join(errors))
        dst = _piper_python_dir()
        if os.path.isdir(dst):
            shutil.rmtree(dst)
        os.replace(target, dst)
    engine = _find_piper()
    if not engine:
        raise RuntimeError("Не удалось установить Piper")
    return engine


def _ensure_tts_voice(lang):
    if _tts_voice_ready(lang):
        return _tts_voice_files(lang)
    v = _TTS_VOICES[lang]
    _tts_dir()
    model_path, cfg = _tts_voice_files(lang)
    base = "https://huggingface.co/rhasspy/piper-voices/resolve/main/" + v["path"]
    _tts_state.update(state="downloading", message="Скачиваю голос " + v["id"], downloaded=0, total=v["size"], lang=lang)
    _tts_download(base + ".onnx.json", cfg)
    with open(cfg, "r", encoding="utf-8") as f:
        json.load(f)
    _tts_download(base + ".onnx", model_path, expected_size=v["size"], sha256=v["sha256"])
    return model_path, cfg


def clean_tts_text(text):
    s = str(text or "")
    s = re.sub(r"<think>[\s\S]*?</think>", " ", s, flags=re.I)
    s = re.sub(r"(\x60{3,}|~{3,})[\s\S]*?(?:\1|$)", " ", s)
    s = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", s)
    s = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", s)
    s = re.sub(r"https?://\S+|www\.\S+", " ", s)
    s = re.sub(r"<[^>]+>", " ", s)
    s = _html.unescape(s)
    s = re.sub(r"(?m)^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$", " ", s)
    s = re.sub(r"(?m)^\s{0,3}(?:#{1,6}\s+|>\s*|[-*+]\s+)", "", s)
    s = re.sub(r"[\x60*_~#|]", "", s)
    s = re.sub(r"[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F\u200D]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def detect_tts_lang(text):
    cyr = len(re.findall(r"[А-Яа-яЁё]", text))
    lat = len(re.findall(r"[A-Za-z]", text))
    if cyr and cyr >= lat * 0.5:
        return "ru"
    if lat:
        return "en"
    return "ru"


def synthesize_tts(text, lang="auto"):
    clean = clean_tts_text(text)
    if (not clean or not re.search(r"\w", clean)) and (chr(96) * 3 in str(text or "") or "~~~" in str(text or "")):
        clean = "The answer contains only code." if lang == "en" else "Ответ содержит только код."
    if not clean or not re.search(r"\w", clean):
        raise _ApiError(400, "Нет текста для озвучки")
    if lang in (None, "", "auto"):
        lang = detect_tts_lang(clean)
    elif lang in ("ru-RU", "ru_RU"):
        lang = "ru"
    elif lang in ("en-US", "en_US"):
        lang = "en"
    if lang not in _TTS_VOICES:
        raise _ApiError(400, "lang must be auto, ru or en")
    if len(clean) > 12000:
        cut = clean[:12000]
        end = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
        clean = cut[:end + 1] if end > 6000 else cut

    with _tts_lock:
        try:
            engine = _ensure_piper()
            model_path, cfg = _ensure_tts_voice(lang)
            _tts_state.update(state="synthesizing", message="Синтезирую речь...", lang=lang)
            with _tempfile.TemporaryDirectory(prefix="qwen-tts-") as td:
                out = os.path.join(td, "speech.wav")
                env = dict(os.environ)
                env["CUDA_VISIBLE_DEVICES"] = ""
                env["PYTHONIOENCODING"] = "utf-8"
                if engine.get("lib"):
                    env["PYTHONPATH"] = engine["lib"]
                script = (
                    "import sys,wave,warnings\n"
                    "warnings.filterwarnings('ignore')\n"
                    "try:\n"
                    " from piper_tts import PiperVoice\n"
                    "except ImportError:\n"
                    " from piper import PiperVoice\n"
                    "v=PiperVoice.load(sys.argv[1],config_path=sys.argv[2],use_cuda=False)\n"
                    "t=sys.stdin.buffer.read().decode('utf-8')\n"
                    "with wave.open(sys.argv[3],'wb') as w:\n"
                    "  v.synthesize_wav(t,w) if hasattr(v,'synthesize_wav') else v.synthesize(t,w)\n"
                )
                cmd = [engine["path"], "-c", script, model_path, cfg, out]
                cwd = td
                proc = subprocess.run(cmd, input=(clean + "\n").encode("utf-8"),
                                      stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                      cwd=cwd, env=env, timeout=180,
                                      creationflags=_no_window_flags())
                if proc.returncode != 0 or not os.path.isfile(out):
                    err = proc.stderr.decode("utf-8", errors="replace")[-500:]
                    raise RuntimeError(f"Piper завершился с ошибкой ({proc.returncode}): {err}")
                with open(out, "rb") as f:
                    wav = f.read()
                if len(wav) <= 44 or wav[:4] != b"RIFF" or wav[8:12] != b"WAVE":
                    raise RuntimeError("Piper не создал аудио")
            _tts_state.update(state="idle", message="", downloaded=0, total=0, lang=lang)
            return wav, lang
        except Exception as e:
            _tts_state.update(state="error", message=str(e)[:300], lang=lang)
            raise


# ---------------------------------------------------------------- faster-whisper offline STT
import io as _stt_io
import importlib as _stt_importlib

_STT_MODELS = {
    "base": {
        "config.json": (2309, None),
        "tokenizer.json": (2203239, None),
        "vocabulary.txt": (459861, None),
        "model.bin": (145217532, "d01c3014881c9c6f3133c182f3d2887eb6ca1c789a7538c5c007196857a0a6a9"),
    },
    "tiny": {
        "config.json": (2309, None),
        "tokenizer.json": (2203239, None),
        "vocabulary.txt": (459861, None),
        "model.bin": (75538270, "dcb76c6586fc06cbdac6dd21f14cfd129cc4cdd9dce19bf4ffa62e59cbe6e6d1"),
    },
}
_stt_lock = threading.Lock()
_stt_model = None
_stt_loaded_name = None
_stt_state = {"state": "idle", "message": "", "downloaded": 0, "total": 0}


def _stt_root():
    return os.path.join(_models_dir(), "stt")


def _stt_lib():
    return os.path.join(_stt_root(), "faster-whisper-python")


def _stt_installed():
    local = _stt_lib()
    try:
        if os.path.isfile(os.path.join(local, "faster_whisper", "__init__.py")) and local not in sys.path:
            sys.path.insert(0, local)
            _stt_importlib.invalidate_caches()
        return _importlib_util.find_spec("faster_whisper") is not None
    except Exception:
        return False


def _stt_ready(name):
    d = os.path.join(_stt_root(), name)
    try:
        return all(os.path.isfile(os.path.join(d, f)) and os.path.getsize(os.path.join(d, f)) == size
                   for f, (size, _) in _STT_MODELS[name].items())
    except OSError:
        return False


def _stt_selected():
    preferred = os.environ.get("QWEN_STT_MODEL", "base").strip().lower()
    if preferred not in _STT_MODELS:
        preferred = "base"
    if _stt_ready(preferred):
        return preferred
    for name in _STT_MODELS:
        if _stt_ready(name):
            return name
    return preferred


def stt_status():
    installed = _stt_installed()
    name = _stt_selected()
    downloaded = _stt_ready(name)
    return {
        "ok": True,
        "installed": installed,
        "available": installed,
        "downloaded": downloaded,
        "model_downloaded": downloaded,
        "loaded": _stt_model is not None,
        "engine": "faster-whisper",
        "model": name,
        "device": "cpu",
        "compute_type": "int8",
        "vram": 0,
        "vram_mb": 0,
        "languages": ["ru", "en"],
        "fallback": "browser",
        "progress": dict(_stt_state),
    }


def _ensure_stt_model():
    global _stt_model, _stt_loaded_name
    if not _stt_installed():
        raise RuntimeError("faster-whisper не установлен")
    name = _stt_selected()
    d = os.path.join(_stt_root(), name)
    os.makedirs(d, exist_ok=True)
    if _stt_model is not None and _stt_loaded_name == name:
        return _stt_model
    if not _stt_ready(name):
        files = _STT_MODELS[name]
        total = sum(size for size, _ in files.values())
        done = 0
        _stt_state.update(state="downloading", message="Скачиваю модель распознавания речи...", downloaded=0, total=total)
        for filename, (size, digest) in files.items():
            dest = os.path.join(d, filename)
            if os.path.isfile(dest) and os.path.getsize(dest) == size:
                done += size
                continue
            tmp = dest + ".part"
            h = _hashlib.sha256()
            count = 0
            try:
                url = f"https://huggingface.co/Systran/faster-whisper-{name}/resolve/main/{filename}"
                req = urllib.request.Request(url, headers={"User-Agent": f"qwen3-desktop-chat/{APP_VERSION}"})
                with urllib.request.urlopen(req, timeout=60) as r, open(tmp, "wb") as f:
                    while True:
                        chunk = r.read(256 * 1024)
                        if not chunk:
                            break
                        f.write(chunk)
                        h.update(chunk)
                        count += len(chunk)
                        _stt_state["downloaded"] = done + count
                if count != size or (digest and h.hexdigest() != digest):
                    raise RuntimeError("Не удалось проверить скачанный файл: " + filename)
                os.replace(tmp, dest)
                done += size
            finally:
                if os.path.exists(tmp):
                    os.remove(tmp)
    _stt_state.update(state="loading", message="Загружаю модель распознавания речи...")
    from faster_whisper import WhisperModel
    _stt_model = WhisperModel(d, device="cpu", compute_type="int8", local_files_only=True,
                              cpu_threads=max(1, min(8, (os.cpu_count() or 4) - 1)))
    _stt_loaded_name = name
    _stt_state.update(state="ready", message="")
    return _stt_model


def _decode_stt_audio(data):
    # PyAV bundles its own decoders; no system ffmpeg is required.
    import av
    import numpy as np
    chunks = []
    samples = 0
    try:
        with av.open(_stt_io.BytesIO(data), mode="r") as container:
            resampler = av.AudioResampler(format="s16", layout="mono", rate=16000)

            def collect(frames):
                nonlocal samples
                for frame in frames:
                    arr = frame.to_ndarray().reshape(-1)
                    chunks.append(arr)
                    samples += len(arr)
                    if samples > 16000 * 60 * 10:
                        raise _ApiError(413, "Запись слишком длинная (максимум 10 минут)")

            for frame in container.decode(audio=0):
                frame.pts = None
                collect(resampler.resample(frame))
            collect(resampler.resample(None))
    except _ApiError:
        raise
    except Exception:
        raise _ApiError(400, "Не удалось прочитать аудио. Используйте WAV, WebM или OGG.")
    if not chunks or not samples:
        raise _ApiError(400, "Аудиозапись пуста")
    return np.concatenate(chunks).astype(np.float32) / 32768.0


def _parse_stt_body(data, content_type):
    if not content_type.lower().startswith("multipart/form-data"):
        return data
    from email.parser import BytesParser
    from email import policy
    msg = BytesParser(policy=policy.default).parsebytes(
        b"Content-Type: " + content_type.encode("latin-1", errors="replace") + b"\r\nMIME-Version: 1.0\r\n\r\n" + data)
    if msg.is_multipart():
        for part in msg.iter_parts():
            if part.get_param("name", header="content-disposition") == "audio":
                payload = part.get_payload(decode=True)
                if payload:
                    return payload
    raise _ApiError(400, "Не найден аудиофайл в поле audio")


def transcribe_stt(data, requested_language=None):
    started = time.perf_counter()
    with _stt_lock:
        try:
            model = _ensure_stt_model()
            audio = _decode_stt_audio(data)
            _stt_state.update(state="transcribing", message="Распознаю речь...")
            import numpy as np
            if float(np.max(np.abs(audio))) < 0.0005:
                return {"ok": True, "text": "", "language": requested_language if requested_language in ("ru", "en") else "",
                        "elapsed_s": round(time.perf_counter() - started, 3), "device": "cpu", "vram_mb": 0}
            language = requested_language if requested_language in ("ru", "en") else None
            kwargs = dict(task="transcribe", beam_size=3, condition_on_previous_text=False, vad_filter=False)
            segments, info = model.transcribe(audio, language=language, **kwargs)
            detected = info.language
            if detected not in ("ru", "en"):
                probs = dict(info.all_language_probs or [])
                detected = "ru" if probs.get("ru", 0) >= probs.get("en", 0) else "en"
                segments, info = model.transcribe(audio, language=detected, **kwargs)
            text = " ".join(s.text.strip() for s in segments if s.text and s.text.strip()).strip()
            return {"ok": True, "text": text, "language": detected,
                    "elapsed_s": round(time.perf_counter() - started, 3), "device": "cpu", "vram_mb": 0}
        except _ApiError:
            raise
        except Exception as e:
            _stt_state.update(state="error", message=str(e))
            raise
        finally:
            if _stt_state["state"] != "error":
                _stt_state.update(state="ready" if _stt_model is not None else "idle", message="")


def _handle_stt(self):
    try:
        limit = 40 * 1024 * 1024
        if (self.headers.get("Transfer-Encoding") or "").lower() == "chunked":
            chunks = []
            total = 0
            while True:
                line = self.rfile.readline(1024)
                try:
                    size = int(line.split(b";", 1)[0].strip(), 16)
                except ValueError:
                    self.close_connection = True
                    raise _ApiError(400, "Invalid chunked body.")
                if size < 0:
                    self.close_connection = True
                    raise _ApiError(400, "Invalid chunked body.")
                if size == 0:
                    while True:
                        trailer = self.rfile.readline(8192)
                        if trailer in (b"\r\n", b"\n", b""):
                            break
                    break
                total += size
                if total > limit:
                    self.close_connection = True
                    raise _ApiError(413, "Audio file is too large.")
                chunk = self.rfile.read(size)
                chunks.append(chunk)
                self.rfile.read(2)
            data = b"".join(chunks)
        else:
            try:
                n = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                self.close_connection = True
                raise _ApiError(400, "Invalid Content-Length.")
            if n < 0 or n > limit:
                self.close_connection = True
                raise _ApiError(413 if n > limit else 400, "Invalid audio size.")
            data = self.rfile.read(n)
        if not data:
            raise _ApiError(400, "Аудиозапись пуста")
        audio = _parse_stt_body(data, self.headers.get("Content-Type") or "")
        query = parse_qs(urlparse(self.path).query)
        lang = (query.get("language") or [None])[0]
        result = transcribe_stt(audio, lang)
        self._send(200, result)
    except _ApiError as e:
        self._send(e.status, {"ok": False, "error": e.message})
    except Exception as e:
        log(f"STT error: {e}")
        self._send(503, {"ok": False, "error": str(e), "fallback": "browser"})


class OpenAIAndTtsMixin:
    def _api_error(self, status, message, code="invalid_request_error", param=None):
        typ = "invalid_request_error" if status < 500 else "server_error"
        self._send(status, {"error": {"message": message, "type": typ, "param": param, "code": code}})

    def _read_api_json(self, limit=40 * 1024 * 1024):
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            self.close_connection = True
            raise _ApiError(400, "Invalid Content-Length.")
        if n <= 0:
            raise _ApiError(400, "Request body must be a JSON object.")
        if n > limit:
            self.close_connection = True
            raise _ApiError(413, "Request body is too large.")
        raw = self.rfile.read(n)
        try:
            body = json.loads(raw.decode("utf-8"))
        except Exception:
            raise _ApiError(400, "Invalid JSON body.")
        if not isinstance(body, dict):
            raise _ApiError(400, "Request body must be a JSON object.")
        return body

    def do_OPTIONS(self):
        path = urlparse(self.path).path
        if path == "/v1" or path.startswith("/v1/"):
            self.send_response(204)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        self._send(404, {"error": "not found"})

    def handle_tts(self):
        try:
            body = self._read_api_json(limit=1024 * 1024)
            text = body.get("text")
            if not isinstance(text, str):
                raise _ApiError(400, "'text' must be a string.")
            lang = body.get("lang", "auto")
            if lang is not None and not isinstance(lang, str):
                raise _ApiError(400, "lang must be auto, ru or en")
            wav, used = synthesize_tts(text, lang or "auto")
        except _ApiError as e:
            self._send(e.status, {"ok": False, "error": e.message})
            return
        except Exception as e:
            log(f"TTS error: {e}")
            self._send(503, {"ok": False, "error": str(e), "fallback": "browser"})
            return
        try:
            self.send_response(200)
            self.send_header("Content-Type", "audio/wav")
            self.send_header("Content-Length", str(len(wav)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-TTS-Language", used)
            self.send_header("X-TTS-Engine", "piper")
            self.end_headers()
            self.wfile.write(wav)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass

    def handle_openai_chat(self):
        try:
            body = self._read_api_json()
            payload, has_images = _openai_parse(body)
            target = _openai_resolve_model(body.get("model"))
        except _ApiError as e:
            self._api_error(e.status, e.message, e.code, e.param)
            return

        touch()
        deadline = time.time() + 120
        if not _openai_serial.acquire(timeout=120):
            self._api_error(429, "The model is busy. Try again later.", "model_busy")
            return
        acquired = False
        reserved = False
        started = False
        cancel = threading.Event()
        try:
            while True:
                with model_lock:
                    with state_lock:
                        st = state["status"]
                    busy = gen_lock.locked() or _pending_gen["n"] > 0 or st == "loading"
                    if not busy:
                        if target is None and has_images and not active_model_info().get("vision"):
                            vision = next((m for m in discover_models() if m["available"] and m.get("vision")), None)
                            if vision:
                                target = vision["id"]
                        if target and target != selected_model_id():
                            ok, msg, code = switch_model(target)
                            if not ok:
                                raise _ApiError(code if code in (404, 409) else 503, msg)
                        _pending_gen["n"] += 1
                        reserved = True
                        break
                if time.time() > deadline:
                    raise _ApiError(429, "The model is busy. Try again later.", "model_busy")
                time.sleep(0.1)

            if not ensure_loaded():
                raise _ApiError(503, state.get("message") or "Model failed to load.", "model_unavailable")
            with model_lock:
                acquired = gen_lock.acquire(blocking=False)
                _pending_gen["n"] -= 1
                reserved = False
            if not acquired:
                raise _ApiError(429, "The model is busy. Try again later.", "model_busy")

            stop_event.clear()
            info = active_model_info()
            mid = info["id"]
            if has_images and not (active_backend == "llamacpp" and info.get("vision")):
                raise _ApiError(400, f"Model '{mid}' does not support images. Select a Vision model.", param="messages")
            payload["model"] = mid
            cid = "chatcmpl-" + uuid.uuid4().hex
            created = int(time.time())
            stream = bool(payload["stream"])

            def release():
                nonlocal acquired
                if acquired:
                    acquired = False
                    touch()
                    gen_lock.release()

            def chunk(delta, finish=None):
                return {"id": cid, "object": "chat.completion.chunk", "created": created, "model": mid,
                        "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}

            def start_stream():
                nonlocal started
                self._sse_start()
                started = True

            def done_stream():
                release()
                self.wfile.write(b"data: [DONE]\n\n")
                self.wfile.flush()

            if active_backend == "llamacpp":
                req = urllib.request.Request(
                    f"http://{HOST}:{PORT + 1}/v1/chat/completions",
                    data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                    headers={"Content-Type": "application/json"}, method="POST")
                try:
                    resp = urllib.request.urlopen(req, timeout=600)
                except urllib.error.HTTPError as e:
                    raw = e.read().decode("utf-8", errors="replace")
                    message = raw
                    try:
                        err = json.loads(raw).get("error")
                        message = err.get("message", str(err)) if isinstance(err, dict) else str(err or raw)
                    except Exception:
                        pass
                    raise _ApiError(e.code if 400 <= e.code < 500 else 502, message or "llama-server error")
                with resp:
                    if not stream:
                        result = json.loads(resp.read().decode("utf-8"))
                        result["object"] = "chat.completion"
                        result["model"] = mid
                        result.setdefault("id", cid)
                        result.setdefault("created", created)
                        release()
                        self._send(200, result)
                    else:
                        start_stream()
                        finished = False
                        for raw in resp:
                            if stop_event.is_set():
                                break
                            line = raw.decode("utf-8", errors="replace").strip()
                            if not line.startswith("data:"):
                                continue
                            data = line[5:].strip()
                            if data == "[DONE]":
                                finished = True
                                break
                            try:
                                ev = json.loads(data)
                            except Exception:
                                continue
                            if isinstance(ev, dict):
                                ev["model"] = mid
                            self._sse(ev)
                            touch()
                        if not finished and stop_event.is_set():
                            self._sse(chunk({}, "stop"))
                        done_stream()
            else:
                gen = _openai_transformers(payload, cancel)
                try:
                    if stream:
                        # Pull the first event before sending headers so setup errors remain JSON errors.
                        first = next(gen, None)
                        start_stream()
                        self._sse(chunk({"role": "assistant", "content": ""}))
                        ev = first
                        final = {"finish_reason": "stop", "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}}
                        while ev is not None:
                            if ev.get("final"):
                                final = ev
                                break
                            self._sse(chunk({"content": ev["text"]}))
                            touch()
                            ev = next(gen, None)
                        self._sse(chunk({}, final["finish_reason"]))
                        opts = payload.get("stream_options") or {}
                        if isinstance(opts, dict) and opts.get("include_usage"):
                            self._sse({"id": cid, "object": "chat.completion.chunk", "created": created,
                                       "model": mid, "choices": [], "usage": final["usage"]})
                        gen.close()
                        done_stream()
                    else:
                        parts = []
                        final = {"finish_reason": "stop", "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}}
                        for ev in gen:
                            if ev.get("final"):
                                final = ev
                            else:
                                parts.append(ev["text"])
                        result = {"id": cid, "object": "chat.completion", "created": created, "model": mid,
                                  "choices": [{"index": 0, "message": {"role": "assistant", "content": "".join(parts)},
                                               "finish_reason": final["finish_reason"]}],
                                  "usage": final["usage"]}
                        release()
                        self._send(200, result)
                finally:
                    gen.close()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            cancel.set()
            self.close_connection = True
        except Exception as e:
            cancel.set()
            if isinstance(e, _ApiError):
                status, message, code, param = e.status, e.message, e.code, e.param
            else:
                log("OpenAI API error:\n" + traceback.format_exc())
                status, message, code, param = 500, str(e), "internal_error", None
            if acquired:
                acquired = False
                gen_lock.release()
            try:
                if started:
                    self._sse({"error": {"message": message, "type": "server_error", "param": param, "code": code}})
                    self.wfile.write(b"data: [DONE]\n\n")
                    self.wfile.flush()
                else:
                    self._api_error(status, message, code, param)
            except OSError:
                self.close_connection = True
        finally:
            if reserved:
                with model_lock:
                    _pending_gen["n"] -= 1
            if acquired:
                gen_lock.release()
            touch()
            _openai_serial.release()


class Handler(OpenAIAndTtsMixin, BaseHTTPRequestHandler):
    server_version = "QwenChat/1.1"

    def end_headers(self):
        path = urlparse(getattr(self, "path", "") or "").path
        if path == "/v1" or path.startswith("/v1/"):
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            requested = self.headers.get("Access-Control-Request-Headers") if getattr(self, "headers", None) else None
            self.send_header("Access-Control-Allow-Headers", requested or "Content-Type, Authorization, X-Requested-With")
            self.send_header("Access-Control-Max-Age", "86400")
            if getattr(self, "headers", None) and self.headers.get("Access-Control-Request-Private-Network"):
                self.send_header("Access-Control-Allow-Private-Network", "true")
        super().end_headers()
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        pass

    # helpers
    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False)
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json_body(self):
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = 0
        if n <= 0:
            return {}
        raw = self.rfile.read(n)
        try:
            data = json.loads(raw.decode("utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def _sse_start(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Accel-Buffering", "no")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True

    def _sse(self, obj):
        self.wfile.write(b"data: " + json.dumps(obj, ensure_ascii=False).encode("utf-8") + b"\n\n")
        self.wfile.flush()

    # routes
    def do_GET(self):
        path = urlparse(self.path).path
        if path in ("/v1/models", "/v1/models/"):
            self._send(200, _openai_models())
            return
        if path.startswith("/v1/models/"):
            mid = unquote(path[len("/v1/models/"):])
            found = next((m for m in _openai_models()["data"] if m["id"] == mid), None)
            if found:
                self._send(200, found)
            else:
                self._api_error(404, f"The model '{mid}' does not exist locally.", "model_not_found")
            return
        if path == "/api/stt/status":
            self._send(200, stt_status())
            return
        if path == "/api/tts/status":
            self._send(200, tts_status())
            return
        if path in ("/", "/index.html"):
            try:
                with open(UI_FILE, "rb") as f:
                    html = f.read()
                self._send(200, html, "text/html; charset=utf-8")
            except Exception as e:
                self._send(500, f"Не найден qwen_ui.html: {e}", "text/plain; charset=utf-8")
            return
        if path == "/favicon.ico":
            ico = os.path.join(BASE_DIR, "qwen_app.ico")
            if os.path.exists(ico):
                with open(ico, "rb") as f:
                    self._send(200, f.read(), "image/x-icon")
            else:
                self._send(200, FAVICON_SVG, "image/svg+xml")
            return
        if path == "/api/status":
            with state_lock:
                s = dict(state)
            s["app"] = APP_ID
            s["version"] = APP_VERSION
            s["idle_unload_min"] = store["settings"].get("idle_unload_min", 0)
            s["idle_seconds"] = int(time.time() - last_activity["t"])
            s["busy"] = gen_lock.locked()
            info = active_model_info()
            s["active_model"] = info
            s["models"] = discover_models()
            s["generating_chat"] = generating["chat_id"]
            hw = detect_hardware()
            ov = store["settings"].get("hw_profile", "auto")
            s["hw_profile"] = ov
            s["hardware"] = {
                "vendor": hw.get("vendor"),
                "gpu_name": hw.get("gpu_name"),
                "gpu_short": hw.get("gpu_short"),
                "vram_total_mb": hw.get("vram_total_mb"),
                "ram_total_gb": hw.get("ram_total_gb"),
                "cpu_threads": hw.get("cpu_threads"),
                "profile": active_profile or compute_auto_profile(hw, backend=info.get("backend", "llamacpp"), override=ov),
            }
            vs = get_vram_stats()
            s["vram_used_mb"] = vs.get("vram_used_mb")
            s["vram_total_mb"] = vs.get("vram_total_mb")
            s["vram_free_mb"] = vs.get("vram_free_mb")
            s["vram_pct"] = vs.get("vram_pct")
            if vs.get("vram_used_gb") is not None:
                s["vram_used_gb"] = vs["vram_used_gb"]
            if vs.get("vram_total_gb") is not None:
                s["vram_total_gb"] = vs["vram_total_gb"]
            self._send(200, s)
            return
        if path == "/api/projects":
            with projects_lock:
                self._send(200, {"projects": list(projects_store["projects"])})
            return
        if path == "/api/chats":
            with store_lock:
                chats = sorted(store["chats"], key=lambda c: c.get("updated", ""), reverse=True)
                self._send(200, {"chats": [chat_summary(c) for c in chats]})
            return
        if path == "/api/chats/search":
            params = parse_qs(urlparse(self.path).query, keep_blank_values=True)
            query = (params.get("q") or [""])[0]
            self._send(200, search_chats(query))
            return
        if path.startswith("/api/chats/"):
            cid = path[len("/api/chats/"):]
            with store_lock:
                c = find_chat(cid)
                if not c:
                    self._send(404, {"error": "Чат не найден"})
                    return
                self._send(200, c)
            return
        if path == "/api/settings":
            with store_lock:
                st = dict(store["settings"])
                st["auto_skills"] = skills_auto_enabled()
                self._send(200, {"settings": st, "defaults": DEFAULT_SETTINGS, "presets": PRESETS})
            return
        if path == "/api/models/catalog":
            self._send(200, get_models_catalog_payload())
            return
        if path == "/api/models/download/status":
            with _dl_lock:
                self._send(200, dict(_dl_state))
            return
        if path == "/api/update/check":
            self._send(200, check_github_update())
            return
        if path.startswith("/api/files/") and path.endswith("/raw"):
            fid = path[len("/api/files/"):-len("/raw")]
            rec = load_upload(fid)
            if not rec or not rec.get("image_file"):
                self._send(404, {"ok": False, "message": "Изображение не найдено"})
                return
            img_path = os.path.join(UPLOADS_DIR, rec["image_file"])
            if not os.path.isfile(img_path):
                self._send(404, {"ok": False, "message": "Файл изображения не найден"})
                return
            with open(img_path, "rb") as f:
                data = f.read()
            self.send_response(200)
            self.send_header("Content-Type", rec.get("image_mime") or "image/jpeg")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "private, max-age=3600")
            self.end_headers()
            try:
                self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                pass
            return
        if path.startswith("/api/files/"):
            fid = path[len("/api/files/"):]
            rec = load_upload(fid)
            if not rec:
                self._send(404, {"ok": False, "message": "Файл не найден (возможно, чат был очищен)"})
                return
            text = rec.get("text") or ""
            self._send(200, {"ok": True, "id": fid, "name": rec.get("name"), "kind": rec.get("kind"),
                             "chars": len(text), "chunks": len(rec.get("chunks") or []),
                             "outline": rec.get("outline") or [], "text": text[:60000],
                             "preview_truncated": len(text) > 60000})
            return
        if path == "/api/skills":
            self._send(200, {"ok": True, "auto_skills": skills_auto_enabled(),
                             "skills": [skill_public(x) for x in load_skills()]})
            return
        self._send(404, {"error": "not found"})

    def do_POST(self):
        path = urlparse(self.path).path
        if path in ("/v1/chat/completions", "/v1/chat/completions/"):
            self.handle_openai_chat()
            return
        if path.startswith("/v1/"):
            self.close_connection = True
            self._api_error(404, "Unknown API endpoint.", "not_found")
            return
        if path == "/api/stt":
            _handle_stt(self)
            return
        if path == "/api/tts":
            self.handle_tts()
            return
        if path == "/api/chats":
            body = self._json_body()
            pid = (body.get("project_id") or "").strip() or None
            if pid and not find_project(pid):
                pid = None
            with store_lock:
                c = {"id": uuid.uuid4().hex[:12], "title": "Новый чат",
                     "created": now_iso(), "updated": now_iso(), "messages": []}
                if pid:
                    c["project_id"] = pid
                store["chats"].append(c)
                save_store()
                self._send(200, c)
            return
        if path == "/api/projects":
            body = self._json_body()
            name = str(body.get("name") or "").strip()[:80]
            if not name:
                self._send(400, {"ok": False, "error": "Укажите название проекта"})
                return
            instr = str(body.get("instructions") or "").strip()[:8000]
            files = resolve_attachments(body.get("files"))
            p = {"id": uuid.uuid4().hex[:10], "name": name, "instructions": instr,
                 "files": files, "created": now_iso(), "updated": now_iso()}
            with projects_lock:
                projects_store["projects"].append(p)
                save_projects()
            self._send(200, {"ok": True, "project": p})
            return
        if path.startswith("/api/projects/"):
            pid = path[len("/api/projects/"):]
            body = self._json_body()
            with projects_lock:
                p = find_project(pid)
                if not p:
                    self._send(404, {"ok": False, "error": "Проект не найден"})
                    return
                old_ids = {a["id"] for a in (p.get("files") or []) if isinstance(a, dict) and a.get("id")}
                if "name" in body:
                    nm = str(body.get("name") or "").strip()[:80]
                    if nm:
                        p["name"] = nm
                if "instructions" in body:
                    p["instructions"] = str(body.get("instructions") or "").strip()[:8000]
                if "files" in body:
                    p["files"] = resolve_attachments(body.get("files"))
                p["updated"] = now_iso()
                save_projects()
                new_ids = {a["id"] for a in (p.get("files") or []) if isinstance(a, dict) and a.get("id")}
            removed = old_ids - new_ids
            if removed:
                delete_uploads(removed, keep=referenced_upload_ids())
            self._send(200, {"ok": True, "project": p})
            return
        if path == "/api/model/eco":
            touch()
            ok, msg, code_http = reload_with_profile("eco")
            self._send(code_http, {"ok": ok, "message": msg, "status": state["status"], "profile": active_profile})
            return
        if path == "/api/model/profile":
            touch()
            body = self._json_body()
            hp = str(body.get("profile") or "auto").strip().lower()
            if hp not in ("auto", "max", "balanced", "eco", "cpu"):
                self._send(400, {"ok": False, "message": "Неизвестный профиль"})
                return
            ok, msg, code_http = reload_with_profile(hp)
            self._send(code_http, {"ok": ok, "message": msg, "status": state["status"], "profile": active_profile})
            return
        if path == "/api/skills":
            self.handle_skills()
            return
        if path == "/api/settings":
            body = self._json_body()
            with store_lock:
                old_hp = store["settings"].get("hw_profile", "auto")
                merged = dict(store["settings"])
                changes = body.get("settings", body)
                if isinstance(changes, dict) and "temperature" in changes and "temperature_auto" not in changes:
                    merged["temperature_auto"] = False
                merged.update(changes)
                store["settings"] = sanitize_settings(merged)
                new_hp = store["settings"].get("hw_profile", "auto")
                save_store()
                st_out = dict(store["settings"])
            if new_hp != old_hp and is_model_loaded() and not gen_lock.locked():
                threading.Thread(target=reload_with_profile, args=(new_hp,), daemon=True).start()
            self._send(200, {"settings": st_out, "profile_reloading": new_hp != old_hp})
            return
        if path in ("/api/vram/clear", "/api/model/sleep"):
            touch()
            ok, msg = unload_model()
            alloc = None
            if torch is not None and torch.cuda.is_available():
                alloc = round(torch.cuda.memory_allocated(0) / (1024 ** 3), 2)
            self._send(200 if ok else 409, {"ok": ok, "message": msg, "status": state["status"], "allocated_gb": alloc})
            return
        if path == "/api/models/download":
            body = self._json_body()
            ok, msg, st_code = start_model_download(
                catalog_id=str(body.get("catalog_id") or "").strip(),
                raw_url=str(body.get("url") or "").strip(),
                mmproj_url=str(body.get("mmproj_url") or "").strip(),
            )
            with _dl_lock:
                dl = dict(_dl_state)
            self._send(st_code, {"ok": ok, "message": msg, "download": dl})
            return
        if path == "/api/models/download/cancel":
            _dl_cancel_event.set()
            self._send(200, {"ok": True})
            return
        if path == "/api/update/apply":
            body = self._json_body()
            ok, msg, files = apply_github_update(str(body.get("zip_url") or "").strip())
            self._send(200 if ok else 400, {"ok": ok, "message": msg, "updated_files": files})
            return
        if path == "/api/restart":
            self._send(200, {"ok": True, "message": "Перезапускаю приложение..."})
            _restart_app_async()
            return
        if path == "/api/model/select":
            touch()
            body = self._json_body()
            mid = str(body.get("id") or body.get("model") or "").strip()
            if not mid:
                self._send(400, {"ok": False, "message": "Не указана модель"})
                return
            ok, msg, code = switch_model(mid)
            alloc = None
            if torch is not None and torch.cuda.is_available():
                try:
                    alloc = round(torch.cuda.memory_allocated(0) / (1024 ** 3), 2)
                except Exception:
                    pass
            self._send(code, {"ok": ok, "message": msg, "status": state["status"],
                              "active_model": active_model_info(), "models": discover_models(),
                              "allocated_gb": alloc})
            return
        if path == "/api/model/wake":
            touch()
            with state_lock:
                st = state["status"]
            if st in ("sleeping", "error"):
                threading.Thread(target=ensure_loaded, daemon=True).start()
            self._send(200, {"ok": True, "status": state["status"]})
            return
        if path == "/api/parse-file":
            try:
                n = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                n = 0
            if n <= 0 or n > MAX_UPLOAD_BYTES * 2:
                self._send(400, {"ok": False, "message": "Пустой файл или файл больше 60 МБ"})
                return
            body = self.rfile.read(n)
            ctype = (self.headers.get("Content-Type") or "").lower()
            name = ""
            data = b""
            try:
                if "application/json" in ctype:
                    import base64
                    obj = json.loads(body.decode("utf-8"))
                    name = str(obj.get("name") or "file")
                    data = base64.b64decode(obj.get("data") or obj.get("data_b64") or "")
                elif "multipart/form-data" in ctype:
                    from email.parser import BytesParser
                    from email.policy import HTTP
                    msg = BytesParser(policy=HTTP).parsebytes(
                        b"Content-Type: " + ctype.encode("latin-1") + b"\r\n\r\n" + body)
                    for part in msg.iter_parts():
                        fn = part.get_filename()
                        if fn:
                            name = fn
                            data = part.get_payload(decode=True) or b""
                            break
                else:
                    from urllib.parse import unquote
                    name = unquote(self.headers.get("X-Filename") or "file")
                    data = body
            except Exception as e:
                self._send(400, {"ok": False, "message": "Не удалось прочитать запрос: " + str(e)[:200]})
                return
            if len(data) > MAX_UPLOAD_BYTES:
                self._send(400, {"ok": False, "message": "Файл больше 60 МБ: " + name})
                return
            name = os.path.basename(name.replace("\\", "/")) or "file"
            res = parse_file_bytes(name, data)
            try:
                rec = save_upload(res, raw_bytes=data)
                cleanup_orphan_uploads()
            except Exception as e:
                log("Не удалось сохранить файл в uploads: " + str(e))
                self._send(500, {"ok": False, "message": "Не удалось сохранить файл: " + str(e)[:200]})
                return
            self._send(200, upload_meta(rec))
            return
        if path == "/api/pdf":
            try:
                n = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                n = 0
            if n <= 0 or n > 40 * 1024 * 1024:
                self._send(400, {"ok": False, "message": "Пустой или слишком большой PDF"})
                return
            data = self.rfile.read(n)
            try:
                text, how = extract_pdf_text(data)
            except Exception as e:
                log("Ошибка PDF:\n" + traceback.format_exc())
                text, how = "", "error"
            if text:
                self._send(200, {"ok": True, "text": text[:200000], "method": how})
            else:
                self._send(200, {"ok": False, "method": how,
                                 "message": "Не удалось извлечь текст из этого PDF (возможно, это скан или особые шрифты). Скопируйте текст вручную."})
            return
        if path.startswith("/api/chats/") and path.endswith("/clear"):
            cid = path[len("/api/chats/"):-len("/clear")]
            if generating["chat_id"] == cid:
                stop_event.set()
                gen_lock.acquire(timeout=20) and gen_lock.release()
            with store_lock:
                c = find_chat(cid)
                if not c:
                    self._send(404, {"error": "Чат не найден"})
                    return
                old_ids = chat_upload_ids(c)
                c["messages"] = []
                c["title"] = "Новый чат"
                c["updated"] = now_iso()
                save_store()
                delete_uploads(old_ids, keep=referenced_upload_ids())
                self._send(200, c)
            return
        if path == "/api/stop":
            stop_event.set()
            self._send(200, {"ok": True})
            return
        if path == "/api/shutdown":
            self._send(200, {"ok": True, "message": "Сервер выключается"})
            log("Получена команда выключения")
            stop_event.set()
            threading.Thread(target=shutdown_later, daemon=True).start()
            return
        if path == "/api/chat":
            self.handle_chat()
            return
        if path.startswith("/api/chats/") and path.endswith("/project"):
            cid = path[len("/api/chats/"):-len("/project")]
            body = self._json_body()
            pid = (body.get("project_id") or "").strip() or None
            if pid and not find_project(pid):
                self._send(404, {"error": "Проект не найден"})
                return
            with store_lock:
                c = find_chat(cid)
                if not c:
                    self._send(404, {"error": "Чат не найден"})
                    return
                if pid:
                    c["project_id"] = pid
                else:
                    c.pop("project_id", None)
                c["updated"] = now_iso()
                save_store()
                self._send(200, chat_summary(c))
            return
        if path.startswith("/api/chats/") and path.endswith("/rename"):
            cid = path[len("/api/chats/"):-len("/rename")]
            body = self._json_body()
            with store_lock:
                c = find_chat(cid)
                if not c:
                    self._send(404, {"error": "Чат не найден"})
                    return
                title = str(body.get("title", "")).strip()
                if title:
                    c["title"] = title[:80]
                    save_store()
                self._send(200, chat_summary(c))
            return
        self._send(404, {"error": "not found"})

    def handle_skills(self):
        body = self._json_body()
        action = str(body.get("action") or "update")
        with skills_lock:
            skills = load_skills()
            by = {x["name"]: x for x in skills}
            if action == "auto":
                with store_lock:
                    store["settings"]["auto_skills"] = bool(body.get("auto_skills", body.get("value", True)))
                    save_store()
            elif action in ("enable", "disable", "pin", "unpin", "update"):
                name = str(body.get("name") or "").lower()
                sk = by.get(name)
                if not sk:
                    self._send(404, {"ok": False, "message": "Навык не найден"})
                    return
                if action == "enable":
                    sk["enabled"] = True
                elif action == "disable":
                    sk["enabled"] = False
                elif action == "pin":
                    sk["pinned"] = True
                elif action == "unpin":
                    sk["pinned"] = False
                else:
                    for k in ("enabled", "pinned"):
                        if k in body:
                            sk[k] = bool(body[k])
                    for k in ("title", "description", "category", "content"):
                        if isinstance(body.get(k), str):
                            sk[k] = body[k][:8000]
                    if "triggers" in body:
                        sk["triggers"] = _split_triggers(body["triggers"])
                save_skill(sk)
            elif action == "create":
                name = str(body.get("name") or "").strip().lower()
                if not name:
                    base = re.sub(r"[^a-z0-9]+", "-", str(body.get("title") or "skill").lower()).strip("-")
                    name = base or ("skill-" + uuid.uuid4().hex[:6])
                if not _SKILL_NAME_RE.match(name):
                    self._send(400, {"ok": False, "message": "Имя навыка: латиница, цифры, дефис"})
                    return
                if name in by or os.path.exists(os.path.join(SKILLS_DIR, name + ".md")):
                    self._send(400, {"ok": False, "message": "Навык с таким именем уже есть"})
                    return
                content = str(body.get("content") or "").strip()
                if not content:
                    self._send(400, {"ok": False, "message": "Пустая инструкция навыка"})
                    return
                save_skill({"name": name, "file": name + ".md", "title": str(body.get("title") or name),
                            "description": str(body.get("description") or ""),
                            "category": str(body.get("category") or "Свои навыки"),
                            "triggers": _split_triggers(body.get("triggers")),
                            "enabled": bool(body.get("enabled", True)), "pinned": bool(body.get("pinned", False)),
                            "builtin": False, "content": content})
            elif action == "delete":
                name = str(body.get("name") or "").lower()
                sk = by.get(name)
                if not sk:
                    self._send(404, {"ok": False, "message": "Навык не найден"})
                    return
                try:
                    os.remove(os.path.join(SKILLS_DIR, sk["file"]))
                except Exception as e:
                    self._send(500, {"ok": False, "message": str(e)})
                    return
            else:
                self._send(400, {"ok": False, "message": "Неизвестное действие"})
                return
        self._send(200, {"ok": True, "auto_skills": skills_auto_enabled(),
                         "skills": [skill_public(x) for x in load_skills()]})


    def do_DELETE(self):
        path = urlparse(self.path).path
        if path.startswith("/api/models/"):
            fn = unquote(path[len("/api/models/"):])
            ok, msg, st_code = delete_local_model_file(fn)
            self._send(st_code, {"ok": ok, "message": msg})
            return
        if path.startswith("/api/projects/"):
            pid = path[len("/api/projects/"):]
            with projects_lock:
                p = find_project(pid)
                if not p:
                    self._send(404, {"ok": False, "error": "Проект не найден"})
                    return
                old_ids = {a["id"] for a in (p.get("files") or []) if isinstance(a, dict) and a.get("id")}
                projects_store["projects"] = [x for x in projects_store["projects"] if x.get("id") != pid]
                save_projects()
            with store_lock:
                changed = False
                for c in store["chats"]:
                    if c.get("project_id") == pid:
                        c.pop("project_id", None)
                        changed = True
                if changed:
                    save_store()
            if old_ids:
                delete_uploads(old_ids, keep=referenced_upload_ids())
            self._send(200, {"ok": True})
            return
        if path.startswith("/api/chats/"):
            cid = path[len("/api/chats/"):]
            if generating["chat_id"] == cid:
                stop_event.set()
            with store_lock:
                before = len(store["chats"])
                old_ids = set()
                for c in store["chats"]:
                    if c.get("id") == cid:
                        old_ids |= chat_upload_ids(c)
                store["chats"] = [c for c in store["chats"] if c.get("id") != cid]
                save_store()
                delete_uploads(old_ids, keep=referenced_upload_ids())
                self._send(200 if len(store["chats"]) < before else 404, {"ok": len(store["chats"]) < before})
            return
        self._send(404, {"error": "not found"})

    def handle_chat(self):
        body = self._json_body()
        text = str(body.get("message", "")).strip()
        cid = body.get("chat_id")
        request_temperature = None
        if body.get("temperature") is not None:
            try:
                import math
                value = body["temperature"]
                if isinstance(value, bool):
                    raise ValueError()
                request_temperature = float(value)
                if not math.isfinite(request_temperature) or not 0.0 <= request_temperature <= 1.5:
                    raise ValueError()
            except (TypeError, ValueError):
                self._send(400, {"error": "temperature must be a number between 0.0 and 1.5"})
                return
        request_system = body.get("system_prompt")
        if request_system is not None and not isinstance(request_system, str):
            self._send(400, {"error": "system_prompt must be a string"})
            return
        req_pid = (body.get("project_id") or "").strip() or None
        use_web = bool(body.get("web_search"))
        regenerate = bool(body.get("regenerate"))
        edit_index = body.get("edit_index")
        new_atts = resolve_attachments(body.get("attachments"))
        if not text and not regenerate and not new_atts and edit_index is None:
            self._send(400, {"error": "Пустое сообщение"})
            return
        touch()
        # Резервируем генерацию до пробуждения модели, чтобы переключение/выгрузка не выгрузили её на полпути
        with model_lock:
            if gen_lock.locked() or _pending_gen["n"] > 0:
                self._send(409, {"error": "Модель уже отвечает"})
                return
            _pending_gen["n"] += 1
        acquired = False
        reserved = True
        try:
            with state_lock:
                st = state["status"]
            if st != "ready" or not is_model_loaded():
                if not ensure_loaded():
                    self._send(503, {"error": state["message"] if state["status"] == "error" else "Модель не успела загрузиться"})
                    return
            acquired = gen_lock.acquire(blocking=False)
            with model_lock:
                _pending_gen["n"] -= 1
                reserved = False
        finally:
            if reserved:
                with model_lock:
                    _pending_gen["n"] -= 1
        if not acquired:
            self._send(409, {"error": "Модель уже отвечает"})
            return
        try:
            with store_lock:
                chat = find_chat(cid) if cid else None
                if chat is None:
                    chat = {"id": uuid.uuid4().hex[:12], "title": "Новый чат",
                            "created": now_iso(), "updated": now_iso(), "messages": []}
                    if req_pid and find_project(req_pid):
                        chat["project_id"] = req_pid
                    store["chats"].append(chat)
                msgs = chat.setdefault("messages", [])
                if edit_index is not None:
                    try:
                        ei = int(edit_index)
                    except Exception:
                        ei = -1
                    if ei < 0 or ei >= len(msgs) or msgs[ei].get("role") != "user":
                        self._send(400, {"error": "Это сообщение нельзя изменить"})
                        return
                    kept_atts = list(msgs[ei].get("attachments") or [])
                    if not text and not kept_atts and not new_atts:
                        self._send(400, {"error": "Пустое сообщение"})
                        return
                    del msgs[ei:]
                    um = {"role": "user", "content": text, "ts": now_iso()}
                    merged = kept_atts + [a for a in new_atts if all(a["id"] != k.get("id") for k in kept_atts)]
                    if merged:
                        um["attachments"] = merged
                    msgs.append(um)
                    if ei == 0 or not chat.get("title") or chat.get("title") == "Новый чат":
                        first_user = next((m for m in msgs if m.get("role") == "user"), None)
                        if first_user is not None and msgs.index(first_user) == 0:
                            chat["title"] = make_title(first_user.get("content"))
                elif regenerate:
                    if msgs and msgs[-1].get("role") == "assistant":
                        msgs.pop()
                    if not msgs or msgs[-1].get("role") != "user":
                        self._send(400, {"error": "Нечего перегенерировать"})
                        return
                else:
                    um = {"role": "user", "content": text, "ts": now_iso()}
                    if new_atts:
                        um["attachments"] = new_atts
                    msgs.append(um)
                    if not chat.get("title") or chat.get("title") == "Новый чат":
                        first_user = next((m for m in msgs if m.get("role") == "user"), None)
                        t0 = (first_user.get("content") if first_user else text) or ""
                        if not t0.strip() and first_user and first_user.get("attachments"):
                            t0 = "Файл: " + str(first_user["attachments"][0].get("name"))
                        chat["title"] = make_title(t0 or text)
                chat["updated"] = now_iso()
                save_store()
                settings = dict(store["settings"])
                if request_temperature is not None:
                    settings["temperature"] = request_temperature
                chat["_request_system_prompt"] = (request_system or "").strip()[:8000]
                chat["_request_ui_lang"] = body.get("ui_lang") if body.get("ui_lang") in ("ru", "en") else ""
                cid = chat["id"]
                title = chat["title"]

            stop_event.clear()
            generating["chat_id"] = cid
            self._sse_start()
            try:
                pre_skills = [{"name": x["name"], "title": x.get("title") or x["name"], "pinned": bool(x.get("pinned")),
                               "auto": not bool(x.get("pinned"))}
                              for x in select_skills(text, has_files=bool(chat_files_for_prompt(chat.get("messages", []))))]
            except Exception:
                pre_skills = []
            self._sse({"type": "start", "chat_id": cid, "title": title, "skills": pre_skills})
            web_results = []
            if use_web:
                q_search = text
                if not q_search:
                    for m in reversed(chat.get("messages", [])):
                        if m.get("role") == "user" and (m.get("content") or "").strip():
                            q_search = m["content"].strip()
                            break
                if q_search:
                    try:
                        self._sse({"type": "status", "text": "Ищу в сети..."})
                    except Exception:
                        pass
                    web_results = web_search(q_search, max_results=5)
                    log(f"Веб-поиск '{q_search[:60]}': найдено {len(web_results)} источников")
                    try:
                        self._sse({"type": "web", "sources": web_results})
                    except Exception:
                        pass
            final = None
            client_gone = False
            try:
                for ev in generate_stream(chat, settings, web_results=web_results):
                    if ev["type"] in ("done", "error"):
                        final = ev
                        break
                    if not client_gone:
                        try:
                            self._sse(ev)
                        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                            client_gone = True
                            stop_event.set()
            except Exception as e:
                log("Сбой потока генерации:\n" + traceback.format_exc())
                final = {"type": "error", "message": str(e), "text": ""}

            if final is None:
                final = {"type": "error", "message": "Генерация прервана", "text": ""}

            answer = final.get("text", "") or ""
            with store_lock:
                c = find_chat(cid)
                if c is not None and (answer.strip() or final["type"] == "done"):
                    m = {"role": "assistant", "content": answer, "ts": now_iso()}
                    try:
                        used_model = active_model_info()
                        m["model"] = used_model.get("label") or used_model.get("name") or used_model.get("id") or ""
                    except Exception:
                        pass
                    if final["type"] == "done":
                        m["tokens"] = final.get("tokens")
                        m["tps"] = final.get("tps")
                        m["seconds"] = final.get("seconds")
                        if final.get("stopped"):
                            m["stopped"] = True
                    if final.get("skills"):
                        m["skills"] = final["skills"]
                    if final.get("file_read"):
                        m["file_read"] = final["file_read"]
                    if final.get("web_sources"):
                        m["web_sources"] = final["web_sources"]
                    c["messages"].append(m)
                    c["updated"] = now_iso()
                    save_store()
            final["chat_id"] = cid
            if not client_gone:
                try:
                    self._sse(final)
                except Exception:
                    pass
        finally:
            with store_lock:
                for c in store.get("chats", []):
                    c.pop("_request_system_prompt", None)
                    c.pop("_request_ui_lang", None)
            generating["chat_id"] = None
            touch()
            gen_lock.release()


def shutdown_later():
    time.sleep(0.3)
    srv = server_ref["server"]
    try:
        if srv:
            srv.shutdown()
    except Exception:
        pass
    # ждём окончания генерации, затем выходим и освобождаем VRAM
    got = gen_lock.acquire(timeout=15)
    log("Сервер остановлен, выход")
    _stop_llama_server()
    try:
        if torch is not None and torch.cuda.is_available():
            torch.cuda.empty_cache()
    except Exception:
        pass
    os._exit(0)


# ---------------------------------------------------------------- tray + hotkey
def focus_or_open_window():
    if os.name != "nt":
        open_app_window()
        return
    try:
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        found = []

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def cb(hwnd, lparam):
            if not user32.IsWindowVisible(hwnd):
                return True
            n = user32.GetWindowTextLengthW(hwnd)
            if n <= 0:
                return True
            buf = ctypes.create_unicode_buffer(n + 1)
            user32.GetWindowTextW(hwnd, buf, n + 1)
            if buf.value.startswith("Qwen3-4B Chat"):
                found.append(hwnd)
                return False
            return True

        user32.EnumWindows(cb, 0)
        if found:
            hwnd = found[0]
            if user32.IsIconic(hwnd):
                user32.ShowWindow(hwnd, 9)  # SW_RESTORE
            user32.SetForegroundWindow(hwnd)
            return
    except Exception:
        log("Не удалось найти окно:\n" + traceback.format_exc())
    open_app_window()


def run_hotkey():
    try:
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        MOD_ALT, MOD_CONTROL, MOD_NOREPEAT = 0x0001, 0x0002, 0x4000
        if not user32.RegisterHotKey(None, 0x51A1, MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, 0x51):
            log("Ctrl+Alt+Q занят другой программой, глобальный хоткей не зарегистрирован")
            return
        log("Глобальный хоткей Ctrl+Alt+Q зарегистрирован")
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) != 0:
            if msg.message == 0x0312:  # WM_HOTKEY
                touch()
                threading.Thread(target=focus_or_open_window, daemon=True).start()
    except Exception:
        log("Ошибка хоткея:\n" + traceback.format_exc())



def load_brand_icon():
    """Иконка трея в фирменном цвете Qwen (#615CED). Создаётся один раз рядом с приложением."""
    path = os.path.join(BASE_DIR, "qwen_app.ico")
    if not os.path.exists(path):
        path = os.path.join(BASE_DIR, "qwen_tray.ico")
    try:
        if not os.path.exists(path):
            from PIL import Image, ImageDraw, ImageFont
            size = 64
            img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
            d = ImageDraw.Draw(img)
            d.rounded_rectangle((0, 0, size - 1, size - 1), radius=14, fill=(0x61, 0x5C, 0xED, 255))
            font = None
            for fp in (r"C:\Windows\Fonts\seguisb.ttf", r"C:\Windows\Fonts\segoeui.ttf", r"C:\Windows\Fonts\arialbd.ttf"):
                try:
                    font = ImageFont.truetype(fp, 44)
                    break
                except Exception:
                    continue
            if font is None:
                font = ImageFont.load_default()
            box = d.textbbox((0, 0), "Q", font=font)
            w, h = box[2] - box[0], box[3] - box[1]
            d.text(((size - w) / 2 - box[0], (size - h) / 2 - box[1]), "Q", font=font, fill=(255, 255, 255, 255))
            img.save(path, format="ICO", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64)])
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        user32.LoadImageW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT,
                                      ctypes.c_int, ctypes.c_int, wintypes.UINT]
        user32.LoadImageW.restype = wintypes.HANDLE
        icon = user32.LoadImageW(None, path, 1, 0, 0, 0x0010 | 0x0040)  # LR_LOADFROMFILE | LR_DEFAULTSIZE
        return icon
    except Exception:
        log("Иконка трея Qwen не создана:\n" + traceback.format_exc())
        return None


def run_tray():
    try:
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        shell32 = ctypes.windll.shell32
        kernel32 = ctypes.windll.kernel32

        WM_TRAY = 0x0400 + 20
        WM_COMMAND = 0x0111
        WM_LBUTTONUP = 0x0202
        WM_LBUTTONDBLCLK = 0x0203
        WM_RBUTTONUP = 0x0205
        WM_DESTROY = 0x0002
        ID_OPEN, ID_SLEEP, ID_EXIT = 1001, 1002, 1003

        LRESULT = ctypes.c_ssize_t
        WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

        class WNDCLASSW(ctypes.Structure):
            _fields_ = [("style", wintypes.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int),
                        ("cbWndExtra", ctypes.c_int), ("hInstance", wintypes.HINSTANCE), ("hIcon", wintypes.HICON),
                        ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HBRUSH),
                        ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR)]

        class NOTIFYICONDATAW(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.DWORD), ("hWnd", wintypes.HWND), ("uID", wintypes.UINT),
                        ("uFlags", wintypes.UINT), ("uCallbackMessage", wintypes.UINT), ("hIcon", wintypes.HICON),
                        ("szTip", wintypes.WCHAR * 128), ("dwState", wintypes.DWORD), ("dwStateMask", wintypes.DWORD),
                        ("szInfo", wintypes.WCHAR * 256), ("uVersion", wintypes.UINT),
                        ("szInfoTitle", wintypes.WCHAR * 64), ("dwInfoFlags", wintypes.DWORD),
                        ("guidItem", ctypes.c_byte * 16), ("hBalloonIcon", wintypes.HICON)]

        user32.DefWindowProcW.restype = LRESULT
        user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        user32.CreateWindowExW.restype = wintypes.HWND
        user32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                                           ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                           wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]
        user32.LoadIconW.restype = wintypes.HICON
        shell32.ExtractIconW.restype = wintypes.HICON

        def show_menu(hwnd):
            menu = user32.CreatePopupMenu()
            user32.AppendMenuW(menu, 0, ID_OPEN, "Открыть Qwen3-4B")
            user32.AppendMenuW(menu, 0, ID_SLEEP, "Освободить VRAM")
            user32.AppendMenuW(menu, 0x0800, 0, None)
            user32.AppendMenuW(menu, 0, ID_EXIT, "Выход")
            pt = wintypes.POINT()
            user32.GetCursorPos(ctypes.byref(pt))
            user32.SetForegroundWindow(hwnd)
            user32.TrackPopupMenu(menu, 0x0002 | 0x0080, pt.x, pt.y, 0, hwnd, None)
            user32.PostMessageW(hwnd, 0, 0, 0)
            user32.DestroyMenu(menu)

        nid_holder = {}

        def wndproc(hwnd, msg, wparam, lparam):
            if msg == WM_TRAY:
                ev = lparam & 0xFFFF
                if ev in (WM_LBUTTONUP, WM_LBUTTONDBLCLK):
                    threading.Thread(target=focus_or_open_window, daemon=True).start()
                elif ev == WM_RBUTTONUP:
                    show_menu(hwnd)
                return 0
            if msg == WM_COMMAND:
                cmd = wparam & 0xFFFF
                if cmd == ID_OPEN:
                    threading.Thread(target=focus_or_open_window, daemon=True).start()
                elif cmd == ID_SLEEP:
                    threading.Thread(target=unload_model, daemon=True).start()
                elif cmd == ID_EXIT:
                    log("Выход из трея")
                    nid = nid_holder.get("nid")
                    if nid is not None:
                        shell32.Shell_NotifyIconW(2, ctypes.byref(nid))
                    stop_event.set()
                    threading.Thread(target=shutdown_later, daemon=True).start()
                return 0
            if msg == WM_DESTROY:
                user32.PostQuitMessage(0)
                return 0
            return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

        proc = WNDPROC(wndproc)
        hinst = kernel32.GetModuleHandleW(None)
        wc = WNDCLASSW()
        wc.lpfnWndProc = proc
        wc.hInstance = hinst
        wc.lpszClassName = "QwenChatTrayWindow"
        if not user32.RegisterClassW(ctypes.byref(wc)):
            log("Трей: RegisterClassW не удался")
        hwnd = user32.CreateWindowExW(0, "QwenChatTrayWindow", "Qwen3-4B tray", 0, 0, 0, 0, 0,
                                      wintypes.HWND(-3), None, hinst, None)  # HWND_MESSAGE
        if not hwnd:
            log("Трей: не удалось создать окно")
            return
        icon = load_brand_icon()
        if not icon:
            icon = shell32.ExtractIconW(hinst, sys.executable, 0)
        if not icon or icon == 1:
            icon = user32.LoadIconW(None, ctypes.c_wchar_p(32512))  # IDI_APPLICATION
        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.hWnd = hwnd
        nid.uID = 1
        nid.uFlags = 1 | 2 | 4
        nid.uCallbackMessage = WM_TRAY
        nid.hIcon = icon
        nid.szTip = "Qwen3-4B Chat — Ctrl+Alt+Q открыть"
        nid_holder["nid"] = nid
        nid_holder["proc"] = proc
        if shell32.Shell_NotifyIconW(0, ctypes.byref(nid)):
            log("Иконка в трее добавлена")
        else:
            log("Трей: Shell_NotifyIconW не удался")
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))
    except Exception:
        log("Ошибка трея:\n" + traceback.format_exc())


def run_posix_tray():
    """Optional tray for Linux desktops and macOS. Headless systems need no tray."""
    if os.name == "nt":
        return
    if sys.platform.startswith("linux") and not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        return
    # macOS requires GUI event loops on the main thread; keep the default browser-only mode there.
    if sys.platform == "darwin":
        return
    try:
        import pystray
        from PIL import Image, ImageDraw
        icon_path = os.path.join(BASE_DIR, "qwen_app.ico")
        if os.path.isfile(icon_path):
            image = Image.open(icon_path).convert("RGBA")
        else:
            image = Image.new("RGBA", (64, 64), (97, 92, 237, 255))
            ImageDraw.Draw(image).text((24, 24), "Q", fill="white")

        def quit_app(icon, item):
            icon.stop()
            threading.Thread(target=shutdown_later, daemon=True).start()

        menu = pystray.Menu(
            pystray.MenuItem("Open Qwen3-4B Chat", lambda icon, item: focus_or_open_window(), default=True),
            pystray.MenuItem("Quit", quit_app),
        )
        pystray.Icon("qwen3-desktop-chat", image, "Qwen3-4B Chat", menu).run()
    except (Exception, SystemExit) as e:
        log(f"Системный трей недоступен, приложение продолжает работать в браузере: {e}")


def main():
    global PORT
    args = sys.argv[1:]
    no_browser = "--no-browser" in args
    env_port = (os.environ.get("QWEN_PORT") or "").strip()
    if env_port:
        try:
            PORT = int(env_port)
        except Exception:
            pass
    if "--port" in args:
        try:
            PORT = int(args[args.index("--port") + 1])
        except Exception:
            pass

    if sys.stdout is None or sys.stderr is None:
        try:
            f = open(LOG_FILE, "a", encoding="utf-8", buffering=1)
            sys.stdout = f
            sys.stderr = f
        except Exception:
            pass

    mutex_busy = False
    if os.name == "nt":
        try:
            import ctypes
            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            k32.CreateMutexW.restype = ctypes.c_void_p
            handle = k32.CreateMutexW(None, False, "Local\\Qwen3-4B-Chat-%d" % PORT)
            globals()["_mutex_handle"] = handle
            mutex_busy = ctypes.get_last_error() == 183  # ERROR_ALREADY_EXISTS
        except Exception:
            mutex_busy = False
    if mutex_busy:
        for _ in range(20):
            if probe_existing():
                break
            time.sleep(0.25)
        log("Приложение уже запущено — открываю окно")
        if not no_browser:
            focus_or_open_window()
        return

    try:
        srv = QuietThreadingHTTPServer((HOST, PORT), Handler)
    except OSError:
        if probe_existing():
            log("Приложение уже запущено — открываю окно")
            if not no_browser:
                open_app_window()
            return
        log(f"Порт {PORT} занят другой программой")
        return
    srv.daemon_threads = True
    server_ref["server"] = srv

    global NO_TRAY
    NO_TRAY = "--no-tray" in args
    load_store()
    load_projects()
    try:
        cleanup_orphan_uploads()
    except Exception:
        pass
    info = apply_selected_model()
    log(f"Модель по умолчанию: {info['label']} ({info['path']})")
    threading.Thread(target=load_model, daemon=True).start()
    threading.Thread(target=idle_watcher, daemon=True).start()
    if os.name == "nt" and not NO_TRAY:
        threading.Thread(target=run_tray, daemon=True).start()
        threading.Thread(target=run_hotkey, daemon=True).start()
    elif os.name != "nt" and not NO_TRAY and os.environ.get("QWEN_TRAY") == "1":
        threading.Thread(target=run_posix_tray, daemon=True).start()
    log(f"Сервер запущен: http://{HOST}:{PORT}/")

    if not no_browser:
        threading.Thread(target=open_app_window, daemon=True).start()
    previous_handlers = {}
    if os.name != "nt":
        def handle_signal(signum, frame):
            raise KeyboardInterrupt()
        for sig in (signal.SIGTERM, signal.SIGHUP):
            try:
                previous_handlers[sig] = signal.signal(sig, handle_signal)
            except (ValueError, OSError):
                pass
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        if os.name != "nt":
            _stop_llama_server()
            srv.server_close()
            for sig, handler in previous_handlers.items():
                try:
                    signal.signal(sig, handler)
                except (ValueError, OSError):
                    pass


if __name__ == "__main__":
    try:
        main()
    except Exception:
        log("Критическая ошибка:\n" + traceback.format_exc())
