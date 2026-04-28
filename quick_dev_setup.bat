@echo off
chcp 65001 >nul
setlocal EnableDelayedExpansion

echo ============================================
echo    语音交互AI系统 - 开发环境快速配置
echo ============================================
echo.
echo    本脚本用于新开发机上快速完成前端安装和启动
echo    前提：已运行 setup_api.bat 完成后端环境部署
echo.

REM 切换到脚本所在目录
cd /d "%~dp0"
echo [INFO] 工作目录: %CD%
echo.

REM ============================================
REM === 步骤 1: 检查 Node.js ===
REM ============================================
echo [检查] Node.js 环境...
node --version >nul 2>&1
if errorlevel 1 (
    echo [错误] 未找到 Node.js，请先安装 Node.js 18+
    echo        下载地址: https://nodejs.org/
    echo.
    pause
    exit /b 1
)
for /f "tokens=*" %%i in ('node --version') do echo [OK] Node.js %%i

REM ============================================
REM === 步骤 2: 检查 Python 环境 ===
REM ============================================
echo [检查] Python 环境...
python --version >nul 2>&1
if errorlevel 1 (
    echo [错误] 未找到 Python
    echo [提示] 请先运行 setup_api.bat 部署后端环境
    echo.
    pause
    exit /b 1
)
for /f "tokens=*" %%i in ('python --version') do echo [OK] %%i

REM ============================================
REM === 步骤 3: 检查 .env 配置 ===
REM ============================================
echo [检查] .env 配置文件...
if not exist ".env" (
    echo [警告] .env 文件不存在
    if exist ".env.example" (
        echo [提示] 正在从 .env.example 创建 .env...
        copy ".env.example" ".env" >nul
        echo [提示] 已创建 .env 文件，请编辑填入你的 API Key
        echo.
        echo        按任意键打开 .env 文件进行编辑...
        pause >nul
        notepad ".env"
        echo.
        echo [提示] 编辑完成后，按任意键继续...
        pause >nul
    ) else (
        echo [错误] 未找到 .env.example 模板文件
        echo [提示] 请手动创建 .env 文件并配置 API Key
        pause
        exit /b 1
    )
) else (
    echo [OK] .env 配置文件存在
)

REM ============================================
REM === 步骤 4: 安装前端依赖 ===
REM ============================================
echo.
echo ============================================
echo [1/2] 安装前端依赖...
echo ============================================

cd /d "%~dp0frontend"
if errorlevel 1 (
    echo [错误] 未找到 frontend 目录
    pause
    exit /b 1
)

if not exist "node_modules" (
    echo [前端] 首次安装，正在执行 npm install...
    echo [提示] 这可能需要几分钟，取决于网络速度
    echo.
    call npm install
    if errorlevel 1 (
        echo.
        echo [错误] npm install 失败
        echo [提示] 可尝试使用国内镜像:
        echo        npm config set registry https://registry.npmmirror.com
        echo        然后重新运行此脚本
        pause
        exit /b 1
    )
    echo.
    echo [OK] 前端依赖安装完成
) else (
    echo [跳过] node_modules 已存在，无需重新安装
)

cd /d "%~dp0"

REM ============================================
REM === 步骤 5: 启动开发模式 ===
REM ============================================
echo.
echo ============================================
echo [2/2] 启动开发模式...
echo ============================================
echo.
echo    开发环境配置完成，正在启动系统...
echo.
call dev.bat
