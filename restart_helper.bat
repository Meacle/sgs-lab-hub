@echo off
chcp 65001 >nul
setlocal EnableDelayedExpansion
set "OLD_PID=%~1"
set "STAGING_DIR=%~2"
set "ARG_APP_DIR=%~3"
if not "%ARG_APP_DIR%"=="" (
    set "APP_DIR=%ARG_APP_DIR%"
) else (
    set "APP_DIR=%~dp0"
)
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

rem 1. 结束旧服务进程并循环等待退出，确保 SQLite 数据库文件锁彻底释放
timeout /t 2 /nobreak >nul
if not "%OLD_PID%"=="" (
    taskkill /PID "%OLD_PID%" /F >nul 2>nul
)

for /f "tokens=5" %%a in ('netstat -ano ^| findstr /r /c:"127.0.0.1:8000 .*LISTENING"') do (
    if not "%%a"=="0" (
        echo [1/4] 正在结束旧服务进程 PID=%%a ...
        taskkill /PID "%%a" /F >nul 2>nul
    )
)

rem 最多等待 15 秒确认旧 PID 退出且 8000 端口完全释放
set /a WAIT_COUNT=0
:WAIT_LOOP
set "STILL_BUSY=0"
if not "%OLD_PID%"=="" (
    tasklist /FI "PID eq %OLD_PID%" 2>nul | findstr /r /c:" %OLD_PID% " >nul 2>nul
    if not errorlevel 1 set "STILL_BUSY=1"
)
netstat -ano | findstr /r /c:"127.0.0.1:8000 .*LISTENING" >nul 2>nul
if not errorlevel 1 set "STILL_BUSY=1"
if "%STILL_BUSY%"=="1" (
    set /a WAIT_COUNT+=1
    if !WAIT_COUNT! LSS 15 (
        timeout /t 1 /nobreak >nul
        goto WAIT_LOOP
    )
)
echo [1/4] 旧进程已退出，端口与数据库文件锁已释放。

rem 2. 若存在暂存更新目录，则安全覆盖（强制排除 data、venv、update_config.json 等）
if not "%STAGING_DIR%"=="" (
    if exist "%STAGING_DIR%" (
        echo [2/4] 正在安全覆盖程序文件（严格保护 data\、venv\、update_config.json）...
        robocopy "%STAGING_DIR%" "%APP_DIR%" /E /R:3 /W:1 /NFL /NDL /NJH /NJS /NP /XD "data" "venv" ".venv" ".git" "__pycache__" "_pre_restore_bak" "_update_staging" /XF "update_config.json" >nul
        set "ROBO_RC=!ERRORLEVEL!"
        if !ROBO_RC! GEQ 8 (
            echo [错误] 文件覆盖失败（robocopy 错误码 !ROBO_RC!），已保留原有数据目录。
            pause
            popd
            exit /b 1
        )
        rmdir /s /q "%STAGING_DIR%" >nul 2>nul
        echo [2/4] 文件覆盖完成，暂存目录已清理。
    ) else (
        echo [2/4] 未检测到暂存目录，跳过复制覆盖。
    )
) else (
    echo [2/4] 无需暂存覆盖，继续启动。
)

rem 3. 同步依赖（如 requirements.txt 发生变化）
set "VPY=%APP_DIR%\venv\Scripts\python.exe"
if exist "%VPY%" (
    fc /b "%APP_DIR%\requirements.txt" "%APP_DIR%\venv\.installed_requirements" >nul 2>nul
    if errorlevel 1 (
        echo [3/4] 检测到依赖变化，正在同步安装 requirements.txt ...
        "%VPY%" -m pip install --disable-pip-version-check -q -r "%APP_DIR%\requirements.txt" -i https://pypi.tuna.tsinghua.edu.cn/simple
        if errorlevel 1 (
            "%VPY%" -m pip install --disable-pip-version-check -q -r "%APP_DIR%\requirements.txt"
        )
        copy /y "%APP_DIR%\requirements.txt" "%APP_DIR%\venv\.installed_requirements" >nul 2>nul
    ) else (
        echo [3/4] 依赖无需变更，跳过安装
    )
) else (
    echo [提示] 未找到 venv，将调用 start.bat 初始化环境
    start "" "%APP_DIR%\start.bat"
    popd
    exit /b 0
)

rem 4. 重新启动 8000 端口服务
echo [4/4] 正在启动新版本服务 http://127.0.0.1:8000 ...
echo       *** 使用期间请不要关闭本窗口；关闭本窗口即退出工作台 ***
echo.
"%VPY%" -m uvicorn app_main:app --host 127.0.0.1 --port 8000 --timeout-keep-alive 600 --log-level warning
set "RC=%ERRORLEVEL%"
popd
pause
exit /b %RC%
