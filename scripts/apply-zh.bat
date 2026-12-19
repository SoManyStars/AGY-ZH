@echo off
chcp 65001 >nul
setlocal EnableExtensions EnableDelayedExpansion

title AGY-ZH｜Antigravity 中文汉化补丁 - 动态构建与应用

set "SILENT_LAUNCH=0"
for %%A in (%*) do (
    if /I "%%~A"=="--silent-launch" set "SILENT_LAUNCH=1"
)

set "SCRIPT_DIR=%~dp0"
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

set "DEFAULT_OVERRIDES=%SCRIPT_DIR%default_zh_overrides.json"
if not exist "%DEFAULT_OVERRIDES%" (
    if exist "%SCRIPT_DIR%..\data\default_zh_overrides.json" (
        set "DEFAULT_OVERRIDES=%SCRIPT_DIR%..\data\default_zh_overrides.json"
    )
)

set "BUILD_DIR=%TEMP%\agy-zh-build"
set "PATCH_ASAR=%BUILD_DIR%\app.asar.zh"
set "USER_OVERRIDES_DIR=%APPDATA%\Antigravity"
set "USER_OVERRIDES=%USER_OVERRIDES_DIR%\agy-zh-overrides.json"

if defined AGY_INSTALL_DIR (
    set "AGY_DIR=%AGY_INSTALL_DIR%"
) else (
    set "AGY_DIR=%LOCALAPPDATA%\Programs\antigravity"
)

set "TARGET_ASAR=%AGY_DIR%\resources\app.asar"
set "BACKUP_ASAR=%AGY_DIR%\resources\app.asar.bak"
set "BACKUP_VER_FILE=%AGY_DIR%\resources\app.asar.bak.version"
set "VERSION_FILE=%AGY_DIR%\version"
set "AGY_EXE=%AGY_DIR%\Antigravity.exe"

echo ========================================================
echo   AGY-ZH｜Antigravity 上下文精修汉化工具
echo ========================================================
echo.

echo [1/6] 检查运行环境与安装路径...
if not defined PATCH_MODE (
    echo [错误] 未找到 patch_agy.exe 或 src\patch_agy.py。
    echo        请确认发行包或仓库文件完整。
    goto :fail
)

if /I "!PATCH_MODE!"=="py" (
    where python >nul 2>&1
    if errorlevel 1 (
        echo [错误] 当前为源码模式，但未在 PATH 中找到 python，请先安装 Python 3 或使用独立 EXE 发行版。
        goto :fail
    )
)

if not exist "%TARGET_ASAR%" (
    echo [错误] 未找到 Antigravity 程序文件：
    echo        %TARGET_ASAR%
    echo        请确认 Antigravity 已正确安装，或设置环境变量 AGY_INSTALL_DIR 指向安装目录。
    goto :fail
)

if not exist "%BUILD_DIR%" mkdir "%BUILD_DIR%" >nul 2>&1

set "CUR_VER=unknown"
if exist "%VERSION_FILE%" (
    for /f "usebackq tokens=1" %%V in ("%VERSION_FILE%") do (
        if not "%%~V"=="" set "CUR_VER=%%~V"
    )
)
echo       安装目录：%AGY_DIR%
echo       当前版本：!CUR_VER!
if /I "!PATCH_MODE!"=="exe" (
    echo       补丁引擎：%PATCH_EXE%（独立免 Python 模式）
) else (
    echo       补丁引擎：python "%PATCH_SCRIPT%"（源码模式）
)
echo.

echo [2/6] 检测当前 app.asar 状态并选择构建源...
set "PATCH_SOURCE=%TARGET_ASAR%"
set "NEED_BACKUP=0"
if /I "!PATCH_MODE!"=="exe" (
    "%PATCH_EXE%" --check-patched --source "%TARGET_ASAR%"
) else (
    python "%PATCH_SCRIPT%" --check-patched --source "%TARGET_ASAR%"
)
set "CHECK_RC=!errorlevel!"

if "!CHECK_RC!"=="0" (
    echo       当前 app.asar 已是最新汉化版，保留原有 app.asar.bak 备份。
    set "BAK_VER=unknown"
    if exist "%BACKUP_VER_FILE%" (
        for /f "usebackq tokens=1" %%V in ("%BACKUP_VER_FILE%") do (
            if not "%%~V"=="" set "BAK_VER=%%~V"
        )
    )
    if exist "%BACKUP_ASAR%" (
        if /I "!BAK_VER!"=="!CUR_VER!" (
            set "PATCH_SOURCE=%BACKUP_ASAR%"
            echo       使用同版本原版备份作为构建源：!PATCH_SOURCE!
        ) else (
            echo       [提示] 备份版本（!BAK_VER!）与当前版本（!CUR_VER!）不一致，回退使用当前 app.asar。
            set "PATCH_SOURCE=%TARGET_ASAR%"
        )
    ) else (
        echo       [提示] 未找到 app.asar.bak，回退使用当前 app.asar。
        set "PATCH_SOURCE=%TARGET_ASAR%"
    )
) else if "!CHECK_RC!"=="2" (
    echo       检测到原版或已自动更新的 app.asar，将创建/刷新原版备份并重新构建补丁。
    set "PATCH_SOURCE=%TARGET_ASAR%"
    set "NEED_BACKUP=1"
) else (
    echo [错误] 检查 app.asar 失败（退出码：!CHECK_RC!）。
    goto :fail
)
echo.

echo [3/6] 正在动态构建并校验 app.asar.zh（此时不会关闭 Antigravity）...
if /I "!PATCH_MODE!"=="exe" (
    "%PATCH_EXE%" --source "!PATCH_SOURCE!" --output "%PATCH_ASAR%"
) else (
    python "%PATCH_SCRIPT%" --source "!PATCH_SOURCE!" --output "%PATCH_ASAR%"
)
if errorlevel 1 (
    echo [错误] 动态构建 app.asar.zh 失败，未修改任何安装文件。
    goto :fail
)
echo       构建与 SHA256/锚点校验通过：%PATCH_ASAR%
echo.

echo [4/6] 正在停止运行中的 Antigravity 与语言服务进程...
tasklist /FI "IMAGENAME eq Antigravity.exe" 2>nul | find /I "Antigravity.exe" >nul
if not errorlevel 1 (
    echo       检测到 Antigravity.exe 正在运行，尝试正常关闭...
    taskkill /IM Antigravity.exe >nul 2>&1
    timeout /t 1 /nobreak >nul
    taskkill /IM Antigravity.exe /F /T >nul 2>&1
)

tasklist /FI "IMAGENAME eq language_server.exe" 2>nul | find /I "language_server.exe" >nul
if not errorlevel 1 (
    echo       检测到 language_server.exe 正在运行，正在停止...
    taskkill /IM language_server.exe /F >nul 2>&1
)

echo       等待 app.asar 文件解除占用（最多 10 秒）...
set "AGY_LOCK_TARGET=%TARGET_ASAR%"
powershell -NoProfile -ExecutionPolicy Bypass -Command "$p = $env:AGY_LOCK_TARGET; $ok = $false; for ($i = 0; $i -lt 20; $i++) { try { $fs = [System.IO.File]::Open($p, [System.IO.FileMode]::Open, [System.IO.FileAccess]::ReadWrite, [System.IO.FileShare]::None); $fs.Close(); $ok = $true; break } catch { Start-Sleep -Milliseconds 500 } }; if (-not $ok) { exit 1 }"
if errorlevel 1 (
    echo [错误] 等待超时：app.asar 仍被其他进程占用。
    echo        请手动完全退出 Antigravity 托盘图标后重新运行本脚本。
    goto :fail
)
echo       文件已解除占用。
echo.

echo [5/6] 备份原版、初始化热重载词典并写入汉化补丁...
if "!NEED_BACKUP!"=="1" (
    copy /y "%TARGET_ASAR%" "%BACKUP_ASAR%" >nul
    if errorlevel 1 (
        echo [错误] 备份原版 app.asar 失败。
        goto :fail
    )
    fc /b "%TARGET_ASAR%" "%BACKUP_ASAR%" >nul 2>&1
    if errorlevel 1 (
        echo [错误] 原版备份文件校验不一致，已中止操作。
        goto :fail
    )
    >"%BACKUP_VER_FILE%" echo !CUR_VER!
    echo       已备份原版文件至：%BACKUP_ASAR%（版本：!CUR_VER!）
) else (
    echo       跳过备份（保留已有原版 app.asar.bak）。
)

if not exist "%USER_OVERRIDES%" (
    if exist "%DEFAULT_OVERRIDES%" (
        if not exist "%USER_OVERRIDES_DIR%" mkdir "%USER_OVERRIDES_DIR%" >nul 2>&1
        copy /y "%DEFAULT_OVERRIDES%" "%USER_OVERRIDES%" >nul
        if not errorlevel 1 (
            echo       已初始化用户热重载词典：%USER_OVERRIDES%
        ) else (
            echo       [提示] 初始化用户热重载词典失败，不影响内置默认词典。
        )
    )
) else (
    echo       保留已有用户热重载词典：%USER_OVERRIDES%
)

copy /y "%PATCH_ASAR%" "%TARGET_ASAR%" >nul
if errorlevel 1 (
    echo [错误] 复制 app.asar.zh 到目标路径失败。
    goto :fail
)

fc /b "%PATCH_ASAR%" "%TARGET_ASAR%" >nul 2>&1
if errorlevel 1 (
    echo [错误] 写入后的 app.asar 二进制校验失败，请运行 restore-en.bat 恢复。
    goto :fail
)
del /q "%PATCH_ASAR%" >nul 2>&1
echo       写入成功，二进制校验 100%% 一致，已清理临时构建文件。
echo.

echo [6/6] 正在重新启动 Antigravity...
if exist "%AGY_EXE%" (
    start "" "%AGY_EXE%"
    echo       已启动：%AGY_EXE%
) else (
    echo       [提示] 未找到启动程序 %AGY_EXE%，请手动启动 Antigravity。
)

if "!SILENT_LAUNCH!"=="1" exit /b 0

echo.
echo ========================================================
echo   汉化补丁应用成功！
echo   如需恢复英文原版，请双击运行 restore-en.bat。
echo   自定义词条（按 Ctrl + R 即可热更新生效，无需重启）：
echo     %USER_OVERRIDES%
echo   快捷编辑：双击运行 打开热改词典.bat
echo   临时关闭前端汉化可在开发者工具执行：
echo     localStorage.setItem('agy_zh_disabled', '1')
echo ========================================================
echo.
timeout /t 3 >nul
exit /b 0

:fail
if exist "%PATCH_ASAR%" del /q "%PATCH_ASAR%" >nul 2>&1
echo.
echo ========================================================
echo   操作未完成，请根据上方提示排查后重试。
echo ========================================================
echo.
pause
exit /b 1
