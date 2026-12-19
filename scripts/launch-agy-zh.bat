@echo off
chcp 65001 >nul
setlocal EnableExtensions EnableDelayedExpansion

set "SCRIPT_DIR=%~dp0"
set "APPLY_BAT=%SCRIPT_DIR%apply-zh.bat"
set "PATCH_MODE="
set "PATCH_EXE=%SCRIPT_DIR%patch_agy.exe"
set "PATCH_SCRIPT="

if exist "%PATCH_EXE%" (
    set "PATCH_MODE=exe"
) else if exist "%SCRIPT_DIR%..\src\patch_agy.py" (
    set "PATCH_MODE=py"
    set "PATCH_SCRIPT=%SCRIPT_DIR%..\src\patch_agy.py"
) else if exist "%SCRIPT_DIR%src\patch_agy.py" (
    set "PATCH_MODE=py"
    set "PATCH_SCRIPT=%SCRIPT_DIR%src\patch_agy.py"
)

if defined AGY_INSTALL_DIR (
    set "AGY_DIR=%AGY_INSTALL_DIR%"
) else (
    set "AGY_DIR=%LOCALAPPDATA%\Programs\antigravity"
)

set "TARGET_ASAR=%AGY_DIR%\resources\app.asar"
set "AGY_EXE=%AGY_DIR%\Antigravity.exe"

if not exist "%TARGET_ASAR%" (
    echo [错误] 未找到 Antigravity 程序文件：%TARGET_ASAR%
    echo        请确认 Antigravity 已正确安装，或设置环境变量 AGY_INSTALL_DIR。
    pause
    exit /b 1
)

if not defined PATCH_MODE (
    echo [警告] 未找到 patch_agy.exe 或 src\patch_agy.py，将直接启动 Antigravity。
    if exist "%AGY_EXE%" (
        start "" "%AGY_EXE%"
        exit /b 0
    )
    pause
    exit /b 1
)

if /I "!PATCH_MODE!"=="exe" (
    "%PATCH_EXE%" --check-patched --source "%TARGET_ASAR%" >nul 2>&1
) else (
    python "%PATCH_SCRIPT%" --check-patched --source "%TARGET_ASAR%" >nul 2>&1
)
set "RC=!errorlevel!"

if "!RC!"=="0" (
    if exist "%AGY_EXE%" (
        start "" "%AGY_EXE%"
        exit /b 0
    )
    echo [错误] 未找到启动程序：%AGY_EXE%
    pause
    exit /b 1
)

if "!RC!"=="2" (
    echo [提示] 检测到 Antigravity 尚未汉化或已自动更新，正在自动重新汉化并启动...
    call "%APPLY_BAT%" --silent-launch
    exit /b !errorlevel!
)

echo [警告] 汉化状态检查失败（退出码：!RC!），将尝试直接启动原版 Antigravity。
if exist "%AGY_EXE%" (
    start "" "%AGY_EXE%"
    timeout /t 3 >nul
    exit /b 0
)
pause
exit /b 1
