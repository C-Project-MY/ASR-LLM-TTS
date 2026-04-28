# VoiceAI - 语音交互 AI 系统

基于 **SenseVoice + Qwen2.5-72B + Edge TTS** 的端到端语音交互系统，集成 RAG 知识检索、智能工具调用、声纹验证等能力。采用 Vue 3 + Electron + Python FastAPI 全栈架构，支持桌面应用打包部署。

## 功能特性

- **语音感知** - SenseVoice 多语言识别 + 情感标签提取 + 热词注入 + ASR 自适应微调
- **声纹验证** - CAM++ 声纹比对，限定授权用户交互（可选）
- **RAG 知识库** - LangChain + FAISS 向量检索，支持 txt/pdf/docx/md/csv 格式
- **智能工具** - 实时新闻搜索、智能计算、多步任务规划
- **角色人格** - 三套人设自动切换（闲聊小千 / 金融小千 / 汽车小千）+ Few-shot 自我迭代
- **用户画像** - 自动提炼用户特征，实现个性化对话
- **打断管理** - 三层记忆机制（原始记录→聚合统计→结晶规则）+ Barge-in 支持
- **流式输出** - LLM 流式生成 + 分句 TTS 播放，首字延迟低于 1 秒

## 系统架构

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                              Electron Desktop App                           │
├─────────────────────────────────────────────────────────────────────────────┤
│  Vue 3 Frontend                                                             │
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐        │
│  │ ChatInput   │  │ VoiceRecord │  │ MessageBub  │  │  Sidebar    │        │
│  └─────────────┘  └─────────────┘  └─────────────┘  └─────────────┘        │
│         │                │                                                  │
│         └────────────────┴──────────────┐                                   │
│                                         ▼                                   │
│                              ┌─────────────────┐                            │
│                              │   api.ts (SSE)  │                            │
│                              └────────┬────────┘                            │
└────────────────────────────────────────┼────────────────────────────────────┘
                                         │ HTTP/WebSocket
┌────────────────────────────────────────┼────────────────────────────────────┐
│  Python FastAPI Backend                ▼                                    │
│  ┌──────────────────────────────────────────────────────────────────────┐  │
│  │                         api_server.py                                 │  │
│  │  /api/chat  /api/audio  /api/status  /api/config  /ws/chat           │  │
│  └──────────────────────────────────────────────────────────────────────┘  │
│         │              │              │              │                      │
│         ▼              ▼              ▼              ▼                      │
│  ┌────────────┐ ┌────────────┐ ┌────────────┐ ┌────────────┐               │
│  │ SenseVoice │ │ Qwen2.5-72B│ │ RAG Manager│ │Tool Manager│               │
│  │    ASR     │ │    LLM     │ │   FAISS    │ │ News/Calc  │               │
│  └────────────┘ └────────────┘ └────────────┘ └────────────┘               │
│         │              │              │              │                      │
│         ▼              ▼              ▼              ▼                      │
│  ┌────────────┐ ┌────────────┐ ┌────────────┐ ┌────────────┐               │
│  │  CAM++ SV  │ │  Persona   │ │  Profile   │ │ Interrupt  │               │
│  │ 声纹验证   │ │  角色管理  │ │  用户画像  │ │  打断管理  │               │
│  └────────────┘ └────────────┘ └────────────┘ └────────────┘               │
│                                         │                                   │
│                                         ▼                                   │
│                              ┌─────────────────┐                            │
│                              │   Edge TTS      │                            │
│                              │   语音合成      │                            │
│                              └─────────────────┘                            │
└─────────────────────────────────────────────────────────────────────────────┘
```

## 快速开始

### 环境要求

| 项目 | 要求 |
|------|------|
| 操作系统 | Windows 10/11 |
| Python | 3.10+ |
| Node.js | 18+ (前端开发/构建) |
| 硬件 | 麦克风设备 |
| API | [硅基流动 API Key](https://cloud.siliconflow.cn/) |

### 一键部署

```bash
# 首次部署（自动创建环境、安装依赖、配置 API Key、构建 RAG 索引）
setup_api.bat
```

部署脚本自动完成：
1. 创建 Python 虚拟环境（conda 或 venv）
2. 安装 PyTorch（自动检测 GPU，选择 CPU/CUDA 版本）
3. 安装 FFmpeg
4. 安装项目依赖
5. 配置 API Key
6. 构建 RAG 索引

### 开发模式

```bash
# 启动后端 + 前端开发服务器（支持热重载）
dev.bat
```

### 构建安装包

```bash
# 一键构建 Electron 桌面应用安装包
build.bat
```

## 项目结构

```
LLM-master/
├── frontend/                          # 前端项目
│   ├── electron/                      # Electron 主进程
│   │   ├── main.ts                    # 窗口管理、应用生命周期
│   │   ├── preload.ts                 # IPC 通道预加载
│   │   └── pythonBridge.ts            # Python 后端进程管理
│   ├── src/                           # Vue 3 应用源码
│   │   ├── components/                # UI 组件
│   │   ├── composables/               # 组合式函数
│   │   ├── services/api.ts            # 后端 API 调用
│   │   ├── stores/chat.ts             # Pinia 状态管理
│   │   └── views/ChatView.vue         # 主聊天页面
│   └── package.json
│
├── api_server.py                      # FastAPI 后端服务（核心入口）
├── config.py                          # 统一配置管理
├── persona_manager.py                 # 角色人格 + 意图分类
├── rag_manager.py                     # RAG 知识检索
├── tool_manager.py                    # 智能工具箱
├── profile_manager.py                 # 用户画像管理
├── interruption_manager.py            # 打断管理
├── asr_training_collector.py          # ASR 训练数据收集
├── asr_finetune_scheduler.py          # ASR 微调调度
├── aec_audio_manager.py               # 音频处理（回声消除）
├── build_rag_index.py                 # RAG 索引构建
│
├── rag_documents/                     # RAG 知识库文档
├── rag_index/                         # FAISS 向量索引
├── SpeakerVerification_DIR/           # 声纹注册文件
├── hotwords.txt                       # ASR 热词表
├── .env                               # 环境变量配置
└── requirements_api.txt               # Python 依赖
```

## API 接口

| 端点 | 方法 | 功能 |
|------|------|------|
| `/api/chat` | POST | 文字对话，SSE 流式响应 |
| `/api/audio` | POST | 音频上传，ASR + 对话，SSE 流式响应 |
| `/api/status` | GET | 系统状态查询 |
| `/api/history` | GET | 获取对话历史 |
| `/api/history` | DELETE | 清空对话历史 |
| `/api/config` | GET | 获取系统配置 |
| `/api/config` | PUT | 更新配置 |
| `/ws/chat` | WebSocket | 全双工流式对话 |

## 配置说明

### 环境变量 (.env)

```bash
SILICONFLOW_API_KEY=sk-xxxxxxxxxxxxxxxx    # 硅基流动 API Key
SILICONFLOW_API_BASE=https://api.siliconflow.cn/v1
LLM_MODEL=Qwen/Qwen2.5-72B-Instruct
```

### 功能开关 (config.py)

| 配置项 | 默认值 | 说明 |
|--------|--------|------|
| `FLAG_KWS_USED` | 0 | 唤醒词检测：1=开启, 0=关闭 |
| `SET_KWS` | `"zhan qi lai"` | 唤醒词拼音 |
| `FLAG_SV_USED` | 0 | 声纹识别：1=开启, 0=关闭 |
| `THRED_SV` | 0.35 | 声纹验证阈值 |
| `RAG_ENABLED` | True | RAG 检索增强 |
| `RAG_TOP_K` | 3 | RAG 检索返回数量 |
| `TOOLS_ENABLED` | True | 智能工具箱 |
| `HOTWORDS_ENABLED` | True | ASR 热词注入 |
| `ASR_CORRECTION_ENABLED` | True | ASR 纠错 |
| `MEMORY_MAX_ROUNDS` | 50 | 对话记忆轮数 |

## RAG 知识库

### 添加文档

将文档放入 `rag_documents/` 目录，支持格式：
- `.txt` / `.md` - 纯文本
- `.pdf` - PDF 文档
- `.docx` - Word 文档
- `.csv` - 表格数据

### 重建索引

```bash
python build_rag_index.py
```

索引文件生成在 `rag_index/` 目录，重启服务后生效。

### 热词配置

编辑 `hotwords.txt`，每行一个词，提升特定词汇识别率：

```
比亚迪
特斯拉
沪深三百
```

## 技术栈

| 层级 | 技术 |
|------|------|
| 前端框架 | Vue 3 + Vite + TypeScript |
| UI 组件 | Element Plus |
| 状态管理 | Pinia |
| 桌面封装 | Electron |
| 后端框架 | Python FastAPI |
| 语音识别 | SenseVoice (FunASR) |
| 大语言模型 | Qwen2.5-72B (硅基流动 API) |
| 语音合成 | Edge TTS |
| 向量检索 | LangChain + FAISS |
| 声纹识别 | CAM++ (ModelScope) |

## 许可证

[Apache License 2.0](LICENSE)
