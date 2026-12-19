@echo off
chcp 65001 >nul
setlocal EnableExtensions

title AGY-ZH｜打开热改词典

set "SCRIPT_DIR=%~dp0"
set "TARGET_DIR=%APPDATA%\Antigravity"
set "TARGET=%TARGET_DIR%\agy-zh-overrides.json"

set "BUNDLED_DEFAULT=%SCRIPT_DIR%default_zh_overrides.json"
if not exist "%BUNDLED_DEFAULT%" (
    if exist "%SCRIPT_DIR%..\data\default_zh_overrides.json" (
        set "BUNDLED_DEFAULT=%SCRIPT_DIR%..\data\default_zh_overrides.json"
    )
)

echo ========================================================
echo   AGY-ZH｜用户热重载词典编辑工具
echo ========================================================
echo.

if not exist "%TARGET%" (
    if exist "%BUNDLED_DEFAULT%" (
        if not exist "%TARGET_DIR%" mkdir "%TARGET_DIR%" >nul 2>&1
        copy /y "%BUNDLED_DEFAULT%" "%TARGET%" >nul
        if errorlevel 1 (
            echo [错误] 初始化热改词典失败：%TARGET%
            pause
            exit /b 1
        )
        echo [信息] 已使用默认词典初始化：%TARGET%
    ) else (
        echo [错误] 未找到默认词典模板 default_zh_overrides.json。
        pause
        exit /b 1
    )
) else (
    echo [信息] 打开现有用户词典（不会覆盖你的修改）：%TARGET%
)

echo.
where code >nul 2>&1
if not errorlevel 1 (
    echo [信息] 检测到 VS Code，正在使用 VS Code 打开...
    start "" code "%TARGET%"
) else (
    echo [信息] 未检测到 VS Code，正在使用记事本打开...
    start "" notepad.exe "%TARGET%"
)

echo.
echo 修改保存后，在 Antigravity 窗口按 Ctrl + R 即可热更新生效，无需重新打包！
echo.
timeout /t 4 >nul
exit /b 0
