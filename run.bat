@echo off
chcp 65001 >nul
setlocal

:: ============================================================
::  语音交互大模型 - 一键启动
::  双击即可运行，自动激活环境
:: ============================================================

title 语音交互大模型 - 小千

:: 切换到脚本所在目录
cd /d "%~dp0"

:: 尝试激活 conda 环境
call conda activate chatAudio >nul 2>&1
if %errorlevel% equ 0 (
    echo [环境] conda chatAudio 已激活
    goto :run
)

:: conda 失败，尝试 venv
if exist "%~dp0venv\Scripts\activate.bat" (
    call "%~dp0venv\Scripts\activate.bat"
    echo [环境] venv 已激活
    goto :run
)

:: 都没有，直接用系统 Python
echo [环境] 未检测到虚拟环境，使用系统 Python
echo [提示] 如未部署，请先运行 setup_api.bat

:run
echo.
echo ============================================================
echo   正在启动语音交互系统...
echo   按 Ctrl+C 可停止
echo ============================================================
echo.

python backend\api_server.py

if %errorlevel% neq 0 (
    echo.
    echo [错误] 程序异常退出，错误码: %errorlevel%
    echo [提示] 常见问题：
    echo   - API Key 未配置 → 编辑 .env 文件
    echo   - 依赖缺失 → 运行 setup_api.bat
    echo   - 麦克风未连接 → 检查音频设备
)

echo.
pause
