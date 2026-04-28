# 语音交互AI系统 - 快速开始

本指南帮助你在新电脑上快速搭建开发环境或部署使用。

---

## 场景一：新电脑上继续开发

适用于：在新的开发机器上克隆项目并开始开发。

### 环境要求

| 工具 | 版本要求 | 说明 |
|------|----------|------|
| Python | 3.10+ | 推荐使用 Miniconda 管理 |
| Node.js | 18+ | 用于前端开发 |
| Git | 任意版本 | 用于克隆项目 |

### 快速搭建（3步）

```batch
# 1. 克隆项目
git clone <项目地址>
cd LLM-master

# 2. 运行后端环境部署（安装 Python 依赖、配置 API Key）
setup_api.bat

# 3. 运行前端开发环境配置并启动
quick_dev_setup.bat
```

### 手动操作（如需分步执行）

```batch
# 步骤 1: 部署后端环境
setup_api.bat

# 步骤 2: 安装前端依赖
cd frontend
npm install
cd ..

# 步骤 3: 启动开发模式
dev.bat
```

### 开发模式说明

- **后端**: FastAPI 运行在 `http://localhost:8000`
- **前端**: Vite + Electron 开发服务器运行在 `http://localhost:5173`
- **热重载**: 修改代码后自动刷新，无需手动重启
- **停止服务**:
  - 前端：按 `Ctrl+C` 关闭
  - 后端：手动关闭独立的命令行窗口

---

## 场景二：新电脑上部署使用

适用于：在目标机器上部署系统供用户使用。

### 方式 A：安装包部署（推荐，最简单）

无需安装 Python 或 Node.js，适合最终用户。

#### 在开发机上构建安装包

```batch
# 运行构建脚本，生成安装包
build.bat
```

构建完成后，安装包位置：
```
frontend/release/语音交互AI系统-1.0.0-Setup.exe
```

#### 在新电脑上安装

1. 复制 `语音交互AI系统-1.0.0-Setup.exe` 到新电脑
2. 双击安装包，按提示完成安装
3. 首次运行时，在设置中配置 API Key

### 方式 B：源码部署

适用于需要灵活配置或二次开发的场景。

#### 一键部署

```batch
# 1. 复制整个项目到新电脑

# 2. 运行一键部署脚本（自动完成全部配置并启动）
quick_deploy.bat
```

#### 手动部署

```batch
# 步骤 1: 部署后端环境
setup_api.bat

# 步骤 2: 安装前端依赖
cd frontend
npm install
cd ..

# 步骤 3: 启动系统
dev.bat
```

---

## 需要迁移的文件

从旧电脑迁移到新电脑时，以下文件需要考虑：

| 文件/目录 | 说明 | 是否必须 |
|-----------|------|----------|
| `.env` | API Key 配置 | 必须 |
| `rag_documents/` | 知识库文档 | 按需 |
| `rag_index/` | 向量索引缓存 | 可选（可通过 `build_rag_index.py` 重建） |
| `hotwords.txt` | ASR 热词表 | 建议携带 |
| `SpeakerVerification_DIR/enroll_wav/` | 声纹注册数据 | 按需 |

**不需要迁移**（会自动生成或安装）：

- `frontend/node_modules/` - npm 自动安装
- `output/` - 运行时生成
- `asr_training_data/` - 运行时收集
- `venv/` 或 conda 环境 - 重新创建

---

## 常用命令速查

| 场景 | 命令 |
|------|------|
| 启动开发模式 | `dev.bat` |
| 构建安装包 | `build.bat` |
| 首次环境部署 | `setup_api.bat` |
| 开发环境快速配置 | `quick_dev_setup.bat` |
| 一键部署并启动 | `quick_deploy.bat` |
| 重建 RAG 索引 | `python build_rag_index.py` |
| 安装前端依赖 | `cd frontend && npm install` |
| 修改 API Key | 编辑 `.env` 文件 |
| 编辑热词表 | 编辑 `hotwords.txt` |

---

## 常见问题

### Q: 后端启动失败，提示 API Key 无效

编辑 `.env` 文件，确保 `SILICONFLOW_API_KEY` 配置正确。API Key 获取地址：https://cloud.siliconflow.cn/

### Q: 语音识别不工作

检查 FFmpeg 是否已安装。运行 `ffmpeg -version` 验证。如未安装，请参考 `setup_api.bat` 中的安装指引。

### Q: npm install 很慢

可以使用国内镜像：
```batch
npm config set registry https://registry.npmmirror.com
```
