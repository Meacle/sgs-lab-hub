@echo off
chcp 65001 >nul
setlocal EnableDelayedExpansion
set "APP_DIR=%~dp0"
if "%APP_DIR:~-1%"=="\" set "APP_DIR=%APP_DIR:~0,-1%"
pushd "%APP_DIR%"
if errorlevel 1 (
    echo [错误] 无法进入项目目录："%APP_DIR%"
    pause
    exit /b 1
)
title SGS Lab Hub - 热更新重启助手

echo ==========================================================
echo     正在完成热更新并重启 SGS Lab Hub (端口 8000)
echo ==========================================================
echo.

rem 1. 结束旧服务进程（支持传入 PID 与端口兜底）
set "OLD_PID=%~1"
timeout /t 2 /nobreak >nul
if not "%OLD_PID%"=="" (
    taskkill /PID "%OLD_PID%" /F >nul 2>nul
)

for /f "tokens=5" %%a in ('netstat -ano ^| findstr /r /c:"127.0.0.1:8000 .*LISTENING"') do (
    if not "%%a"=="0" (
        echo [1/3] 正在结束旧服务进程 PID=%%a ...
        taskkill /PID "%%a" /F >nul 2>nul
    )
)
timeout /t 1 /nobreak >nul

rem 2. 同步依赖（如 requirements.txt 发生变化）
set "VPY=%APP_DIR%\venv\Scripts\python.exe"
if exist "%VPY%" (
    fc /b "%APP_DIR%\requirements.txt" "%APP_DIR%\venv\.installed_requirements" >nul 2>nul
    if errorlevel 1 (
        echo [2/3] 检测到依赖变化，正在同步安装 requirements.txt ...
        "%VPY%" -m pip install --disable-pip-version-check -q -r "%APP_DIR%\requirements.txt" -i https://pypi.tuna.tsinghua.edu.cn/simple
        if errorlevel 1 (
            "%VPY%" -m pip install --disable-pip-version-check -q -r "%APP_DIR%\requirements.txt"
        )
        copy /y "%APP_DIR%\requirements.txt" "%APP_DIR%\venv\.installed_requirements" >nul 2>nul
    ) else (
        echo [2/3] 依赖无需变更，跳过安装
    )
) else (
    echo [提示] 未找到 venv，将调用 start.bat 初始化环境
    start "" "%APP_DIR%\start.bat"
    popd
    exit /b 0
)

rem 3. 重新启动 8000 端口服务
echo [3/3] 正在启动新版本服务 http://127.0.0.1:8000 ...
echo       *** 使用期间请不要关闭本窗口；关闭本窗口即退出工作台 ***
echo.
"%VPY%" -m uvicorn app_main:app --host 127.0.0.1 --port 8000 --timeout-keep-alive 600 --log-level warning
set "RC=%ERRORLEVEL%"
popd
pause
exit /b %RC%
