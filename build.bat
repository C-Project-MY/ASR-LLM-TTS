@echo off

chcp 65001 >nul

setlocal EnableDelayedExpansion



echo ============================================

echo    语音交互AI系统 - 一键构建脚本

echo ============================================

echo.



set START_TIME=%TIME%

cd /d "%~dp0"

echo [INFO] 工作目录: %CD%

echo.



echo [1/4] 构建 Python 后端...

echo ============================================



python --version >nul 2>&1

if errorlevel 1 (

    echo [错误] 未找到 Python，请先安装 Python 或激活 conda 环境

    pause

    exit /b 1

)

for /f "tokens=*" %%i in ('python --version') do echo [INFO] %%i



pip show pyinstaller >nul 2>&1

if errorlevel 1 (

    echo [提示] 正在安装 PyInstaller...

    pip install pyinstaller

    if errorlevel 1 (

        echo [错误] PyInstaller 安装失败

        pause

        exit /b 1

    )

)



if not exist "backend\api_server.spec" (

    echo [错误] 未找到 backend\api_server.spec 文件

    pause

    exit /b 1

)



echo [1/4] 清理旧的构建产物...

if exist "backend\dist\backend" rmdir /s /q "backend\dist\backend"

if exist "backend\build\backend" rmdir /s /q "backend\build\backend"

if exist "backend-dist" rmdir /s /q "backend-dist"



echo [1/4] 正在打包后端（这可能需要几分钟）...

pyinstaller backend\api_server.spec --noconfirm --distpath backend\dist --workpath backend\build

if errorlevel 1 (

    echo [错误] PyInstaller 打包失败

    pause

    exit /b 1

)



if not exist "backend\dist\backend\backend.exe" (

    echo [错误] 未找到打包后的 backend.exe

    pause

    exit /b 1

)



echo [1/4] 复制后端构建产物到 backend-dist...

xcopy /E /I /Y "backend\dist\backend" "backend-dist" >nul

if errorlevel 1 (

    echo [错误] 复制构建产物失败

    pause

    exit /b 1

)



echo [1/4] 后端构建完成!

echo.



echo [2/4] 安装前端依赖...

echo ============================================



node --version >nul 2>&1

if errorlevel 1 (

    echo [错误] 未找到 Node.js，请先安装 Node.js

    pause

    exit /b 1

)

for /f "tokens=*" %%i in ('node --version') do echo [INFO] Node.js %%i



npm --version >nul 2>&1

if errorlevel 1 (

    echo [错误] 未找到 npm

    pause

    exit /b 1

)

for /f "tokens=*" %%i in ('npm --version') do echo [INFO] npm v%%i



cd frontend

if errorlevel 1 (

    echo [错误] 未找到 frontend 目录

    pause

    exit /b 1

)



call npm install

if errorlevel 1 (

    echo [错误] npm install 失败

    pause

    exit /b 1

)



echo [2/4] 前端依赖安装完成!

echo.



echo [3/4] 构建前端...

echo ============================================



call npm run build

if errorlevel 1 (

    echo [错误] 前端构建失败

    pause

    exit /b 1

)



if not exist "dist\index.html" (

    echo [错误] 前端构建产物不完整

    pause

    exit /b 1

)



if not exist "dist-electron\main.js" (

    echo [错误] Electron 主进程构建失败

    pause

    exit /b 1

)



echo [3/4] 前端构建完成!

echo.



echo [4/4] 打包 Electron 应用...

echo ============================================



call npx electron-builder --win --config electron-builder.yml

if errorlevel 1 (

    echo [错误] Electron 打包失败

    pause

    exit /b 1

)



cd ..



echo ============================================

echo    构建完成！

echo ============================================

echo.

echo    安装包位置: frontend\release\

echo.

for %%f in (frontend\release\*.exe) do echo    - %%f

echo.

echo    开始时间: %START_TIME%

echo    结束时间: %TIME%

echo.

pause

