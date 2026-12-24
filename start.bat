@echo off
chcp 65001 >nul
setlocal
set "APP_DIR=%~dp0"
if "%APP_DIR:~-1%"=="\" set "APP_DIR=%APP_DIR:~0,-1%"
pushd "%APP_DIR%"
if errorlevel 1 (
    echo [错误] 无法进入项目目录："%APP_DIR%"
    pause
    exit /b 1
)
title SGS Lab Hub 一体化工作台

echo ==========================================================
echo     SGS Lab Hub 轻工产品实验室一体化工作台  一键启动
echo ==========================================================
echo.

rem ---------- 1. 查找 Python ----------
set "PY="
py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul
if not errorlevel 1 set "PY=py -3"
if defined PY goto have_python
python -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul
if not errorlevel 1 set "PY=python"
if defined PY goto have_python
goto no_python

:have_python
echo [1/3] 已找到 Python
if exist "venv\Scripts\python.exe" goto have_venv
echo       首次运行：正在创建独立运行环境 venv，约需 10-30 秒……
%PY% -m venv "venv"
if errorlevel 1 goto venv_fail

:have_venv
set "VPY=%APP_DIR%\venv\Scripts\python.exe"

rem ---------- 2. 安装依赖：requirements.txt 有变化时才重新安装 ----------
fc /b "requirements.txt" "venv\.installed_requirements" >nul 2>nul
if not errorlevel 1 goto deps_ok
echo [2/3] 正在安装依赖库，首次约需 1-5 分钟，请耐心等待……
"%VPY%" -m pip install --disable-pip-version-check -q -r "requirements.txt" -i https://pypi.tuna.tsinghua.edu.cn/simple
if not errorlevel 1 goto deps_installed
echo       国内镜像安装失败，正在改用官方源重试……
"%VPY%" -m pip install --disable-pip-version-check -q -r "requirements.txt"
if errorlevel 1 goto pip_fail
:deps_installed
copy /y "requirements.txt" "venv\.installed_requirements" >nul
:deps_ok
echo [2/3] 依赖库已就绪

rem ---------- 3. 启动服务 ----------
netstat -ano | findstr /r /c:"127.0.0.1:8000 .*LISTENING" >nul
if errorlevel 1 goto start_server
echo.
echo [提示] 端口 8000 已被占用，工作台可能已经在运行，正在直接打开浏览器……
start "" "http://127.0.0.1:8000"
popd
pause
exit /b 0

:start_server
echo [3/3] 正在启动工作台，浏览器将自动打开 http://127.0.0.1:8000
echo.
echo       *** 使用期间请不要关闭本窗口；关闭本窗口即退出工作台 ***
echo.
set "OPEN_BROWSER=http://127.0.0.1:8000"
"%VPY%" -m uvicorn app_main:app --host 127.0.0.1 --port 8000 --timeout-keep-alive 600 --log-level warning
set "RC=%ERRORLEVEL%"
popd
echo.
echo [提示] 工作台已停止运行。如果上方有红色报错信息，请截图发给技术支持。
pause
exit /b %RC%

:no_python
echo [错误] 未检测到 Python 3.10 或更高版本。
echo   请前往 https://www.python.org/downloads/ 安装并勾选 "Add python.exe to PATH"。
popd
pause
exit /b 1

:venv_fail
echo [错误] 创建运行环境 venv 失败。
echo   请检查目录写入权限或重新安装 Python 后重试。
popd
pause
exit /b 1

:pip_fail
echo [错误] 依赖库安装失败。
echo   请检查网络连接或代理配置后重新双击 start.bat。
popd
pause
exit /b 1
