@echo off
chcp 65001 >nul
setlocal EnableDelayedExpansion

echo ============================================
echo    语音交互AI系统 - 一键部署
echo ============================================
echo.
echo    本脚本将在新电脑上自动完成以下操作:
echo.
echo      [1/3] 配置 Python 后端环境 (setup_api.bat)
echo            - 创建虚拟环境
echo            - 安装 PyTorch
echo            - 安装项目依赖
echo            - 配置 API Key
echo.
echo      [2/3] 配置前端环境
echo            - 检查 Node.js
echo            - 安装前端依赖 (npm install)
echo.
echo      [3/3] 启动系统 (dev.bat)
echo            - 启动后端 API 服务
echo            - 启动前端 Electron 应用
echo.
echo    预计耗时: 5-15 分钟（取决于网络速度）
echo.
echo ============================================
echo.
echo    按任意键开始部署，或关闭窗口取消...
pause >nul

REM 切换到脚本所在目录
cd /d "%~dp0"
echo.
echo [INFO] 工作目录: %CD%
echo.

REM ============================================
REM === Step 1: 后端环境部署 ===
REM ============================================
echo ============================================
echo [1/3] 配置后端环境...
echo ============================================
echo.

if not exist "setup_api.bat" (
    echo [错误] 未找到 setup_api.bat
    echo [提示] 请确保在项目根目录下运行此脚本
    pause
    exit /b 1
)

call setup_api.bat
if errorlevel 1 (
    echo.
    echo [错误] 后端环境配置失败
    echo [提示] 请检查上方错误信息，解决问题后重新运行
    pause
    exit /b 1
)

echo.
echo [OK] 后端环境配置完成
echo.

REM ============================================
REM === Step 2: 前端环境配置 ===
REM ============================================
echo ============================================
echo [2/3] 配置前端环境...
echo ============================================
echo.

REM 检查 Node.js
echo [检查] Node.js 环境...
node --version >nul 2>&1
if errorlevel 1 (
    echo.
    echo [错误] 未找到 Node.js
    echo.
    echo [提示] 请安装 Node.js 18+
    echo        下载地址: https://nodejs.org/
    echo.
    echo        安装完成后，请重新运行此脚本
    echo.
    pause
    exit /b 1
)
for /f "tokens=*" %%i in ('node --version') do echo [OK] Node.js %%i

REM 检查 npm
npm --version >nul 2>&1
if errorlevel 1 (
    echo [错误] 未找到 npm
    pause
    exit /b 1
)
for /f "tokens=*" %%i in ('npm --version') do echo [OK] npm v%%i

REM 进入前端目录
cd /d "%~dp0frontend"
if errorlevel 1 (
    echo [错误] 未找到 frontend 目录
    pause
    exit /b 1
)

REM 安装前端依赖
echo.
echo [前端] 安装依赖 (npm install)...
echo [提示] 这可能需要几分钟，取决于网络速度
echo.

call npm install
if errorlevel 1 (
    echo.
    echo [错误] npm install 失败
    echo.
    echo [提示] 可尝试以下方法:
    echo        1. 使用国内镜像:
    echo           npm config set registry https://registry.npmmirror.com
    echo        2. 清理缓存后重试:
    echo           npm cache clean --force
    echo        3. 删除 node_modules 后重试:
    echo           rmdir /s /q node_modules
    echo.
    pause
    exit /b 1
)

cd /d "%~dp0"

echo.
echo [OK] 前端环境配置完成
echo.

REM ============================================
REM === Step 3: 启动系统 ===
REM ============================================
echo ============================================
echo [3/3] 启动系统...
echo ============================================
echo.
echo    部署完成！正在启动系统...
echo.
echo    - 后端 API: http://localhost:8000
echo    - 前端开发: http://localhost:5173
echo.

call dev.bat

echo.
echo ============================================
echo    系统已关闭
echo ============================================
echo.
echo    如需重新启动，请运行: dev.bat
echo.
pause
