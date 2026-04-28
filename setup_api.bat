@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion

echo ============================================================
echo   语音交互大模型 - API版本 全自动部署
echo   SenseVoice + Qwen2.5-72B-API + EdgeTTS + 工具箱 + RAG
echo ============================================================
echo.
echo   此脚本将在全新电脑上完成：
echo     1. Python 环境创建
echo     2. PyTorch 安装（根据GPU自动选择）
echo     3. FFmpeg 安装（音频处理必需）
echo     4. 项目依赖安装
echo     5. API Key 配置
echo     6. RAG 知识库索引构建
echo     7. 环境验证
echo.
echo ============================================================
echo.

:: ============================================================
:: 步骤 0: 检查基础环境
:: ============================================================

echo [步骤 0/8] 检查基础环境...

:: 检查 Python
where python >nul 2>&1
set HAS_PYTHON=%errorlevel%

:: 检查 conda
where conda >nul 2>&1
set HAS_CONDA=%errorlevel%

if %HAS_CONDA% equ 0 (
    echo   [OK] 检测到 conda
    set USE_CONDA=1
) else if %HAS_PYTHON% equ 0 (
    echo   [OK] 检测到 Python（无 conda，将使用 venv）
    set USE_CONDA=0
) else (
    echo   [错误] 未检测到 Python 或 conda！
    echo.
    echo   请先安装以下任一环境：
    echo     - Miniconda（推荐）: https://docs.anaconda.com/miniconda/
    echo     - Python 3.10+:     https://www.python.org/downloads/
    echo.
    pause
    exit /b 1
)

:: ============================================================
:: 步骤 1: 创建虚拟环境
:: ============================================================

echo.
echo [步骤 1/8] 创建虚拟环境...

if %USE_CONDA% equ 1 (
    echo   使用 conda 创建环境 chatAudio (Python 3.10)...
    call conda create -n chatAudio python=3.10 -y 2>nul
    if !errorlevel! neq 0 (
        echo   [提示] 环境可能已存在，继续执行...
    )
    call conda activate chatAudio
    echo   [OK] 已激活 conda 环境: chatAudio
) else (
    if not exist "%~dp0venv" (
        echo   使用 venv 创建虚拟环境...
        python -m venv "%~dp0venv"
    ) else (
        echo   [提示] venv 已存在，跳过创建
    )
    call "%~dp0venv\Scripts\activate.bat"
    echo   [OK] 已激活 venv 环境
)

:: ============================================================
:: 步骤 2: 安装 PyTorch
:: ============================================================

echo.
echo [步骤 2/8] 安装 PyTorch...

:: 检测是否有 NVIDIA GPU
nvidia-smi >nul 2>&1
if %errorlevel% equ 0 (
    echo   [检测到 NVIDIA GPU]
    echo.
    echo   请选择 PyTorch 版本：
    echo     1. CPU版本（保守选择）
    echo     2. CUDA 11.8 版本
    echo     3. CUDA 12.1 版本（推荐新显卡）
    echo.
    set /p torch_choice="  请输入选项 (1/2/3，默认3): "
    if "!torch_choice!"=="" set torch_choice=3
) else (
    echo   [未检测到 NVIDIA GPU，将安装 CPU 版本]
    set torch_choice=1
)

:: 先检查是否已安装 PyTorch
python -c "import torch; print(torch.__version__)" >nul 2>&1
if %errorlevel% equ 0 (
    echo   [提示] PyTorch 已安装，跳过安装
) else (
    if "!torch_choice!"=="1" (
        echo   安装 PyTorch CPU 版本...
        pip install torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cpu
    ) else if "!torch_choice!"=="2" (
        echo   安装 PyTorch CUDA 11.8 版本...
        pip install torch==2.3.1 torchvision==0.18.1 torchaudio==2.3.1 --index-url https://download.pytorch.org/whl/cu118
    ) else (
        echo   安装 PyTorch CUDA 12.1 版本...
        pip install torch==2.5.1 torchvision==0.20.1 torchaudio==2.5.1 --index-url https://download.pytorch.org/whl/cu121
    )
)

:: ============================================================
:: 步骤 3: 安装 FFmpeg（FunASR 音频解码必需）
:: ============================================================

echo.
echo [步骤 3/8] 安装 FFmpeg...

where ffmpeg >nul 2>&1
if %errorlevel% equ 0 (
    echo   [OK] FFmpeg 已安装
    for /f "tokens=3" %%v in ('ffmpeg -version 2^>^&1 ^| findstr /i "ffmpeg version"') do echo   版本: %%v
) else (
    if %USE_CONDA% equ 1 (
        echo   通过 conda 安装 FFmpeg...
        call conda install -c conda-forge ffmpeg -y
        if !errorlevel! equ 0 (
            echo   [OK] FFmpeg 安装成功
        ) else (
            echo   [错误] FFmpeg 安装失败！
            echo   请手动执行: conda install -c conda-forge ffmpeg -y
            echo   或从 https://github.com/BtbN/FFmpeg-Builds/releases 下载
            pause
        )
    ) else (
        echo   [错误] 未检测到 FFmpeg！FunASR 语音识别需要 FFmpeg 解码音频
        echo.
        echo   请手动安装 FFmpeg：
        echo     1. 下载: https://github.com/BtbN/FFmpeg-Builds/releases
        echo        选择 ffmpeg-master-latest-win64-gpl.zip
        echo     2. 解压到固定路径（如 D:\ffmpeg）
        echo     3. 将 D:\ffmpeg\bin 加入系统 PATH 环境变量
        echo     4. 重新打开终端验证: ffmpeg -version
        echo.
        set /p ffmpeg_continue="  是否跳过继续部署？(y/n，默认n): "
        if /i "!ffmpeg_continue!" neq "y" (
            echo   请安装 FFmpeg 后重新运行此脚本
            pause
            exit /b 1
        )
        echo   [警告] 跳过 FFmpeg，语音识别功能将无法使用！
    )
)

:: ============================================================
:: 步骤 4: 安装项目依赖
:: ============================================================

echo.
echo [步骤 4/8] 安装项目依赖...
pip install -r "%~dp0backend\requirements_api.txt"
if %errorlevel% neq 0 (
    echo   [警告] 部分依赖安装失败，尝试继续...
)

:: ============================================================
:: 步骤 5: 配置 API Key
:: ============================================================

echo.
echo [步骤 5/8] 配置 API Key...

if exist "%~dp0.env" (
    echo   [提示] .env 文件已存在，跳过配置
    echo   如需修改，请手动编辑: %~dp0.env
) else (
    echo   首次部署，需要配置硅基流动 API Key
    echo   API Key 获取地址: https://cloud.siliconflow.cn/
    echo.
    set /p user_api_key="  请输入你的 API Key (sk-开头): "
    
    if "!user_api_key!"=="" (
        echo   [警告] 未输入 API Key，创建空配置文件
        echo   请稍后手动编辑 .env 文件填入 API Key
        copy "%~dp0.env.example" "%~dp0.env" >nul
    ) else (
        (
            echo # 环境变量配置（此文件不会被 Git 提交）
            echo SILICONFLOW_API_KEY=!user_api_key!
            echo SILICONFLOW_API_BASE=https://api.siliconflow.cn/v1
            echo LLM_MODEL=Qwen/Qwen2.5-72B-Instruct
        ) > "%~dp0.env"
        echo   [OK] API Key 已保存到 .env
    )
)

:: ============================================================
:: 步骤 6: 创建必要目录
:: ============================================================

echo.
echo [步骤 6/8] 创建必要目录...

if not exist "%~dp0output" mkdir "%~dp0output"
if not exist "%~dp0rag_documents" mkdir "%~dp0rag_documents"
if not exist "%~dp0rag_index" mkdir "%~dp0rag_index"
if not exist "%~dp0SpeakerVerification_DIR\enroll_wav" mkdir "%~dp0SpeakerVerification_DIR\enroll_wav"
if not exist "%~dp0asr_training_data" mkdir "%~dp0asr_training_data"
if not exist "%~dp0asr_finetuned_models" mkdir "%~dp0asr_finetuned_models"
echo   [OK] 目录结构已就绪

:: ============================================================
:: 步骤 7: 构建 RAG 索引（如果有文档）
:: ============================================================

echo.
echo [步骤 7/8] 检查 RAG 知识库...

dir /b "%~dp0rag_documents\*" 2>nul | findstr /r "." >nul
if %errorlevel% equ 0 (
    echo   发现 RAG 文档，正在构建向量索引...
    python "%~dp0backend\build_rag_index.py"
    if !errorlevel! equ 0 (
        echo   [OK] RAG 索引构建成功
    ) else (
        echo   [警告] RAG 索引构建失败，但不影响基本对话功能
    )
) else (
    echo   [提示] rag_documents/ 目录为空，跳过索引构建
    echo   如需使用 RAG，请将文档放入 rag_documents/ 后运行:
    echo     python build_rag_index.py
)

:: ============================================================
:: 步骤 8: 环境验证
:: ============================================================

echo.
echo [步骤 8/8] 环境验证...

where ffmpeg >nul 2>&1
if %errorlevel% equ 0 (echo   FFmpeg: OK) else (echo   [错误] FFmpeg 未安装，语音识别将无法工作)

python -c "import torch; print(f'  PyTorch: {torch.__version__}')" 2>nul
if %errorlevel% neq 0 echo   [错误] PyTorch 未安装

python -c "import openai; print(f'  OpenAI: {openai.__version__}')" 2>nul
if %errorlevel% neq 0 echo   [错误] openai 未安装

python -c "import funasr; print('  FunASR: OK')" 2>nul
if %errorlevel% neq 0 echo   [错误] funasr 未安装

python -c "import edge_tts; print('  EdgeTTS: OK')" 2>nul
if %errorlevel% neq 0 echo   [错误] edge_tts 未安装

python -c "import langchain; print(f'  LangChain: {langchain.__version__}')" 2>nul
if %errorlevel% neq 0 echo   [错误] langchain 未安装

python -c "from dotenv import load_dotenv; print('  python-dotenv: OK')" 2>nul
if %errorlevel% neq 0 echo   [错误] python-dotenv 未安装

python -c "from backend.config import API_KEY; print(f'  API Key: {API_KEY[:8]}...(已配置)')" 2>nul
if %errorlevel% neq 0 (
    echo   [错误] API Key 未配置，请编辑 .env 文件
)

python -c "from backend.asr_training_collector import ASRTrainingCollector; print('  ASR训练收集器: OK')" 2>nul
if %errorlevel% neq 0 echo   [错误] ASR训练收集器 导入失败

python -c "from backend.asr_finetune_scheduler import ASRFinetuneScheduler; print('  ASR微调调度器: OK')" 2>nul
if %errorlevel% neq 0 echo   [错误] ASR微调调度器 导入失败

if exist "%~dp0hotwords.txt" (echo   热词表: OK) else (echo   [警告] hotwords.txt 不存在，ASR热词功能不可用)

:: ============================================================
:: 完成
:: ============================================================

echo.
echo ============================================================
echo   部署完成！
echo ============================================================
echo.
echo   启动方式：
if %USE_CONDA% equ 1 (
    echo     conda activate chatAudio
) else (
    echo     %~dp0venv\Scripts\activate.bat
)
echo     cd %~dp0
echo     python backend\api_server.py
echo.
echo   快捷启动（推荐）：
echo     双击 run.bat
echo.
echo   其他常用命令：
echo     构建RAG索引:    python backend\build_rag_index.py
echo     修改API Key:    编辑 .env 文件
echo     修改配置:       编辑 backend\config.py
echo     编辑热词表:     编辑 hotwords.txt
echo     手动触发微调:   python -c "from backend.asr_finetune_scheduler import ASRFinetuneScheduler; from backend.asr_training_collector import ASRTrainingCollector; s=ASRFinetuneScheduler(ASRTrainingCollector()); s.force_finetune()"
echo.
echo   首次运行说明：
echo     - 会自动下载 SenseVoice 语音识别模型 (~1GB)，需联网
echo     - 需要麦克风设备（用于语音输入）
echo     - LLM 通过硅基流动 API 调用，无需本地 GPU
echo     - ASR 自适应优化默认开启（热词+纠错+容错+训练数据收集）
echo     - 每天凌晨2:00自动检查并微调ASR模型（需积累50条以上数据）
echo ============================================================
echo.
pause
