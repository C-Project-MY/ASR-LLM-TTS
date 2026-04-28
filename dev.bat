@echo off
chcp 65001 >nul
setlocal EnableDelayedExpansion

echo ============================================
echo    语音交互AI系统 - 开发模式启动
echo ============================================
echo.

REM 切换到脚本所在目录
cd /d "%~dp0"
echo [INFO] 工作目录: %CD%
echo.

REM ============================================
REM === 检查环境 ===
REM ============================================
echo [检查] 验证开发环境...

REM 检查 Python
python --version >nul 2>&1
if errorlevel 1 (
    echo [错误] 未找到 Python
    pause
    exit /b 1
)
for /f "tokens=*" %%i in ('python --version') do echo [OK] %%i

REM 检查 Node.js
node --version >nul 2>&1
if errorlevel 1 (
    echo [错误] 未找到 Node.js
    pause
    exit /b 1
)
for /f "tokens=*" %%i in ('node --version') do echo [OK] Node.js %%i

REM 检查后端入口
if not exist "backend\api_server.py" (
    echo [错误] 未找到 backend\api_server.py
    pause
    exit /b 1
)
echo [OK] backend\\api_server.py 存在

REM 检查 .env 文件
if not exist ".env" (
    echo [警告] 未找到 .env 文件，将使用 .env.example 作为模板
    if exist ".env.example" (
        copy ".env.example" ".env" >nul
        echo [INFO] 已从 .env.example 创建 .env，请编辑配置 API Key
    ) else (
        echo [错误] 未找到 .env 和 .env.example 文件
        pause
        exit /b 1
    )
)
echo [OK] .env 配置文件存在

echo.
echo ============================================
echo    启动服务
echo ============================================
echo.

REM ============================================
REM === Step 1: 启动 Python 后端 ===
REM ============================================
echo [1/2] 启动 Python 后端...

REM 在新窗口中启动后端
start "语音AI - Python Backend (端口 8000)" cmd /c "cd /d %~dp0 && title Python Backend - 语音交互AI系统 && color 0A && echo ============================================ && echo    Python 后端服务 && echo ============================================ && echo. && python backend\api_server.py && echo. && echo [INFO] 后端已停止 && pause"

echo [1/2] 后端已在新窗口中启动
echo       API 地址: http://localhost:8000
echo       健康检查: http://localhost:8000/api/status
echo.

REM ============================================
REM === 等待后端启动 ===
REM ============================================
echo [等待] 等待后端服务就绪...
set RETRY_COUNT=0
set MAX_RETRY=30

:check_backend
set /a RETRY_COUNT+=1
if %RETRY_COUNT% gtr %MAX_RETRY% (
    echo [警告] 后端启动超时，但仍继续启动前端
    echo        请检查后端窗口的错误信息
    goto start_frontend
)

REM 使用 curl 检查后端健康状态（如果有 curl）
curl -s -o nul -w "" http://localhost:8000/api/status >nul 2>&1
if %errorlevel% equ 0 (
    echo [OK] 后端服务已就绪 (等待了 %RETRY_COUNT% 秒)
    goto start_frontend
)

REM 如果没有 curl，使用 PowerShell 检查
powershell -Command "try { $r = Invoke-WebRequest -Uri 'http://localhost:8000/api/status' -TimeoutSec 1 -UseBasicParsing; exit 0 } catch { exit 1 }" >nul 2>&1
if %errorlevel% equ 0 (
    echo [OK] 后端服务已就绪 (等待了 %RETRY_COUNT% 秒)
    goto start_frontend
)

echo [等待] 后端启动中... (%RETRY_COUNT%/%MAX_RETRY%)
timeout /t 1 /nobreak >nul
goto check_backend

:start_frontend
echo.

REM ============================================
REM === Step 2: 启动前端开发服务器 ===
REM ============================================
echo [2/2] 启动前端开发服务器 (Electron + Vite)...

cd /d "%~dp0\frontend"
if errorlevel 1 (
    echo [错误] 未找到 frontend 目录
    pause
    exit /b 1
)

REM 检查 node_modules
if not exist "node_modules" (
    echo [INFO] 首次运行，安装依赖...
    call npm install
    if errorlevel 1 (
        echo [错误] npm install 失败
        pause
        exit /b 1
    )
)

echo [2/2] 启动 Vite + Electron 开发服务器...
echo       前端地址: http://localhost:5173
echo.
echo ============================================
echo    开发模式已启动！
echo    
echo    - 后端运行在独立窗口 (端口 8000)
echo    - 前端 Electron 将自动打开
echo    
echo    按 Ctrl+C 可停止前端服务
echo    关闭后端窗口可停止后端服务
echo ============================================
echo.

REM 启动前端（这会阻塞直到关闭）
call npm run dev

echo.
echo ============================================
echo    前端服务已停止
echo    请手动关闭后端窗口以完全停止系统
echo ============================================

pause
