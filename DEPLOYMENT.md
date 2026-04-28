# 语音交互AI系统 - 部署指南

## 环境要求

| 项目 | 要求 | 说明 |
|------|------|------|
| Python | 3.10+ | 推荐使用 Miniconda 管理 |
| Node.js | 18+ | 前端构建和 Electron 打包必需 |
| 操作系统 | Windows 10/11 | 当前仅支持 Windows |
| 麦克风 | 必需 | 语音输入设备 |
| FFmpeg | 必需 | 音频解码，FunASR 依赖 |
| GPU | 可选 | 有 NVIDIA GPU 可加速 ASR 推理 |

## 首次部署

### 一键部署

双击运行 `setup_api.bat` 即可完成全部配置，脚本会自动：

- 检测并创建 Python 虚拟环境
- 根据 GPU 情况选择合适的 PyTorch 版本
- 安装 FFmpeg 和项目依赖
- 交互式配置 API Key
- 创建必要目录并构建 RAG 索引

### 部署步骤详解

`setup_api.bat` 执行以下 8 个步骤：

**步骤 0: 检查基础环境**
- 检测系统中的 Python 和 Conda
- 优先使用 Conda，其次使用 venv
- 若均未安装，提示用户安装 Miniconda 或 Python

**步骤 1: 创建虚拟环境**
```batch
# Conda 方式
conda create -n chatAudio python=3.10 -y
conda activate chatAudio

# venv 方式（无 Conda 时）
python -m venv venv
venv\Scripts\activate.bat
```

**步骤 2: 安装 PyTorch**
- 自动检测 NVIDIA GPU（通过 `nvidia-smi`）
- 有 GPU 时提供三个选项：
  - CPU 版本（保守选择）
  - CUDA 11.8 版本
  - CUDA 12.1 版本（推荐新显卡）
- 无 GPU 时自动安装 CPU 版本

```batch
# CPU 版本
pip install torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cpu

# CUDA 11.8
pip install torch==2.3.1 torchvision==0.18.1 torchaudio==2.3.1 --index-url https://download.pytorch.org/whl/cu118

# CUDA 12.1
pip install torch==2.5.1 torchvision==0.20.1 torchaudio==2.5.1 --index-url https://download.pytorch.org/whl/cu121
```

**步骤 3: 安装 FFmpeg**
- 有 Conda 时通过 `conda install -c conda-forge ffmpeg` 自动安装
- 无 Conda 时需手动安装：
  1. 下载: https://github.com/BtbN/FFmpeg-Builds/releases
  2. 选择 `ffmpeg-master-latest-win64-gpl.zip`
  3. 解压到固定路径（如 `D:\ffmpeg`）
  4. 将 `D:\ffmpeg\bin` 加入系统 PATH

**步骤 4: 安装项目依赖**
```batch
pip install -r requirements_api.txt
```

**步骤 5: 配置 API Key**
- 交互式输入硅基流动 API Key
- 自动生成 `.env` 配置文件

**步骤 6: 创建必要目录**
- `output/` - 输出目录
- `rag_documents/` - RAG 知识库文档
- `rag_index/` - RAG 向量索引
- `SpeakerVerification_DIR/enroll_wav/` - 声纹注册
- `asr_training_data/` - ASR 训练数据
- `asr_finetuned_models/` - ASR 微调模型

**步骤 7: 构建 RAG 索引**
- 若 `rag_documents/` 有文档，自动运行 `build_rag_index.py` 构建向量索引

**步骤 8: 环境验证**
- 检查 FFmpeg、PyTorch、FunASR、EdgeTTS、LangChain 等组件
- 验证 API Key 配置

### API Key 获取

1. 访问 https://cloud.siliconflow.cn/
2. 注册账号并登录
3. 在控制台创建 API Key（以 `sk-` 开头）
4. 复制 API Key 用于部署配置

### 手动配置 .env

若需手动配置，复制 `.env.example` 为 `.env` 并编辑：

```bash
# 环境变量配置（此文件不会被 Git 提交）

# 硅基流动 API Key（必填）
SILICONFLOW_API_KEY=sk-你的API密钥

# API 地址（一般不用改）
SILICONFLOW_API_BASE=https://api.siliconflow.cn/v1

# LLM 模型（一般不用改）
LLM_MODEL=Qwen/Qwen2.5-72B-Instruct
```

| 字段 | 说明 | 默认值 |
|------|------|--------|
| `SILICONFLOW_API_KEY` | 硅基流动 API 密钥，必填 | - |
| `SILICONFLOW_API_BASE` | API 接口地址 | `https://api.siliconflow.cn/v1` |
| `LLM_MODEL` | 使用的 LLM 模型 | `Qwen/Qwen2.5-72B-Instruct` |
| `LOCAL_LLM_BASE_URL` | 本地 LLM 降级地址 | `http://localhost:11434/v1` |
| `LOCAL_LLM_MODEL` | 本地降级模型 | `qwen2.5:1.5b` |
| `LOCAL_TTS_URL` | 本地 TTS 降级地址 | `http://localhost:5000/tts` |

## 开发模式运行

运行 `dev.bat` 启动开发环境：

```
dev.bat
```

### 启动流程

1. **检查环境** - 验证 Python、Node.js、api_server.py、.env
2. **启动后端** - 新窗口运行 FastAPI 服务（端口 8000）
3. **等待就绪** - 健康检查 `http://localhost:8000/api/status`（最多 30 秒）
4. **启动前端** - 运行 Vite + Electron 开发服务器（端口 5173）

### 架构图

```
┌──────────────────────────────────────────────────────────┐
│                    Electron 桌面应用                      │
│  ┌────────────────────────────────────────────────────┐  │
│  │              Vue 3 + Vite 前端                      │  │
│  │                 localhost:5173                      │  │
│  └───────────────────────┬────────────────────────────┘  │
└──────────────────────────┼───────────────────────────────┘
                           │ HTTP API
                           ▼
┌──────────────────────────────────────────────────────────┐
│              Python FastAPI 后端 (端口 8000)              │
│  ┌─────────┐ ┌─────────┐ ┌─────────┐ ┌──────────────┐   │
│  │SenseVoice│ │Qwen2.5  │ │ EdgeTTS │ │ RAG + Tools  │   │
│  │  (ASR)  │ │(LLM API)│ │  (TTS)  │ │   知识库      │   │
│  └─────────┘ └─────────┘ └─────────┘ └──────────────┘   │
└──────────────────────────────────────────────────────────┘
```

### 停止方式

- 前端：在命令行按 `Ctrl+C`
- 后端：关闭后端命令行窗口

## 构建生产安装包

运行 `build.bat` 构建可分发的安装包：

```
build.bat
```

### 构建流程

**Step 1: 构建 Python 后端**
```batch
pyinstaller api_server.spec --noconfirm
# 产物: dist\backend\backend.exe
# 复制到: backend-dist\
```

**Step 2: 安装前端依赖**
```batch
cd frontend
npm install
```

**Step 3: 构建前端**
```batch
npm run build
# 产物: dist\ (Vue) + dist-electron\ (Electron 主进程)
```

**Step 4: 打包 Electron**
```batch
npx electron-builder --win --config electron-builder.yml
# 产物: frontend\release\语音交互AI系统-1.0.0-Setup.exe
```

### 最终产物

```
frontend/release/
└── 语音交互AI系统-1.0.0-Setup.exe
```

## 配置说明

### 核心配置 (config.py)

#### API 配置

| 参数 | 说明 | 默认值 |
|------|------|--------|
| `API_KEY` | 硅基流动 API Key | 从 `.env` 读取 |
| `API_BASE_URL` | API 接口地址 | `https://api.siliconflow.cn/v1` |
| `LLM_MODEL` | LLM 模型名称 | `Qwen/Qwen2.5-72B-Instruct` |
| `FALLBACK_ENABLED` | 启用本地降级 | `True` |

#### 语音识别配置

| 参数 | 说明 | 默认值 |
|------|------|--------|
| `SENSEVOICE_MODEL_ID` | SenseVoice 模型 ID | `iic/SenseVoiceSmall` |
| `SET_KWS` | 唤醒词拼音 | `zhan qi lai`（站起来） |
| `FLAG_KWS_USED` | 启用唤醒词检测 | `0`（关闭） |
| `HOTWORDS_ENABLED` | 启用热词注入 | `True` |
| `ASR_CORRECTION_ENABLED` | ASR 纠错（LLM 同步纠正） | `True` |
| `ASR_TOLERANCE_ENABLED` | ASR 容错（隐式指令） | `True` |

#### 声纹识别配置

| 参数 | 说明 | 默认值 |
|------|------|--------|
| `CAMPPLUS_MODEL` | CAM++ 声纹模型 | `damo/speech_campplus_sv_zh-cn_16k-common` |
| `FLAG_SV_USED` | 启用声纹识别 | `0`（关闭） |
| `THRED_SV` | 声纹识别阈值 | `0.35` |

#### RAG 知识库配置

| 参数 | 说明 | 默认值 |
|------|------|--------|
| `RAG_ENABLED` | 启用 RAG | `True` |
| `RAG_DOCS_DIR` | 文档目录 | `rag_documents/` |
| `RAG_INDEX_DIR` | 索引目录 | `rag_index/` |
| `RAG_EMBEDDING_MODEL` | 向量模型 | `BAAI/bge-large-zh-v1.5` |
| `RAG_CHUNK_SIZE` | 分块大小 | `250` |
| `RAG_CHUNK_OVERLAP` | 分块重叠 | `50` |
| `RAG_TOP_K` | 检索数量 | `3` |

#### 智能工具配置

| 参数 | 说明 | 默认值 |
|------|------|--------|
| `TOOLS_ENABLED` | 启用智能工具箱 | `True` |

#### 对话记忆配置

| 参数 | 说明 | 默认值 |
|------|------|--------|
| `MEMORY_MAX_TOKENS` | 历史对话 token 预算 | `4096` |
| `MEMORY_MAX_ROUNDS` | 最多保留对话轮次 | `50` |
| `LLM_TOTAL_BUDGET` | 总 token 预算 | `28000` |
| `LLM_OUTPUT_RESERVED` | 输出预留 token | `512` |

#### 音频参数

| 参数 | 说明 | 默认值 |
|------|------|--------|
| `AUDIO_RATE` | 采样率 | `16000` |
| `AUDIO_CHANNELS` | 声道数 | `1` |
| `CHUNK` | 音频块大小 | `1024` |
| `VAD_MODE` | VAD 灵敏度 (0-3) | `3` |
| `NO_SPEECH_THRESHOLD` | 无效语音阈值（秒） | `1` |

#### ASR 微调配置

| 参数 | 说明 | 默认值 |
|------|------|--------|
| `ASR_FINETUNE_SCHEDULE` | 微调触发时间 | `02:00`（每天凌晨 2 点） |
| `ASR_FINETUNE_MIN_SAMPLES` | 最少样本数 | `50` |
| `ASR_FINETUNE_MIXED_RATIO` | 用户数据占比 | `0.3` |

### RAG 知识库管理

**支持的文档格式**

| 格式 | 扩展名 |
|------|--------|
| 纯文本 | `.txt` |
| PDF | `.pdf` |
| Word | `.docx` |
| Markdown | `.md` |
| CSV | `.csv` |

**添加文档**

将文档放入 `rag_documents/` 目录即可。

**重建索引**

```bash
python build_rag_index.py
```

索引文件保存在 `rag_index/` 目录：
- `index.faiss` - FAISS 向量索引
- `index.pkl` - 文档元数据

## 常见问题

| 问题 | 原因 | 解决方案 |
|------|------|----------|
| 启动报错"未检测到 API Key" | `.env` 文件不存在或 API Key 未填写 | 复制 `.env.example` 为 `.env`，填入 API Key |
| FFmpeg 未找到 | FFmpeg 未安装或未加入 PATH | 下载 FFmpeg 并将 `bin` 目录加入系统 PATH |
| PyTorch 版本冲突 | CUDA 版本与 PyTorch 不匹配 | 卸载后重新选择正确的 CUDA 版本安装 |
| 模型下载失败 | 网络问题或 ModelScope 访问受限 | 检查网络，或配置代理 |
| 麦克风无声 | 设备未连接或权限未授予 | 检查系统声音设置，确认麦克风权限 |
| 前端启动失败 | Node.js 版本过低或依赖未安装 | 升级 Node.js 18+，运行 `npm install` |
| 后端健康检查超时 | 依赖加载慢或端口被占用 | 等待更长时间，或检查端口 8000 占用 |
| RAG 检索无结果 | 索引未构建或文档为空 | 添加文档后运行 `python build_rag_index.py` |

## 文件路径速查

| 文件/目录 | 说明 |
|-----------|------|
| `setup_api.bat` | 首次部署脚本 |
| `dev.bat` | 开发模式启动 |
| `build.bat` | 构建安装包 |
| `run.bat` | 快捷启动（命令行模式） |
| `.env` | 环境变量配置（API Key 等） |
| `.env.example` | 环境变量模板 |
| `config.py` | 系统配置文件 |
| `api_server.py` | FastAPI 后端入口 |
| `requirements_api.txt` | Python 依赖清单 |
| `hotwords.txt` | ASR 热词表 |
| `rag_documents/` | RAG 知识库文档 |
| `rag_index/` | RAG 向量索引 |
| `asr_training_data/` | ASR 训练数据 |
| `asr_finetuned_models/` | ASR 微调模型 |
| `frontend/` | Electron + Vue 前端 |
| `frontend/release/` | 构建的安装包 |
