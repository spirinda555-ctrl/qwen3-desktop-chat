@echo off
chcp 65001 >nul
setlocal EnableDelayedExpansion
cd /d "%~dp0"

echo ============================================================
echo   Qwen3-4B Desktop Chat - Установщик в 1 клик (Windows)
echo ============================================================
echo.

rem 1. Проверка Python
where python >nul 2>&1
if errorlevel 1 (
    echo [ОШИБКА] Python не найден в PATH.
    echo Скачайте Python 3.11+ с https://www.python.org/downloads/
    echo Обязательно отметьте галочку "Add Python to PATH" при установке.
    pause
    exit /b 1
)
for /f "tokens=*" %%v in ('python --version 2^>^&1') do echo [OK] Найден %%v

rem 2. Автоопределение видеокарты и VRAM
set "GPU_VENDOR=cpu"
set "GPU_NAME=CPU"
set "VRAM_MB=0"

for /f "usebackq tokens=1,2,3 delims=|" %%a in (`powershell -NoProfile -Command ^
  "$v='cpu'; $n='CPU'; $m=0; "^
  "try { $nv = nvidia-smi --query-gpu=name,memory.total --format=csv,noheader,nounits 2>$null; if ($nv) { $p=($nv -split [char]10)[0] -split ','; $v='nvidia'; $n=$p[0].Trim(); $m=[int]$p[1].Trim() } } catch {}; "^
  "if ($v -eq 'cpu') { $gs = Get-CimInstance Win32_VideoController | Where-Object { $_.Name -notmatch 'Basic Display|Virtual|Remote' }; foreach ($g in $gs) { $nm=$g.Name; $ram=[int]([double]$g.AdapterRAM/1MB); if ($nm -match 'NVIDIA') { $v='nvidia'; $n=$nm; $m=$ram; break } elseif ($nm -match 'AMD|Radeon') { $v='amd'; $n=$nm; $m=$ram; break } elseif ($nm -match 'Intel' -and $v -eq 'cpu') { $v='intel'; $n=$nm; $m=$ram } } }; "^
  "Write-Output ($v+'|'+$n+'|'+$m)"`) do (
    set "GPU_VENDOR=%%a"
    set "GPU_NAME=%%b"
    set "VRAM_MB=%%c"
)

echo [Оборудование] Видеокарта: !GPU_NAME! (вендор: !GPU_VENDOR!, VRAM: !VRAM_MB! МБ)
echo.

rem 3. Создание виртуального окружения .venv и установка базовых пакетов
if not exist ".venv\Scripts\python.exe" (
    echo [1/4] Создаю виртуальное окружение .venv...
    python -m venv .venv
)
echo [2/4] Устанавливаю Pillow (для иконки в трее)...
".venv\Scripts\python.exe" -m pip install --upgrade pip >nul 2>&1
".venv\Scripts\pip.exe" install Pillow

rem Offline speech recognition (faster-whisper, CPU)
".venv\Scripts\python.exe" -c "import faster_whisper, av" >nul 2>&1
if errorlevel 1 (
    echo Installing faster-whisper for offline voice input...
    ".venv\Scripts\python.exe" -m pip install --disable-pip-version-check --only-binary=:all: faster-whisper
    if errorlevel 1 echo [WARNING] faster-whisper was not installed. Voice input will use browser speech recognition.
) else (
    echo [OK] faster-whisper is already installed.
)
echo.
set /p "INST_TF=Установить также PyTorch + transformers для HF-моделей? (для быстрого GGUF это НЕ нужно) [y/N]: "
if /i "!INST_TF!"=="y" (
    echo Устанавливаю зависимости из requirements.txt...
    ".venv\Scripts\pip.exe" install -r requirements.txt
)

rem 4. Скачивание llama-server под видеокарту пользователя
set "LLAMA_TAG=b13718"
set "LLAMA_BASE=https://github.com/ggml-org/llama.cpp/releases/download/!LLAMA_TAG!"
if not exist "llama-bin" mkdir "llama-bin"
if not exist "models" mkdir "models"

if not exist "llama-bin\llama-server.exe" (
    echo.
    echo [3/4] Подбираю сборку llama.cpp под вашу видеокарту...
    if /i "!GPU_VENDOR!"=="nvidia" (
        echo Выбрана сборка CUDA 12.4 ^(NVIDIA GPU^).
        curl.exe -L -f --retry 3 -C - -o "llama-bin\_llama.zip" "!LLAMA_BASE!/llama-!LLAMA_TAG!-bin-win-cuda-12.4-x64.zip"
        curl.exe -L -f --retry 3 -C - -o "llama-bin\_cudart.zip" "!LLAMA_BASE!/cudart-llama-bin-win-cuda-12.4-x64.zip"
        tar -xf "llama-bin\_llama.zip" -C "llama-bin"
        tar -xf "llama-bin\_cudart.zip" -C "llama-bin"
        del /q "llama-bin\_llama.zip" "llama-bin\_cudart.zip" 2>nul
    ) else if /i "!GPU_VENDOR!"=="amd" (
        echo Выбрана сборка Vulkan ^(AMD Radeon GPU^).
        curl.exe -L -f --retry 3 -C - -o "llama-bin\_llama.zip" "!LLAMA_BASE!/llama-!LLAMA_TAG!-bin-win-vulkan-x64.zip"
        tar -xf "llama-bin\_llama.zip" -C "llama-bin"
        del /q "llama-bin\_llama.zip" 2>nul
    ) else if /i "!GPU_VENDOR!"=="intel" (
        echo Выбрана сборка Vulkan ^(Intel GPU^).
        curl.exe -L -f --retry 3 -C - -o "llama-bin\_llama.zip" "!LLAMA_BASE!/llama-!LLAMA_TAG!-bin-win-vulkan-x64.zip"
        tar -xf "llama-bin\_llama.zip" -C "llama-bin"
        del /q "llama-bin\_llama.zip" 2>nul
    ) else (
        echo Дискретная видеокарта не обнаружена - выбрана CPU-сборка llama.cpp.
        curl.exe -L -f --retry 3 -C - -o "llama-bin\_llama.zip" "!LLAMA_BASE!/llama-!LLAMA_TAG!-bin-win-cpu-x64.zip"
        tar -xf "llama-bin\_llama.zip" -C "llama-bin"
        del /q "llama-bin\_llama.zip" 2>nul
    )
) else (
    echo [3/4] llama-server.exe уже установлен в llama-bin.
)

rem 5. Подбор и скачивание модели Qwen3-4B GGUF
set "GGUF_FILE=Qwen3-4B-Instruct-2507-Q4_K_M.gguf"
if !VRAM_MB! GEQ 8000 (
    echo.
    echo У вас ^>= 8 ГБ VRAM. Можно скачать Q6_K ^(3.3 ГБ, выше качество^) или Q4_K_M ^(2.5 ГБ, быстрее^).
    set /p "PICK_Q6=Скачать Q6_K вместо Q4_K_M? [y/N]: "
    if /i "!PICK_Q6!"=="y" set "GGUF_FILE=Qwen3-4B-Instruct-2507-Q6_K.gguf"
)

if not exist "models\!GGUF_FILE!" (
    echo.
    echo [4/4] Скачиваю модель !GGUF_FILE! с Hugging Face...
    curl.exe -L -f --retry 5 -C - -o "models\!GGUF_FILE!" "https://huggingface.co/unsloth/Qwen3-4B-Instruct-2507-GGUF/resolve/main/!GGUF_FILE!"
) else (
    echo [4/4] Модель models\!GGUF_FILE! уже скачана.
)

rem 6. Создание ярлыка на Рабочем столе
echo.
echo Создаю ярлык "Qwen3-4B Chat" на Рабочем столе...
powershell -NoProfile -Command ^
  "$ws = New-Object -ComObject WScript.Shell; "^
  "$lnk = $ws.CreateShortcut([Environment]::GetFolderPath('Desktop') + '\Qwen3-4B Chat.lnk'); "^
  "$lnk.TargetPath = 'wscript.exe'; "^
  "$lnk.Arguments = '"' + (Get-Location).Path + '\launch_qwen_app.vbs"'; "^
  "$lnk.WorkingDirectory = (Get-Location).Path; "^
  "if (Test-Path 'qwen_app.ico') { $lnk.IconLocation = (Get-Location).Path + '\qwen_app.ico' }; "^
  "$lnk.Save()"

echo.
echo ============================================================
echo   Готово! Запускайте приложение через ярлык на Рабочем столе
echo   или двойным кликом по run-chat-app.bat
echo ============================================================
pause
endlocal
