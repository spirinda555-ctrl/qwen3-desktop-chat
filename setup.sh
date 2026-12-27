#!/usr/bin/env bash
set -Eeuo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

die() { echo "[ERROR] $*" >&2; exit 1; }
warn() { echo "[WARNING] $*" >&2; }

WITH_TRANSFORMERS=0
DETECT_ONLY=0
for arg in "$@"; do
  case "$arg" in
    --with-transformers) WITH_TRANSFORMERS=1 ;;
    --detect-only) DETECT_ONLY=1 ;;
    -h|--help)
      echo "Usage: ./setup.sh [--with-transformers] [--detect-only]"
      echo "  --with-transformers  Also install PyTorch and Transformers."
      echo "  --detect-only        Show the detected operating system, architecture and GPU."
      exit 0 ;;
    *) die "Unknown option: $arg" ;;
  esac
done

OS="$(uname -s)"
case "$OS" in
  Linux|Darwin) ;;
  *) die "Unsupported operating system: $OS. On Windows, run setup.bat." ;;
esac

ARCH="$(uname -m)"
if [[ "$OS" == "Darwin" && "$(sysctl -n hw.optional.arm64 2>/dev/null || true)" == "1" ]]; then
  ARCH="arm64"
fi
case "$ARCH" in
  x86_64|amd64) ARCH="x64" ;;
  arm64|aarch64) ARCH="arm64" ;;
  *) die "Unsupported architecture: $ARCH. Supported: x86_64 and arm64." ;;
esac

GPU="cpu"
if [[ "$OS" == "Darwin" ]]; then
  if [[ "$ARCH" == "arm64" ]]; then GPU="metal"; fi
else
  if command -v nvidia-smi >/dev/null 2>&1 && nvidia-smi -L >/dev/null 2>&1; then
    GPU="cuda"
  else
    DISPLAY_INFO=""
    if command -v vulkaninfo >/dev/null 2>&1; then
      DISPLAY_INFO="$(vulkaninfo --summary 2>/dev/null | sed -n 's/^[[:space:]]*deviceName[[:space:]]*=[[:space:]]*//p' | grep -Eiv 'llvmpipe|lavapipe|swiftshader|software' || true)"
    fi
    if [[ -z "$DISPLAY_INFO" ]] && command -v lspci >/dev/null 2>&1; then
      DISPLAY_INFO="$(lspci 2>/dev/null | grep -Ei 'VGA compatible controller|3D controller|Display controller' | grep -Ei 'NVIDIA|AMD|ATI|Radeon|Advanced Micro Devices|Intel' || true)"
    fi
    if [[ -z "$DISPLAY_INFO" ]]; then
      for vendor_file in /sys/class/drm/card[0-9]*/device/vendor; do
        [[ -r "$vendor_file" ]] || continue
        case "$(cat "$vendor_file" 2>/dev/null || true)" in
          0x1002|0x8086|0x10de) DISPLAY_INFO="GPU" ;;
        esac
      done
    fi
    if [[ -n "$DISPLAY_INFO" ]]; then GPU="vulkan"; fi
  fi
fi

case "${QWEN_BACKEND:-}" in
  "") ;;
  cpu|cuda|vulkan)
    [[ "$OS" == "Linux" ]] || die "QWEN_BACKEND can only override the backend on Linux."
    GPU="$QWEN_BACKEND" ;;
  *) die "QWEN_BACKEND must be cpu, cuda or vulkan." ;;
esac

echo "Qwen3 Desktop Chat setup"
echo "Platform: $OS ($ARCH)"
echo "Acceleration: $GPU"
if [[ "$DETECT_ONLY" == "1" ]]; then exit 0; fi

PY=""
for candidate in "${QWEN_PYTHON:-}" python3 python3.13 python3.12 python3.11 python3.14; do
  [[ -n "$candidate" ]] || continue
  if command -v "$candidate" >/dev/null 2>&1 &&
     "$candidate" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' >/dev/null 2>&1; then
    PY="$(command -v "$candidate")"
    break
  fi
done
if [[ -z "$PY" ]]; then
  echo "Python 3.11 or newer is required." >&2
  if [[ "$OS" == "Darwin" ]]; then
    echo "Install it with: brew install python@3.12" >&2
  else
    echo "Install Python 3.11+ and its venv module using your distribution's package manager." >&2
    echo "Ubuntu/Debian: sudo apt install python3 python3-venv python3-pip" >&2
  fi
  exit 1
fi

echo "[1/4] Creating the Python environment..."
if [[ ! -x .venv/bin/python ]]; then
  if ! "$PY" -m venv .venv; then
    die "Could not create .venv. On Debian/Ubuntu install python3-venv and run ./setup.sh again."
  fi
fi
VPY="$ROOT/.venv/bin/python"
"$VPY" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' ||
  die ".venv uses Python older than 3.11. Remove .venv and run ./setup.sh again."

echo "[2/4] Installing dependencies..."
"$VPY" -m pip install --disable-pip-version-check --upgrade pip || warn "Could not upgrade pip; continuing with the installed version."
"$VPY" -m pip install --disable-pip-version-check Pillow
if ! "$VPY" -m pip install --disable-pip-version-check --only-binary=:all: "piper-tts==1.9.2"; then
  warn "Piper was not installed. The app will use browser speech or retry on first use."
fi
if ! "$VPY" -m pip install --disable-pip-version-check --only-binary=:all: faster-whisper; then
  warn "faster-whisper was not installed. Voice input will use browser speech recognition."
fi
if [[ "$WITH_TRANSFORMERS" == "1" ]]; then
  "$VPY" -m pip install --disable-pip-version-check -r requirements.txt
fi

mkdir -p llama-bin models
TMP="$(mktemp -d "$ROOT/.setup-tmp.XXXXXX")"
cleanup() { rm -rf "$TMP"; }
trap cleanup EXIT

echo "[3/4] Installing llama.cpp..."
llama_works() {
  local binary="$1"
  [[ -n "$binary" && -x "$binary" ]] || return 1
  local dir
  binary="$("$VPY" -c 'import os,sys; print(os.path.realpath(sys.argv[1]))' "$binary")"
  dir="$(dirname "$binary")"
  if [[ "$OS" == "Darwin" ]]; then
    DYLD_LIBRARY_PATH="$dir${DYLD_LIBRARY_PATH:+:$DYLD_LIBRARY_PATH}" "$binary" --version >/dev/null 2>&1
  else
    LD_LIBRARY_PATH="$dir${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}" "$binary" --version >/dev/null 2>&1
  fi
}

install_release() {
  local backend="$1"
  rm -rf "$TMP/release"
  mkdir -p "$TMP/release"
  "$VPY" - "$TMP/release" "$OS" "$ARCH" "$backend" <<'PY'
import hashlib, json, os, re, shutil, subprocess, sys, tarfile, time, urllib.request
from pathlib import Path

dest, os_name, arch, backend = Path(sys.argv[1]), sys.argv[2], sys.argv[3], sys.argv[4]

def get_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": "qwen3-desktop-chat-setup", "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)

def download(asset, path):
    url = asset["browser_download_url"]
    if not url.startswith("https://github.com/ggml-org/llama.cpp/releases/download/"):
        raise RuntimeError("Unexpected download URL")
    print("Downloading " + asset["name"], flush=True)
    last = None
    for attempt in range(3):
        try:
            if shutil.which("curl"):
                subprocess.run(["curl", "-fL", "--retry", "3", "--connect-timeout", "20", "-o", str(path), url], check=True)
            else:
                with urllib.request.urlopen(url, timeout=60) as r, open(path, "wb") as f:
                    shutil.copyfileobj(r, f, 1024 * 1024)
            digest = asset.get("digest") or ""
            if digest.startswith("sha256:"):
                h = hashlib.sha256()
                with open(path, "rb") as f:
                    for chunk in iter(lambda: f.read(1024 * 1024), b""):
                        h.update(chunk)
                if h.hexdigest() != digest.split(":", 1)[1]:
                    raise RuntimeError("Checksum mismatch: " + asset["name"])
            return
        except Exception as e:
            last = e
            time.sleep(1 + attempt)
    raise RuntimeError(str(last))

def cuda_version():
    try:
        out = subprocess.check_output(["nvidia-smi"], stderr=subprocess.DEVNULL, timeout=5).decode("utf-8", "replace")
        m = re.search(r"CUDA(?: UMD)? Version:\s*(\d+)\.(\d+)", out)
        if m:
            return tuple(map(int, m.groups()))
    except Exception:
        pass
    return None

def select(release):
    assets = release.get("assets", [])
    tag = release.get("tag_name", "")
    by_name = {a["name"]: a for a in assets}
    if os_name == "Darwin":
        a = by_name.get(f"llama-{tag}-bin-macos-{arch}.tar.gz")
        return [a] if a else []
    if backend == "cuda":
        supported = cuda_version()
        options = []
        for a in assets:
            m = re.fullmatch(rf"llama-{re.escape(tag)}-bin-ubuntu-cuda-(\d+)\.(\d+)-{arch}\.tar\.gz", a["name"])
            if m:
                ver = (int(m[1]), int(m[2]))
                if supported is None or ver <= supported:
                    options.append((ver, a))
        if not options:
            return []
        # Prefer the older compatible CUDA runtime for broader driver support.
        ver, a = sorted(options, key=lambda x: x[0])[0]
        result = [a]
        runtime = by_name.get(f"cudart-llama-{tag}-bin-ubuntu-cuda-{ver[0]}.{ver[1]}-{arch}.tar.gz")
        if runtime:
            result.append(runtime)
        return result
    suffix = "vulkan-" if backend == "vulkan" else ""
    for distro in ("ubuntu", "linux"):
        a = by_name.get(f"llama-{tag}-bin-{distro}-{suffix}{arch}.tar.gz")
        if a:
            return [a]
    return []

PINNED_ASSETS = {
    "cudart-llama-b13718-bin-ubuntu-cuda-12.8-x64.tar.gz": "b6ed884abfb3e0633dfce4ee9fe3c7ec37faa0664b7b5277a007f95b971b7c95",
    "cudart-llama-b13718-bin-ubuntu-cuda-13.5-arm64.tar.gz": "85f94bb589b40ddf96c7864e6013cc742d90a5819428cf16d0c88c33d4270250",
    "cudart-llama-b13718-bin-ubuntu-cuda-13.5-x64.tar.gz": "b4116fd7b0a5151d05fb69cc70f4441e0ac271b7ec724361a911580c2046c0bd",
    "llama-b13718-bin-macos-arm64.tar.gz": "51e7cdb802fd2cf885bee0ef85ae0af97c4d39527b25d0cc19825ac86fbfd852",
    "llama-b13718-bin-ubuntu-arm64.tar.gz": "1c5379eb3ff660da4472248c08b17ea96bba4b433c4350ce69fe2aa017d7891b",
    "llama-b13718-bin-ubuntu-cuda-12.8-x64.tar.gz": "6b957dfd604038f21d3173ef71cf99f723b7f87168b056dab8a62518e65ee7f7",
    "llama-b13718-bin-ubuntu-cuda-13.5-arm64.tar.gz": "d72aadf09507dee84dabb8df923bdaaf6db626dcafbe1ea64e87b542f0b4d292",
    "llama-b13718-bin-ubuntu-cuda-13.5-x64.tar.gz": "1bb9605c179a7833c8fb1ae0904bb828df5b2dfb22ac2fd86b1d70c9d63367de",
    "llama-b13718-bin-ubuntu-vulkan-arm64.tar.gz": "518447a5f2f35ebe0435269cf0ef2d04dc4113c653fc04afe138370775f4fe18",
    "llama-b13718-bin-ubuntu-vulkan-x64.tar.gz": "9ca5934106f32a8ddaf6d73553c91fae6402bb880bc48e373e087f0de7037a81",
    "llama-b13718-bin-ubuntu-x64.tar.gz": "0aeb71e7a2227da4e52ce64b9af50a5eb7d232730f846cd3d586392cbd50e0ff"
}

def releases():
    tag = "b13718"
    yield {"tag_name": tag, "assets": [
        {"name": name,
         "browser_download_url": f"https://github.com/ggml-org/llama.cpp/releases/download/{tag}/{name}",
         "digest": "sha256:" + digest if digest else ""}
        for name, digest in PINNED_ASSETS.items()
    ]}
    base = "https://api.github.com/repos/ggml-org/llama.cpp/releases"
    try:
        for r in get_json(base + "?per_page=5"):
            if not r.get("draft") and r.get("tag_name") != tag:
                yield r
    except Exception as e:
        print(f"Could not read recent llama.cpp releases: {e}", file=sys.stderr)

def extract(archive, target):
    target = target.resolve()
    with tarfile.open(archive, "r:gz") as tf:
        members = tf.getmembers()
        for m in members:
            p = (target / m.name).resolve()
            if p != target and target not in p.parents:
                raise RuntimeError("Unsafe path in archive")
            if m.isdev() or m.isfifo():
                raise RuntimeError("Unsupported file in archive")
            if m.issym():
                link = (p.parent / m.linkname).resolve()
                if link != target and target not in link.parents:
                    raise RuntimeError("Unsafe symbolic link in archive")
            if m.islnk():
                link = (target / m.linkname).resolve()
                if link != target and target not in link.parents:
                    raise RuntimeError("Unsafe hard link in archive")
        if hasattr(tarfile, "data_filter"):
            tf.extractall(target, members=members, filter="data")
        else:
            tf.extractall(target, members=members)

try:
    chosen = []
    for release in releases():
        chosen = select(release)
        if chosen:
            break
    if not chosen:
        raise RuntimeError(f"No prebuilt llama.cpp release found for {os_name} {arch} ({backend})")
    extracted = dest / "extracted"
    extracted.mkdir()
    archives = []
    for i, asset in enumerate(chosen):
        archive = dest / f"archive-{i}.tar.gz"
        download(asset, archive)
        archives.append(archive)
    extract(archives[0], extracted)
    servers = [p for p in extracted.rglob("llama-server") if p.is_file()]
    if not servers:
        raise RuntimeError("llama-server is missing from the downloaded archive")
    server = servers[0]
    bundle = server.parent
    for i, archive in enumerate(archives[1:]):
        extra = dest / f"extra-{i}"
        extra.mkdir()
        extract(archive, extra)
        for lib in extra.rglob("*"):
            if lib.is_file() and (".so" in lib.name or ".dylib" in lib.name):
                shutil.copy2(lib, bundle / lib.name)
    server.chmod(server.stat().st_mode | 0o111)
    (dest / "bundle-path").write_text(str(bundle), encoding="utf-8")
except Exception as e:
    print(f"[WARNING] {e}", file=sys.stderr)
    sys.exit(1)
PY
  local bundle
  bundle="$(cat "$TMP/release/bundle-path")"
  if ! llama_works "$bundle/llama-server"; then
    warn "The downloaded $backend build cannot run on this system."
    return 1
  fi
  # Keep the complete bundle together so shared libraries and symbolic links remain valid.
  rm -rf "$ROOT/llama-bin/runtime"
  mv "$bundle" "$ROOT/llama-bin/runtime"
  rm -f "$ROOT/llama-bin/llama-server"
  ln -s "runtime/llama-server" "$ROOT/llama-bin/llama-server"
  return 0
}

INSTALLED=0
if [[ -n "${QWEN_LLAMA_SERVER:-}" ]] && llama_works "${QWEN_LLAMA_SERVER}"; then
  echo "Using QWEN_LLAMA_SERVER: $QWEN_LLAMA_SERVER"
  INSTALLED=1
elif llama_works "$ROOT/llama-bin/llama-server"; then
  echo "llama-server is already installed in llama-bin/."
  INSTALLED=1
fi

if [[ "$INSTALLED" == "0" ]]; then
  if [[ "$OS" == "Darwin" ]]; then
    BACKENDS=("$GPU")
  else
    case "$GPU" in
      cuda) BACKENDS=(cuda vulkan cpu) ;;
      vulkan) BACKENDS=(vulkan cpu) ;;
      *) BACKENDS=(cpu) ;;
    esac
  fi
  for backend in "${BACKENDS[@]}"; do
    echo "Trying llama.cpp build: $backend"
    if install_release "$backend"; then
      INSTALLED=1
      break
    fi
    warn "Could not install the $backend build."
  done
fi

if [[ "$INSTALLED" == "0" ]]; then
  SYSTEM_LLAMA="$(command -v llama-server || true)"
  if [[ -z "$SYSTEM_LLAMA" && "$OS" == "Darwin" ]]; then
    for candidate in /opt/homebrew/bin/llama-server /usr/local/bin/llama-server; do
      if [[ -x "$candidate" ]]; then SYSTEM_LLAMA="$candidate"; break; fi
    done
  fi
  if [[ -n "$SYSTEM_LLAMA" ]] && "$SYSTEM_LLAMA" --version >/dev/null 2>&1; then
    echo "Using system llama-server: $SYSTEM_LLAMA"
    INSTALLED=1
  elif [[ "$OS" == "Darwin" ]]; then
    if command -v brew >/dev/null 2>&1; then
      echo "Installing llama.cpp with Homebrew..."
      if brew install llama.cpp; then
        SYSTEM_LLAMA="$(command -v llama-server || true)"
        [[ -n "$SYSTEM_LLAMA" ]] || SYSTEM_LLAMA="$(brew --prefix)/bin/llama-server"
        if [[ -x "$SYSTEM_LLAMA" ]]; then
          rm -f "$ROOT/llama-bin/llama-server"
          ln -s "$SYSTEM_LLAMA" "$ROOT/llama-bin/llama-server"
          INSTALLED=1
        fi
      fi
    fi
    if [[ "$INSTALLED" == "0" ]]; then
      die "Could not install llama.cpp. Run: brew install llama.cpp, then run ./setup.sh again."
    fi
  else
    die "Could not install llama.cpp. Install llama-server, add it to PATH or set QWEN_LLAMA_SERVER, and run ./setup.sh again."
  fi
fi

echo "[4/4] Downloading the default model..."
GGUF_FILE="Qwen3-4B-Instruct-2507-Q4_K_M.gguf"
"$VPY" - "$ROOT/models" "$GGUF_FILE" <<'PY'
import os, shutil, subprocess, sys, urllib.request
from pathlib import Path

folder, name = Path(sys.argv[1]), sys.argv[2]
target = folder / name

def valid(path):
    try:
        if path.stat().st_size <= 1024 * 1024:
            return False
        with open(path, "rb") as f:
            return f.read(4) == b"GGUF"
    except OSError:
        return False

if valid(target):
    print(f"Model already exists: models/{name}")
    sys.exit(0)

urls = [
    f"https://huggingface.co/unsloth/Qwen3-4B-Instruct-2507-GGUF/resolve/main/{name}",
    "https://huggingface.co/bartowski/Qwen_Qwen3-4B-Instruct-2507-GGUF/resolve/main/Qwen_Qwen3-4B-Instruct-2507-Q4_K_M.gguf",
]
part = folder / (name + ".part")
print("Downloading Qwen3-4B-Instruct-2507 (about 2.5 GB). An interrupted download can be resumed by running ./setup.sh again.", flush=True)
for i, url in enumerate(urls):
    try:
        if i:
            part.unlink(missing_ok=True)
        if shutil.which("curl"):
            cmd = ["curl", "-fL", "--retry", "5", "--connect-timeout", "20", "-C", "-", "-o", str(part), url]
            result = subprocess.run(cmd)
            if result.returncode != 0:
                # A completed partial file or a server without range support requires a fresh download.
                part.unlink(missing_ok=True)
                subprocess.run(["curl", "-fL", "--retry", "3", "--connect-timeout", "20", "-o", str(part), url], check=True)
        else:
            with urllib.request.urlopen(url, timeout=60) as r, open(part, "wb") as f:
                expected = int(r.headers.get("Content-Length") or 0)
                shutil.copyfileobj(r, f, 1024 * 1024)
            if expected and part.stat().st_size != expected:
                raise RuntimeError("Incomplete model download")
        if not valid(part):
            raise RuntimeError("The downloaded file is not a valid GGUF model")
        os.replace(part, target)
        print(f"Saved models/{name}")
        sys.exit(0)
    except KeyboardInterrupt:
        print("\nDownload interrupted. Run ./setup.sh again to resume.", file=sys.stderr)
        sys.exit(130)
    except Exception as e:
        print(f"[WARNING] Model download failed: {e}", file=sys.stderr)
sys.exit("[ERROR] Could not download the model. Check your connection and run ./setup.sh again.")
PY

chmod +x "$ROOT/setup.sh" "$ROOT/run.sh" 2>/dev/null || true
echo
echo "Setup complete. Start the application with:"
echo "  ./run.sh"
