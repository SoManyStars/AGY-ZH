@echo off
chcp 65001 >nul
setlocal EnableExtensions EnableDelayedExpansion

title AGY-ZH｜Antigravity 英文原版恢复工具

if defined AGY_INSTALL_DIR (
    set "AGY_DIR=%AGY_INSTALL_DIR%"
) else (
    set "AGY_DIR=%LOCALAPPDATA%\Programs\antigravity"
)

set "TARGET_ASAR=%AGY_DIR%\resources\app.asar"
set "BACKUP_ASAR=%AGY_DIR%\resources\app.asar.bak"
set "BACKUP_VER_FILE=%AGY_DIR%\resources\app.asar.bak.version"
set "AGY_EXE=%AGY_DIR%\Antigravity.exe"

echo ========================================================
echo   AGY-ZH｜Antigravity 英文原版一键恢复工具
echo ========================================================
echo.

echo [1/4] 检查备份文件...
if not exist "%BACKUP_ASAR%" (
    echo [错误] 未找到原版备份文件：
    echo        %BACKUP_ASAR%
    echo        无法自动恢复。如未曾应用过汉化补丁，当前可能已是原版；
    echo        否则请重新运行 Antigravity 安装程序修复。
    goto :fail
)

set "BAK_VER=unknown"
if exist "%BACKUP_VER_FILE%" (
    for /f "usebackq tokens=1" %%V in ("%BACKUP_VER_FILE%") do (
        if not "%%~V"=="" set "BAK_VER=%%~V"
    )
)
echo       安装目录：%AGY_DIR%
echo       备份文件：%BACKUP_ASAR%（记录版本：!BAK_VER!）
echo.

echo [2/4] 正在停止运行中的 Antigravity 与语言服务进程...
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

if not exist "%TARGET_ASAR%" goto :skip_unlock
echo       等待 app.asar 文件解除占用（最多 10 秒）...
set "AGY_LOCK_TARGET=%TARGET_ASAR%"
powershell -NoProfile -ExecutionPolicy Bypass -Command "$p = $env:AGY_LOCK_TARGET; $ok = $false; for ($i = 0; $i -lt 20; $i++) { try { $fs = [System.IO.File]::Open($p, [System.IO.FileMode]::Open, [System.IO.FileAccess]::ReadWrite, [System.IO.FileShare]::None); $fs.Close(); $ok = $true; break } catch { Start-Sleep -Milliseconds 500 } }; if (-not $ok) { exit 1 }"
if errorlevel 1 (
    echo [错误] 等待超时：app.asar 仍被其他进程占用。
    echo        请手动完全退出 Antigravity 托盘图标后重新运行本脚本。
    goto :fail
)
echo       文件已解除占用。
:skip_unlock
echo.

echo [3/4] 正在恢复原版 app.asar 并校验完整性...
copy /y "%BACKUP_ASAR%" "%TARGET_ASAR%" >nul
if errorlevel 1 (
    echo [错误] 恢复 app.asar 失败，请检查文件权限或关闭占用进程。
    goto :fail
)

fc /b "%BACKUP_ASAR%" "%TARGET_ASAR%" >nul 2>&1
if errorlevel 1 (
    echo [错误] 恢复后的 app.asar 二进制校验不一致，请重试。
    goto :fail
)
echo       恢复成功，二进制校验 100%% 一致（保留 app.asar.bak 备份文件）。
echo.

echo [4/4] 正在重新启动 Antigravity...
if exist "%AGY_EXE%" (
    start "" "%AGY_EXE%"
    echo       已启动：%AGY_EXE%
) else (
    echo       [提示] 未找到启动程序 %AGY_EXE%，请手动启动 Antigravity。
)

echo.
echo ========================================================
echo   已成功恢复 Antigravity 英文原版！
echo ========================================================
echo.
timeout /t 3 >nul
exit /b 0

:fail
echo.
echo ========================================================
echo   恢复未完成，请根据上方提示排查后重试。
echo ========================================================
echo.
pause
exit /b 1
