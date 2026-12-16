@echo off
chcp 65001 >nul
setlocal EnableDelayedExpansion

set "PY_BIN="
for %%P in (
    "D:\Program Files (x86)\ISRPA\Python\pythons.exe"
    "C:\Program Files (x86)\ISRPA\Python\pythons.exe"
    "D:\Program Files\ISRPA\Python\pythons.exe"
    "C:\Program Files\ISRPA\Python\pythons.exe"
    "D:\ISRPA\Python\pythons.exe"
    "C:\ISRPA\Python\pythons.exe"
) do (
    if exist %%P (
        set "PY_BIN=%%~P"
        goto :found_py
    )
)

where python >nul 2>nul
if %ERRORLEVEL%==0 (
    set "PY_BIN=python"
    goto :found_py
)

echo [ERROR] 未找到 ISRPA\Python\pythons.exe 或系统 Python，请确认客户机已安装艺赛旗客户端。
pause
exit /b 1

:found_py
echo [DCM Client Agent] 使用解释器: "%PY_BIN%"
if not "%DCM_AGENT_TOKEN%"=="" (
    "%PY_BIN%" -u "%~dp0dcm_client_agent.py" --token "%DCM_AGENT_TOKEN%" %*
) else (
    "%PY_BIN%" -u "%~dp0dcm_client_agent.py" %*
)
pause
