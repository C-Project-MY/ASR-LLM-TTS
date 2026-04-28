# -*- coding: utf-8 -*-
"""
统一配置文件 - 所有模型路径、API密钥、参数在此集中管理

敏感信息（API Key等）从 .env 文件读取，不硬编码在代码中。
首次部署时，请复制 .env.example 为 .env 并填入你的 API Key：
    copy .env.example .env
"""
import os
import sys

# ======================== 路径配置 ========================
BACKEND_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(BACKEND_DIR)
BASE_DIR = PROJECT_ROOT
RUNTIME_DIR = os.path.join(PROJECT_ROOT, "runtime")

# ======================== 加载 .env 环境变量 ========================
# 优先使用 python-dotenv（更规范），退而用手动解析（零依赖兜底）
_env_file = os.path.join(PROJECT_ROOT, ".env")
if not os.path.exists(_env_file):
    _env_file = os.path.join(BACKEND_DIR, ".env")

try:
    from dotenv import load_dotenv
    load_dotenv(_env_file, override=True)
except ImportError:
    # python-dotenv 未安装时，手动解析 .env（兼容极简环境）
    if os.path.exists(_env_file):
        with open(_env_file, 'r', encoding='utf-8') as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith('#'):
                    continue
                if '=' in line:
                    key, _, value = line.partition('=')
                    os.environ[key.strip()] = value.strip()

# ======================== API 配置 ========================
# 从 .env 或系统环境变量读取（无 .env 时可通过 export/set 设置）
API_KEY = os.environ.get("SILICONFLOW_API_KEY", "")
API_BASE_URL = os.environ.get("SILICONFLOW_API_BASE", "https://api.siliconflow.cn/v1")
LLM_MODEL = os.environ.get("LLM_MODEL", "Qwen/Qwen2.5-72B-Instruct")

# ======================== 本地兜底降级配置 ========================
LOCAL_LLM_BASE_URL = os.environ.get("LOCAL_LLM_BASE_URL", "http://localhost:11434/v1")
LOCAL_LLM_MODEL = os.environ.get("LOCAL_LLM_MODEL", "qwen2.5:1.5b")
LOCAL_TTS_URL = os.environ.get("LOCAL_TTS_URL", "http://localhost:5000/tts")
FALLBACK_ENABLED = True


# 启动时校验：API Key 必须配置
if not API_KEY:
    print("=" * 60)
    print("[错误] 未检测到 API Key！")
    print()
    print("请按以下步骤配置：")
    print(f"  1. 复制模板文件：  copy .env.example .env")
    print(f"  2. 编辑 .env 文件，填入你的硅基流动 API Key")
    print(f"  3. API Key 获取地址：https://cloud.siliconflow.cn/")
    print()
    print(f"  .env 文件位置: {_env_file}")
    print("=" * 60)
    sys.exit(1)

# ======================== 本地模型路径配置 ========================
PRETRAINED_DIR = os.path.join(PROJECT_ROOT, "pretrained_models")

# SenseVoice 语音识别模型
SENSEVOICE_MODEL_DIR = os.path.join(PRETRAINED_DIR, "SenseVoiceSmall")
SENSEVOICE_MODEL_ID = "iic/SenseVoiceSmall"

# CAM++ 声纹识别（使用 ModelScope ID，首次运行自动下载）
CAMPPLUS_MODEL = "damo/speech_campplus_sv_zh-cn_16k-common"
CAMPPLUS_REVISION = "v1.0.0"

# ======================== 唤醒词 / 声纹配置 ========================
SET_KWS = "zhan qi lai"    # 唤醒词拼音（默认"站起来"）
FLAG_KWS_USED = 0           # 1=启用唤醒词检测, 0=关闭
FLAG_SV_USED = 0            # 1=启用声纹识别, 0=关闭
THRED_SV = 0.35             # 声纹识别阈值（越高越严格）

# ======================== 音频参数 ========================
AUDIO_RATE = 16000           # 音频采样率
AUDIO_CHANNELS = 1           # 单声道
CHUNK = 1024                 # 音频块大小
VAD_MODE = 3                 # VAD 模式 (0-3, 数字越大越敏感)
NO_SPEECH_THRESHOLD = 1      # 无效语音阈值，单位：秒

# ======================== 目录配置 ========================
OUTPUT_DIR = os.path.join(PROJECT_ROOT, "output")
FOLDER_PATH = os.path.join(PROJECT_ROOT, "Test_QWen2_VL")
SV_ENROLL_DIR = os.path.join(PROJECT_ROOT, "SpeakerVerification_DIR", "enroll_wav")

# ======================== 运行时文件 ========================
USER_PROFILE_FILE = os.path.join(RUNTIME_DIR, "user_profile.json")
PERSONA_FEW_SHOT_FILE = os.path.join(RUNTIME_DIR, "persona_few_shot_learned.json")
INTERRUPTION_DATA_FILE = os.path.join(RUNTIME_DIR, "interruption_data.json")

# ======================== LLM 角色设定（已迁移到 persona_manager.py） ========================
SYSTEM_PROMPT = "你叫小千，是一个18岁的女大学生，性格活泼开朗，说话俏皮简洁，回答问题不会超过50字。"

# ======================== 对话记忆配置 ========================
MEMORY_MAX_TOKENS = 4096        # 历史对话 token 预算（Qwen2.5-72B 上下文 32K，给历史留 4K）
MEMORY_MAX_ROUNDS = 50          # 最多保留的历史对话轮次（持久化到 chat_history.json）

# ======================== LLM token 预算配置 ========================
LLM_TOTAL_BUDGET = 28000        # 总 token 预算（32K 上下文 - 4K 安全余量）
LLM_OUTPUT_RESERVED = 512       # 输出预留 token

# ======================== RAG 检索增强生成配置 ========================
RAG_ENABLED = True
RAG_DOCS_DIR = os.path.join(PROJECT_ROOT, "rag_documents")
RAG_INDEX_DIR = os.path.join(PROJECT_ROOT, "rag_index")
RAG_EMBEDDING_MODEL = "BAAI/bge-large-zh-v1.5"
RAG_CHUNK_SIZE = 250
RAG_CHUNK_OVERLAP = 50
RAG_TOP_K = 3

# ======================== 智能工具箱配置 ========================
TOOLS_ENABLED = True

# ======================== ASR 自适应优化配置 ========================
# 热词注入：提高特定词汇的识别准确率（每行一个词，支持注释）
HOTWORDS_FILE = os.path.join(PROJECT_ROOT, "hotwords.txt")
HOTWORDS_ENABLED = True

# 策略A：意图分类时 LLM 同步纠正 ASR 识别文本（零额外调用）
ASR_CORRECTION_ENABLED = True

# 策略B：主对话 system prompt 中注入隐式容错指令
ASR_TOLERANCE_ENABLED = True
ASR_TOLERANCE_PROMPT = (
    "\n\n[重要] 用户输入来自语音识别（ASR），可能因口音、方言或环境噪声"
    "导致部分文字识别有误。请根据对话上下文智能理解用户的真实意图，"
    "不要对可能的识别错误进行纠正或提问，直接理解并回答。"
)

# 训练数据自动收集（为后续 LoRA 微调积累数据）
ASR_TRAINING_DATA_DIR = os.path.join(PROJECT_ROOT, "asr_training_data")
ASR_TRAINING_DATA_FILE = os.path.join(ASR_TRAINING_DATA_DIR, "training_samples.json")

# LoRA 微调调度配置
ASR_FINETUNE_SCHEDULE = "02:00"     # 每天凌晨2点触发微调
ASR_FINETUNE_MIN_SAMPLES = 50      # 最少积累50条高质量样本才触发
ASR_FINETUNE_OUTPUT_DIR = os.path.join(PROJECT_ROOT, "asr_finetuned_models")
ASR_FINETUNE_MIXED_RATIO = 0.3     # 用户数据占比30%，原始数据70%（防止遗忘）

# ======================== 打断惩罚配置 ========================
INTERRUPTION_RAW_MAX = 20           # 每人设原始记录上限（Layer 1 滚动窗口）
INTERRUPTION_RULES_MAX = 5          # 每人设结晶规则上限（Layer 3 永久）
INTERRUPTION_DISTILL_THRESHOLD = 5  # 每累积 N 条新打断后触发 LLM 蒸馏
INTERRUPTION_RULE_STALE_DAYS = 60   # 规则过期天数（未被强化则从 prompt 中移除）

# ======================== TTS 语音合成配置 ========================
TTS_ENABLED = os.environ.get("TTS_ENABLED", "true").lower() == "true"
TTS_VOICE = os.environ.get("TTS_VOICE", "zh-CN-XiaoxiaoNeural")
TTS_RATE = os.environ.get("TTS_RATE", "+0%")
TTS_VOLUME = os.environ.get("TTS_VOLUME", "+0%")

# ======================== 自动创建必要目录 ========================
for _dir in [
    RUNTIME_DIR,
    OUTPUT_DIR,
    FOLDER_PATH,
    SV_ENROLL_DIR,
    RAG_DOCS_DIR,
    RAG_INDEX_DIR,
    ASR_TRAINING_DATA_DIR,
    ASR_FINETUNE_OUTPUT_DIR,
]:
    os.makedirs(_dir, exist_ok=True)

# ======================== 辅助函数 ========================
def get_sensevoice_model_path():
    """获取 SenseVoice 模型路径，本地优先，否则使用 ModelScope ID 自动下载"""
    if os.path.exists(SENSEVOICE_MODEL_DIR):
        return SENSEVOICE_MODEL_DIR
    else:
        print(f"[INFO] 本地模型不存在: {SENSEVOICE_MODEL_DIR}")
        print(f"[INFO] 将从 ModelScope 自动下载: {SENSEVOICE_MODEL_ID}")
        return SENSEVOICE_MODEL_ID
