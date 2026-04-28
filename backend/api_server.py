# -*- coding: utf-8 -*-
"""
语音交互AI系统 - FastAPI 服务器
================================
提供 RESTful API 和 WebSocket 接口，封装现有模块供 Vue 3 前端调用。

API 端点：
    POST /api/chat     — 文字输入，SSE 流式响应
    POST /api/audio    — 上传音频文件，ASR + LLM 流式响应
    GET  /api/status   — 系统状态
    GET  /api/history  — 对话历史
    DELETE /api/history — 清空对话历史
    GET  /api/config   — 获取配置
    PUT  /api/config   — 更新配置
    WebSocket /ws/chat — 全双工流式对话

启动方式：
    python api_server.py
    或
    uvicorn api_server:app --host 0.0.0.0 --port 8000
"""

import asyncio
import base64
import io
import json
import os
import re
import sys
import subprocess
import tempfile
import threading
import time
import wave
from contextlib import asynccontextmanager
from typing import Optional

# 无效 token 模式：全是感叹号/空白
INVALID_TOKEN_PATTERN = re.compile(r'^[！\s]+$')

import edge_tts

from fastapi import FastAPI, WebSocket, WebSocketDisconnect, UploadFile, File, HTTPException
from fastapi.responses import StreamingResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

# ============================================================
#  配置加载（在其他模块之前）
# ============================================================

# 设置 HuggingFace 镜像
os.environ['HF_ENDPOINT'] = 'https://hf-mirror.com'

# --- 注册 FFmpeg 路径（通过 imageio-ffmpeg 提供） ---
try:
    import imageio_ffmpeg
    _ffmpeg_path = os.path.dirname(imageio_ffmpeg.get_ffmpeg_exe())
    if _ffmpeg_path not in os.environ.get('PATH', ''):
        os.environ['PATH'] = _ffmpeg_path + os.pathsep + os.environ.get('PATH', '')
        print(f"[FFmpeg] 已注册路径: {_ffmpeg_path}")
except ImportError:
    print("[WARNING] imageio-ffmpeg 未安装，音频格式转换可能受限")

from config import (
    API_KEY, API_BASE_URL, LLM_MODEL,
    LOCAL_LLM_BASE_URL, LOCAL_LLM_MODEL, FALLBACK_ENABLED,
    RAG_ENABLED, RAG_DOCS_DIR, RAG_INDEX_DIR,
    RAG_EMBEDDING_MODEL, RAG_CHUNK_SIZE, RAG_CHUNK_OVERLAP, RAG_TOP_K,
    TOOLS_ENABLED, ASR_CORRECTION_ENABLED,
    HOTWORDS_FILE, HOTWORDS_ENABLED,
    MEMORY_MAX_TOKENS, MEMORY_MAX_ROUNDS,
    LLM_TOTAL_BUDGET, LLM_OUTPUT_RESERVED,
    OUTPUT_DIR, get_sensevoice_model_path,
    TTS_ENABLED, TTS_VOICE, TTS_RATE, TTS_VOLUME,
)

# ============================================================
#  全局变量（模型和管理器实例）
# ============================================================

# 模型实例
model_senseVoice = None
llm_client = None
few_shot_evolver = None
profile_manager = None
rag_manager = None
toolbox = None
interruption_mgr = None
asr_collector = None
finetune_scheduler = None

# 模型锁（保护 SenseVoice 推理）
_model_lock = threading.Lock()

# 热词
hotwords_str = ""


# ============================================================
#  对话历史管理
# ============================================================

class ChatHistory:
    """对话历史管理（内存版，用于 API 服务）"""
    
    def __init__(self, max_rounds: int = 50):
        self.max_rounds = max_rounds
        self.rounds = []
        self._lock = threading.Lock()
    
    def add(self, user_input: str, assistant_output: str):
        """添加一轮对话"""
        with self._lock:
            self.rounds.append({
                "role": "user",
                "content": user_input,
            })
            self.rounds.append({
                "role": "assistant", 
                "content": assistant_output,
            })
            # 限制轮数
            while len(self.rounds) > self.max_rounds * 2:
                self.rounds.pop(0)
                self.rounds.pop(0)
    
    def get_messages(self, max_tokens: int = 4096) -> list:
        """获取历史消息（基于 token 预算裁剪）"""
        with self._lock:
            messages = []
            used = 0
            # 从最新开始向前取
            for i in range(len(self.rounds) - 1, -1, -2):
                if i < 1:
                    break
                user_msg = self.rounds[i - 1]
                assistant_msg = self.rounds[i]
                cost = self._estimate_tokens(user_msg["content"]) + self._estimate_tokens(assistant_msg["content"])
                if used + cost > max_tokens:
                    break
                messages.insert(0, assistant_msg)
                messages.insert(0, user_msg)
                used += cost
            return messages
    
    def get_all(self) -> list:
        """获取所有历史"""
        with self._lock:
            return list(self.rounds)
    
    def clear(self):
        """清空历史"""
        with self._lock:
            self.rounds = []
    
    @staticmethod
    def _estimate_tokens(text: str) -> int:
        """粗估 token 数"""
        if not text:
            return 0
        cn_chars = sum(1 for c in text if '\u4e00' <= c <= '\u9fff')
        other_chars = len(text) - cn_chars
        return int(cn_chars * 2 + other_chars * 0.5)


chat_history = ChatHistory(max_rounds=MEMORY_MAX_ROUNDS)


# ============================================================
#  热词加载
# ============================================================

def load_hotwords(filepath: str) -> str:
    """从热词文件加载热词列表"""
    if not os.path.exists(filepath):
        return ""
    words = []
    try:
        with open(filepath, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                words.append(line)
    except Exception as e:
        print(f"[热词] 加载失败: {e}")
    return " ".join(words)


# ============================================================
#  模型初始化
# ============================================================

def initialize_models():
    """初始化所有模型和管理器（容错模式：单个模块失败不影响服务启动）"""
    global model_senseVoice, llm_client, few_shot_evolver, profile_manager
    global rag_manager, toolbox, interruption_mgr, asr_collector, finetune_scheduler
    global hotwords_str
    
    print("=" * 60)
    print("正在加载模型...")
    print("=" * 60)
    
    # 记录各模块加载状态
    load_status = {
        "sensevoice": False,
        "llm_client": False,
        "few_shot_evolver": False,
        "profile_manager": False,
        "rag_manager": False,
        "toolbox": False,
        "interruption_mgr": False,
        "asr_training": False,
    }
    
    # --- 1. SenseVoice ASR 模型 ---
    print("[1/9] 加载 SenseVoice 语音识别模型...")
    try:
        from funasr import AutoModel
        model_dir = get_sensevoice_model_path()
        model_senseVoice = AutoModel(model=model_dir, trust_remote_code=True)
        print("     SenseVoice 加载完成")
        load_status["sensevoice"] = True
    except Exception as e:
        print(f"[WARNING] SenseVoice ASR 模型加载失败，ASR 功能不可用: {e}")
        model_senseVoice = None
    
    # --- 2. LLM API 客户端 ---
    print("[2/9] 初始化 LLM API 客户端...")
    try:
        from openai import OpenAI
        llm_client = OpenAI(
            api_key=API_KEY,
            base_url=API_BASE_URL,
        )
        print(f"     LLM API 已就绪 (模型: {LLM_MODEL})")
        load_status["llm_client"] = True
    except Exception as e:
        print(f"[WARNING] LLM API 客户端初始化失败，LLM 功能不可用: {e}")
        llm_client = None
    
    # --- 3. Few-shot 迭代器 ---
    print("[3/9] 初始化 Few-shot 自我迭代器...")
    try:
        from persona_manager import FewShotEvolver
        few_shot_evolver = FewShotEvolver()
        print("     Few-shot 迭代器已就绪")
        load_status["few_shot_evolver"] = True
    except Exception as e:
        print(f"[WARNING] Few-shot 迭代器初始化失败: {e}")
        few_shot_evolver = None
    
    # --- 4. 用户画像管理器 ---
    print("[4/9] 初始化画像管理器...")
    try:
        from profile_manager import UserProfileManager
        profile_manager = UserProfileManager()
        print("     画像管理器已就绪")
        load_status["profile_manager"] = True
    except Exception as e:
        print(f"[WARNING] 画像管理器初始化失败: {e}")
        profile_manager = None
    
    # --- 5. RAG 管理器 ---
    if RAG_ENABLED:
        print("[5/9] 初始化 RAG 检索模块...")
        try:
            from rag_manager import RAGManager
            rag_manager = RAGManager(
                docs_dir=RAG_DOCS_DIR,
                index_dir=RAG_INDEX_DIR,
                api_key=API_KEY,
                api_base_url=API_BASE_URL,
                embedding_model=RAG_EMBEDDING_MODEL,
                chunk_size=RAG_CHUNK_SIZE,
                chunk_overlap=RAG_CHUNK_OVERLAP,
                top_k=RAG_TOP_K,
            )
            if rag_manager.load_index():
                stats = rag_manager.get_stats()
                print(f"     RAG 就绪: {stats['vectors']} 条向量")
                load_status["rag_manager"] = True
            else:
                print("     [提示] RAG 索引未构建")
                load_status["rag_manager"] = True  # 索引未构建但模块本身正常
        except Exception as e:
            print(f"[WARNING] RAG 检索模块初始化失败: {e}")
            rag_manager = None
    else:
        print("[5/9] RAG 已关闭")
        load_status["rag_manager"] = True  # 已禁用视为正常
    
    # --- 6. 智能工具箱 ---
    if TOOLS_ENABLED:
        print("[6/9] 初始化智能工具箱...")
        try:
            from tool_manager import SmartToolbox
            if llm_client is not None:
                toolbox = SmartToolbox(
                    llm_client, LLM_MODEL,
                    rag_manager=rag_manager,
                    api_key=API_KEY,
                    api_base=API_BASE_URL,
                )
                print("     工具箱已就绪")
                load_status["toolbox"] = True
            else:
                print("     [WARNING] 工具箱初始化跳过（依赖 LLM 客户端不可用）")
                toolbox = None
        except Exception as e:
            print(f"[WARNING] 智能工具箱初始化失败: {e}")
            toolbox = None
    else:
        print("[6/9] 智能工具箱已关闭")
        load_status["toolbox"] = True  # 已禁用视为正常
    
    # --- 7. 打断管理器 ---
    print("[7/9] 初始化打断管理器...")
    try:
        from interruption_manager import InterruptionManager
        interruption_mgr = InterruptionManager()
        print("     打断管理器已就绪")
        load_status["interruption_mgr"] = True
    except Exception as e:
        print(f"[WARNING] 打断管理器初始化失败: {e}")
        interruption_mgr = None
    
    # --- 8. ASR 训练模块 ---
    print("[8/9] 初始化 ASR 训练模块...")
    try:
        from asr_training_collector import ASRTrainingCollector
        from asr_finetune_scheduler import ASRFinetuneScheduler
        asr_collector = ASRTrainingCollector()
        
        def reload_sensevoice_model(new_model_path):
            global model_senseVoice
            try:
                from funasr import AutoModel
                with _model_lock:
                    model_senseVoice = AutoModel(model=new_model_path, trust_remote_code=True)
            except Exception as e:
                print(f"[WARNING] SenseVoice 模型热重载失败: {e}")
        
        finetune_scheduler = ASRFinetuneScheduler(
            collector=asr_collector,
            model_reload_callback=reload_sensevoice_model,
        )
        finetune_scheduler.start()
        print("     ASR 训练模块已就绪")
        load_status["asr_training"] = True
    except Exception as e:
        print(f"[WARNING] ASR 训练模块初始化失败: {e}")
        asr_collector = None
        finetune_scheduler = None
    
    # --- 9. TTS 模块（Edge TTS 无需预加载） ---
    print("[9/9] TTS 模块状态...")
    if TTS_ENABLED:
        print(f"     TTS 已启用 (edge_tts, 语音: {TTS_VOICE})")
    else:
        print("     TTS 已禁用")
    
    # --- 热词加载 ---
    if HOTWORDS_ENABLED:
        try:
            hotwords_str = load_hotwords(HOTWORDS_FILE)
            if hotwords_str:
                print(f"[热词] 已加载 {len(hotwords_str.split())} 个热词")
        except Exception as e:
            print(f"[WARNING] 热词加载失败: {e}")
            hotwords_str = ""
    
    # --- 汇总加载状态 ---
    print("=" * 60)
    success_count = sum(1 for v in load_status.values() if v)
    total_count = len(load_status)
    if success_count == total_count:
        print("所有模型加载完成！")
    else:
        failed_modules = [k for k, v in load_status.items() if not v]
        print(f"模型加载完成（{success_count}/{total_count}），以下模块不可用: {', '.join(failed_modules)}")
        print("服务将以降级模式启动，不可用功能将返回错误提示")
    print("=" * 60)


# ============================================================
#  ASR 处理
# ============================================================

async def process_audio(audio_path: str) -> dict:
    """
    处理音频文件，返回 ASR 识别结果
    
    返回:
        dict: {"text": "识别文本", "emotion_tags": ["笑声", ...], "raw_text": "原始输出"}
    
    Raises:
        HTTPException: 当 ASR 模型不可用时抛出 503 错误
    """
    global model_senseVoice, hotwords_str
    
    # 检查 ASR 模型是否可用
    if model_senseVoice is None:
        raise HTTPException(
            status_code=503,
            detail="ASR 服务暂不可用：SenseVoice 模型未能成功加载。请检查模型配置或联系管理员。"
        )
    
    # ===== 用 ffmpeg 将音频转为 16kHz 单声道 WAV（兼容 WebM/Opus 等格式） =====
    wav_path = audio_path.rsplit('.', 1)[0] + '_converted.wav'
    try:
        ffmpeg_cmd = [
            'ffmpeg', '-y',           # 覆盖输出
            '-i', audio_path,         # 输入文件
            '-ar', '16000',           # 采样率 16kHz
            '-ac', '1',               # 单声道
            '-sample_fmt', 's16',     # 16bit PCM
            '-f', 'wav',              # WAV 格式
            wav_path                  # 输出文件
        ]
        result = subprocess.run(
            ffmpeg_cmd, 
            capture_output=True, 
            timeout=30,
            text=True
        )
        if result.returncode == 0 and os.path.exists(wav_path):
            # 转换成功，使用转换后的文件
            try:
                os.unlink(audio_path)  # 删除原始文件
            except:
                pass
            audio_path = wav_path
            print(f"[ASR] 音频已转换为 WAV: {wav_path}")
        else:
            # 打印完整错误信息用于调试
            stderr_lines = result.stderr.strip().split('\n') if result.stderr else []
            error_lines = [l for l in stderr_lines if not l.startswith('  ') and 'version' not in l.lower() and 'copyright' not in l.lower() and 'built with' not in l.lower() and 'configuration' not in l.lower() and 'lib' not in l.lower()]
            print(f"[WARNING] ffmpeg 转换失败 (rc={result.returncode}), cmd: {' '.join(ffmpeg_cmd)}")
            print(f"[WARNING] ffmpeg error: {'; '.join(error_lines[-5:]) if error_lines else result.stderr[-500:]}")
            # 转换失败，尝试用原始文件继续
    except FileNotFoundError:
        print("[WARNING] ffmpeg 未找到，跳过音频转换")
    except Exception as e:
        print(f"[WARNING] 音频转换异常: {e}")
    # ===== 格式转换结束 =====
    
    def _asr_inference():
        generate_kwargs = dict(
            input=audio_path,
            cache={},
            language="auto",
            use_itn=False,
        )
        if HOTWORDS_ENABLED and hotwords_str:
            generate_kwargs["hotword"] = hotwords_str
        
        with _model_lock:
            try:
                res = model_senseVoice.generate(**generate_kwargs)
            except TypeError:
                if "hotword" in generate_kwargs:
                    generate_kwargs.pop("hotword")
                    res = model_senseVoice.generate(**generate_kwargs)
                else:
                    raise
        
        raw_text = res[0]['text']
        
        # 提取情感标签
        emotion_tags = []
        if "<|laugh|>" in raw_text or "[laugh]" in raw_text:
            emotion_tags.append("笑声")
        if "<|sigh|>" in raw_text or "[sigh]" in raw_text:
            emotion_tags.append("叹气")
        if "<|cough|>" in raw_text or "[cough]" in raw_text:
            emotion_tags.append("咳嗽")
        if "<|cry|>" in raw_text or "[cry]" in raw_text:
            emotion_tags.append("哭泣")
        
        # 清理特殊标签
        text = re.sub(r'<\|.*?\|>', '', raw_text)
        text = text.replace(">", "").strip()
        
        return {"text": text, "emotion_tags": emotion_tags, "raw_text": raw_text}
    
    # 在线程池中执行同步 ASR
    try:
        result = await asyncio.to_thread(_asr_inference)
    finally:
        # 清理音频文件（无论是原始文件还是转换后的文件）
        try:
            if os.path.exists(audio_path):
                os.unlink(audio_path)
        except:
            pass
    return result


# ============================================================
#  核心对话处理
# ============================================================

async def process_chat(
    text: str,
    intent: Optional[str] = None,
    skip_tools: bool = False,
):
    """
    核心对话处理函数（异步生成器，流式输出）
    
    参数:
        text: 用户输入文本
        intent: 指定意图（可选，默认自动分类）
        skip_tools: 是否跳过工具执行
    
    Yields:
        dict: SSE 事件数据
            {"type": "intent", "intent": "chat", "tool": "none"}
            {"type": "token", "content": "你"}
            {"type": "done", "full_text": "完整回复"}
    """
    global toolbox, rag_manager, few_shot_evolver, profile_manager, interruption_mgr
    
    from persona_manager import build_messages, get_persona_name, estimate_messages_tokens
    from tool_manager import SmartToolbox, classify_intent_and_tool
    from rag_manager import format_rag_context
    
    prompt_tmp = text
    corrected_text = None
    done_sent = False  # 标志位：确保 done 事件只发送一次
    
    # 后台任务异常处理回调
    def _bg_task_done(task_obj, name):
        """后台任务完成回调"""
        if task_obj.cancelled():
            return
        exc = task_obj.exception()
        if exc:
            print(f"[Error] 后台任务 '{name}' 失败: {exc}")
    
    # ========== Phase 1: 意图分类 + RAG 检索 并行执行（带超时保护）==========
    t_phase1_start = time.time()
    
    # 定义意图分类任务
    async def _async_classify():
        def _classify():
            if toolbox is not None:
                return toolbox.classify_and_route(prompt_tmp)
            else:
                return classify_intent_and_tool(llm_client, LLM_MODEL, prompt_tmp)
        return await asyncio.to_thread(_classify)
    
    # 定义 RAG 检索任务（仅依赖 prompt_tmp，不依赖意图分类结果）
    async def _async_rag_retrieve():
        if rag_manager is not None and rag_manager.is_index_ready():
            def _rag():
                retrieved = rag_manager.retrieve(prompt_tmp)
                return format_rag_context(retrieved)
            return await asyncio.to_thread(_rag)
        return ''
    
    # 创建任务并分别设置超时（BUG #1 修复）
    classify_task = asyncio.create_task(_async_classify())
    rag_task = asyncio.create_task(_async_rag_retrieve())
    
    # 先等意图分类完成（关键路径，最多 10 秒）
    try:
        classify_result = await asyncio.wait_for(classify_task, timeout=10.0)
    except asyncio.TimeoutError:
        print("[Error] 意图分类超时 (10s)")
        classify_result = ("chat", "none", None)
    except Exception as e:
        print(f"[Error] 意图分类失败: {e}")
        classify_result = ("chat", "none", None)
    
    # RAG 不是关键路径，给 3 秒超时，超时就尝试网络检索 fallback
    try:
        rag_context_str = await asyncio.wait_for(rag_task, timeout=3.0)
    except asyncio.TimeoutError:
        print("[Warning] RAG 检索超时 (3s), 尝试网络检索 fallback")
        rag_task.cancel()  # 取消后台任务
        # 尝试用网络检索工具作为 fallback
        try:
            if toolbox is not None:
                fallback_result = await asyncio.wait_for(
                    asyncio.to_thread(toolbox.execute, "news", prompt_tmp),
                    timeout=5.0  # 网络检索给 5 秒
                )
                if fallback_result and isinstance(fallback_result, str):
                    cleaned = fallback_result.strip()
                    if cleaned and len(cleaned) > 10:
                        # 检查是否包含过多特殊字符（超过60%则认为异常数据）
                        special_count = sum(
                            1 for c in cleaned 
                            if not (c.isalnum() or c.isspace() or '\u4e00' <= c <= '\u9fff' or c in "，。！？；：、""''（）")
                        )
                        if len(cleaned) > 0 and special_count / len(cleaned) < 0.6:
                            rag_context_str = f"[网络检索结果]\n{cleaned[:1000]}"
                            print(f"[Info] 网络检索 fallback 成功，获取到 {len(cleaned)} 字符")
                        else:
                            rag_context_str = ''
                            print(f"[Warning] 网络检索返回异常数据（特殊字符占比: {special_count/len(cleaned):.1%}），跳过")
                    else:
                        rag_context_str = ''
                        print("[Warning] 网络检索 fallback 无结果或结果过短")
                else:
                    rag_context_str = ''
            else:
                rag_context_str = ''
        except Exception as fallback_e:
            print(f"[Warning] 网络检索 fallback 也失败: {fallback_e}")
            rag_context_str = ''
    except Exception as e:
        print(f"[Error] RAG 检索失败: {e}")
        rag_context_str = ''
    
    # 解包并验证意图分类结果（BUG #2 修复）
    try:
        if not isinstance(classify_result, tuple) or len(classify_result) != 3:
            raise ValueError(f"分类返回值格式错误: {type(classify_result)}")
        detected_intent, tool_name, corrected_text = classify_result
        valid_intents = {"chat", "finance", "auto"}
        valid_tools = {"none", "news", "calc", "plan", "follow"}
        if detected_intent not in valid_intents:
            print(f"[Warning] 非法 intent: '{detected_intent}', 回退为 'chat'")
            detected_intent = "chat"
        if tool_name not in valid_tools:
            print(f"[Warning] 非法 tool: '{tool_name}', 回退为 'none'")
            tool_name = "none"
    except (TypeError, ValueError) as e:
        print(f"[Error] classify 结果解包失败: {e}")
        detected_intent, tool_name, corrected_text = "chat", "none", None
    
    if toolbox is None:
        tool_name = "none"
    
    # 使用指定意图或检测到的意图
    final_intent = intent if intent and intent in ("chat", "finance", "auto") else detected_intent
    
    # ASR 纠错（在 yield 之前处理）
    if ASR_CORRECTION_ENABLED and corrected_text:
        prompt_tmp = corrected_text
    
    persona_name = get_persona_name(final_intent)
    
    t_phase1_end = time.time()
    print(f'[Perf] Phase 1 (classify + RAG) took {t_phase1_end - t_phase1_start:.3f}s')
    
    # 发送意图分类结果（在 Phase 2 之前，让前端更快显示分类结果）
    yield {"type": "intent", "intent": final_intent, "tool": tool_name, "persona": persona_name}
    
    # ========== Phase 2: 打断管理器 + 工具执行 并行执行（带心跳保活） ==========
    t_phase2_start = time.time()
    
    # 定义打断管理器任务
    async def _async_interruption():
        if interruption_mgr:
            await asyncio.to_thread(
                interruption_mgr.process_pending_penalty,
                prompt_tmp, final_intent, llm_client, LLM_MODEL
            )
        return None
    
    # 定义工具执行任务
    async def _async_tool_execute():
        if not skip_tools and tool_name != "none" and toolbox is not None:
            def _execute():
                raw_result = toolbox.execute(tool_name, prompt_tmp)
                return SmartToolbox.format_tool_result(tool_name, raw_result)
            return await asyncio.to_thread(_execute)
        return ''
    
    # 使用 asyncio.wait 实现心跳保活（每10秒发送心跳，防止前端 SSE 超时）
    interruption_task = asyncio.create_task(_async_interruption())
    tool_task = asyncio.create_task(_async_tool_execute())
    
    pending = {interruption_task, tool_task}
    while pending:
        done, pending = await asyncio.wait(pending, timeout=10.0)
        if pending:
            # 仍有任务在执行，发送心跳保活
            yield {"type": "heartbeat", "message": "工具执行中..."}
            print(f'[Perf] Phase 2 heartbeat - still waiting for {len(pending)} tasks')
    
    # 获取结果（BUG #4 修复：使用 task.done() 而非 cancelled()）
    interruption_result = None
    tool_result_str = ''
    
    if interruption_task.done():
        try:
            interruption_result = interruption_task.result()
        except Exception as e:
            print(f'[Error] 打断管理器处理失败: {e}')
    
    if tool_task.done():
        try:
            tool_result_str = tool_task.result() or ''
        except Exception as e:
            print(f'[Error] 工具执行失败: {e}')
            tool_result_str = ''
    
    # BUG #5 修复：变量类型安全检查
    if not isinstance(rag_context_str, str):
        rag_context_str = ''
    if not isinstance(tool_result_str, str):
        tool_result_str = ''
    
    t_phase2_end = time.time()
    print(f'[Perf] Phase 2 (interruption + tool) took {t_phase2_end - t_phase2_start:.3f}s')
    
    # 如果执行了工具，发送工具结果事件
    if tool_result_str:
        yield {"type": "tool_result", "tool": tool_name, "result": tool_result_str[:500]}
    
    # Step 4: 构建消息
    crystal_rules = ""
    length_hint = ""
    user_profile_str = ""
    
    if interruption_mgr:
        crystal_rules = interruption_mgr.get_crystal_rules_prompt(final_intent)
        length_hint = interruption_mgr.get_dynamic_length_hint(final_intent)
    if profile_manager:
        user_profile_str = profile_manager.get_profile_str()
    
    # 计算历史对话预算
    fixed_messages = build_messages(
        final_intent, prompt_tmp,
        history_messages=[],
        evolver=few_shot_evolver,
        rag_context=rag_context_str,
        tool_result=tool_result_str,
        interruption_rules=crystal_rules,
        length_hint=length_hint,
        user_profile=user_profile_str,
    )
    fixed_cost = estimate_messages_tokens(fixed_messages)
    history_budget = LLM_TOTAL_BUDGET - LLM_OUTPUT_RESERVED - fixed_cost
    
    history_messages = chat_history.get_messages(max_tokens=max(history_budget, 512))
    
    messages = build_messages(
        final_intent, prompt_tmp,
        history_messages=history_messages,
        evolver=few_shot_evolver,
        rag_context=rag_context_str,
        tool_result=tool_result_str,
        interruption_rules=crystal_rules,
        length_hint=length_hint,
        user_profile=user_profile_str,
    )
    
    # Step 5: 流式调用 LLM
    full_text = ""
    
    # 根据意图动态设置 max_tokens（车载语音场景需要短回复）
    INTENT_MAX_TOKENS = {
        "chat": 80,      # 闲聊：~50字
        "finance": 200,  # 金融：~100字
        "auto": 200,     # 汽车：~100字
    }
    max_tokens = INTENT_MAX_TOKENS.get(final_intent, 150)
    
    def _create_stream():
        from openai import OpenAI
        try:
            return llm_client.chat.completions.create(
                model=LLM_MODEL,
                messages=messages,
                max_tokens=max_tokens,
                stream=True,
                timeout=30.0,
            )
        except Exception as api_e:
            if FALLBACK_ENABLED:
                fallback_client = OpenAI(
                    api_key="ollama",
                    base_url=LOCAL_LLM_BASE_URL
                )
                # BUG #6 修复：fallback LLM 也设置超时
                return fallback_client.chat.completions.create(
                    model=LOCAL_LLM_MODEL,
                    messages=messages,
                    max_tokens=max_tokens,
                    stream=True,
                    timeout=30.0,
                )
            raise api_e
    
    try:
        stream = await asyncio.to_thread(_create_stream)
        
        # BUG #3 修复：每个 chunk 添加异常保护
        for chunk in stream:
            try:
                delta = chunk.choices[0].delta
                if delta.content:
                    token = delta.content
                    
                    # 过滤异常 token：全是感叹号/空白
                    if len(token) > 2 and INVALID_TOKEN_PATTERN.match(token):
                        print(f"[Warning] 检测到异常token（全是感叹号），跳过")
                        continue
                    
                    # 截断超长 token
                    if len(token) > 100:
                        token = token[:100]
                    
                    full_text += token
                    yield {"type": "token", "content": token}
            except Exception as chunk_e:
                print(f"[Error] 处理 LLM chunk 失败: {chunk_e}")
                continue  # 跳过坏 chunk，继续读取
        
    except Exception as e:
        error_msg = f"LLM 调用失败: {str(e)}"
        print(f"[Error] {error_msg}")
        yield {"type": "error", "message": error_msg}
        if not full_text:
            full_text = "抱歉，我暂时无法回答，请稍后再试。"
    
    # Step 6: 后处理
    if full_text:
        chat_history.add(text, full_text)
        
        # 异步更新用户画像（BUG #7 修复：添加异常回调）
        if profile_manager:
            t = asyncio.create_task(asyncio.to_thread(
                profile_manager.async_update_profile,
                llm_client, LLM_MODEL, text, full_text
            ))
            t.add_done_callback(lambda t: _bg_task_done(t, "画像更新"))
        
        # 异步评估 few-shot（BUG #7 修复：添加异常回调）
        if few_shot_evolver:
            t = asyncio.create_task(asyncio.to_thread(
                few_shot_evolver.evaluate_and_learn,
                llm_client, LLM_MODEL, final_intent, text, full_text
            ))
            t.add_done_callback(lambda t: _bg_task_done(t, "Few-shot评估"))
    
    # BUG #3 修复：确保 done 事件始终发送
    if not done_sent:
        yield {"type": "done", "full_text": full_text, "tts_enabled": TTS_ENABLED}
        done_sent = True


# ============================================================
#  FastAPI 应用
# ============================================================

@asynccontextmanager
async def lifespan(app: FastAPI):
    """应用生命周期管理"""
    # Startup
    print("[API Server] 正在初始化模型...")
    await asyncio.to_thread(initialize_models)
    print("[API Server] 初始化完成！")
    yield
    # Shutdown
    print("[API Server] 正在关闭...")
    if finetune_scheduler:
        finetune_scheduler.stop()
    print("[API Server] 已关闭")


app = FastAPI(
    title="语音交互AI系统",
    description="提供文字/语音对话、RAG检索、工具执行等功能的 API 服务",
    version="1.0.0",
    lifespan=lifespan,
)

# CORS 中间件
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://localhost:5174",
        "http://localhost:5175",
        "http://127.0.0.1:5173",
        "http://127.0.0.1:5174",
        "http://127.0.0.1:5175",
        "file://",
    ],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ============================================================
#  请求/响应模型
# ============================================================

class ChatRequest(BaseModel):
    text: str
    intent: Optional[str] = None  # "auto", "chat", "finance", "auto"


class ConfigUpdateRequest(BaseModel):
    key: str
    value: str


class TTSRequest(BaseModel):
    text: str
    voice: Optional[str] = None
    rate: Optional[str] = None
    volume: Optional[str] = None


# ============================================================
#  API 端点
# ============================================================

@app.get("/api/status")
async def get_status():
    """获取系统状态"""
    # 各模块状态：running（正常运行）、unavailable（加载失败）、disabled（已禁用）
    modules = {
        "sensevoice": "running" if model_senseVoice is not None else "unavailable",
        "llm_client": "running" if llm_client is not None else "unavailable",
        "rag_manager": (
            "running" if (rag_manager is not None and rag_manager.is_index_ready())
            else ("unavailable" if RAG_ENABLED else "disabled")
        ),
        "toolbox": (
            "running" if toolbox is not None
            else ("unavailable" if TOOLS_ENABLED else "disabled")
        ),
        "profile_manager": "running" if profile_manager is not None else "unavailable",
        "interruption_manager": "running" if interruption_mgr is not None else "unavailable",
        "few_shot_evolver": "running" if few_shot_evolver is not None else "unavailable",
        "asr_training": "running" if (asr_collector is not None and finetune_scheduler is not None) else "unavailable",
    }
    
    # 核心模块状态判断
    core_modules_ok = (
        modules["llm_client"] == "running"  # LLM 是核心
    )
    
    # 计算整体状态
    running_count = sum(1 for v in modules.values() if v == "running")
    unavailable_count = sum(1 for v in modules.values() if v == "unavailable")
    
    if unavailable_count == 0:
        overall_status = "ready"
    elif core_modules_ok:
        overall_status = "partial"
    else:
        overall_status = "degraded"
    
    rag_stats = None
    if rag_manager and rag_manager.is_index_ready():
        rag_stats = rag_manager.get_stats()
    
    tool_cache_stats = None
    if toolbox:
        tool_cache_stats = toolbox.get_cache_stats()
    
    return {
        "status": overall_status,
        "models": {
            "asr": {
                "name": "SenseVoice",
                "status": modules["sensevoice"],
            },
            "llm": {
                "name": LLM_MODEL,
                "status": modules["llm_client"],
            },
        },
        "modules": modules,
        "rag_stats": rag_stats,
        "tool_cache_stats": tool_cache_stats,
        "history_count": len(chat_history.rounds) // 2,
        "tts": {
            "status": "running" if TTS_ENABLED else "disabled",
            "voice": TTS_VOICE,
            "type": "edge_tts"
        },
        "summary": {
            "running": running_count,
            "unavailable": unavailable_count,
        }
    }


@app.post("/api/chat")
async def chat(request: ChatRequest):
    """
    文字对话接口，SSE 流式响应
    """
    if not request.text or not request.text.strip():
        raise HTTPException(status_code=400, detail="text 不能为空")
    
    async def generate():
        async for event in process_chat(request.text, request.intent):
            yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
    
    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@app.post("/api/audio")
async def audio_chat(file: UploadFile = File(...)):
    """
    音频对话接口，先 ASR 识别再 LLM 流式响应
    """
    # 检查 ASR 模型是否可用（在进入流式响应之前检查）
    if model_senseVoice is None:
        raise HTTPException(
            status_code=503,
            detail="ASR 服务暂不可用：SenseVoice 模型未能成功加载。请使用文字对话接口 /api/chat 或联系管理员。"
        )
    
    # 保存临时文件
    suffix = os.path.splitext(file.filename)[1] if file.filename else ".wav"
    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix, dir=OUTPUT_DIR) as tmp:
        content = await file.read()
        tmp.write(content)
        tmp_path = tmp.name
    
    async def generate():
        try:
            # ASR 识别
            asr_result = await process_audio(tmp_path)
            yield f"data: {json.dumps({'type': 'asr_result', 'text': asr_result['text'], 'emotion_tags': asr_result['emotion_tags']}, ensure_ascii=False)}\n\n"
            
            if not asr_result['text'].strip():
                yield f"data: {json.dumps({'type': 'error', 'message': '未识别到有效语音'}, ensure_ascii=False)}\n\n"
                return
            
            # 添加情感标签
            user_text = asr_result['text']
            if asr_result['emotion_tags']:
                user_text = f"[系统提示：用户刚刚发出了{'、'.join(asr_result['emotion_tags'])}的声音] " + user_text
            
            # LLM 对话
            async for event in process_chat(user_text):
                yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
        
        except HTTPException as e:
            # 处理 HTTPException，转换为 SSE 错误消息
            yield f"data: {json.dumps({'type': 'error', 'message': e.detail}, ensure_ascii=False)}\n\n"
        
        except Exception as e:
            # 处理其他异常
            yield f"data: {json.dumps({'type': 'error', 'message': f'音频处理失败: {str(e)}'}, ensure_ascii=False)}\n\n"
        
        finally:
            # 清理临时文件
            try:
                os.unlink(tmp_path)
            except:
                pass
    
    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@app.get("/api/history")
async def get_history():
    """获取对话历史"""
    return chat_history.get_all()


@app.delete("/api/history")
async def clear_history():
    """清空对话历史"""
    chat_history.clear()
    return {"status": "ok", "message": "对话历史已清空"}


@app.get("/api/config")
async def get_config():
    """获取配置"""
    return {
        "llm_model": LLM_MODEL,
        "api_base_url": API_BASE_URL,
        "rag_enabled": RAG_ENABLED,
        "tools_enabled": TOOLS_ENABLED,
        "hotwords_enabled": HOTWORDS_ENABLED,
        "asr_correction_enabled": ASR_CORRECTION_ENABLED,
        "fallback_enabled": FALLBACK_ENABLED,
        "memory_max_tokens": MEMORY_MAX_TOKENS,
        "memory_max_rounds": MEMORY_MAX_ROUNDS,
        "rag_top_k": RAG_TOP_K,
    }


@app.put("/api/config")
async def update_config(request: ConfigUpdateRequest):
    """
    更新配置（注意：部分配置需要重启才能生效）
    """
    # 目前仅支持运行时可修改的配置
    # 完整的配置修改需要直接编辑 config.py 并重启服务
    return {
        "status": "warning",
        "message": "运行时配置修改功能有限，大部分配置需要修改 config.py 并重启服务",
    }


@app.post("/api/tts")
async def text_to_speech(request: TTSRequest):
    """Edge TTS 语音合成接口"""
    if not TTS_ENABLED:
        raise HTTPException(status_code=503, detail="TTS service is disabled")
    
    voice = request.voice or TTS_VOICE
    rate = request.rate or TTS_RATE
    volume = request.volume or TTS_VOLUME
    
    # 限制文本长度，防止滥用
    text = request.text[:2000] if len(request.text) > 2000 else request.text
    
    if not text.strip():
        raise HTTPException(status_code=400, detail="Text cannot be empty")
    
    async def generate_audio():
        communicate = edge_tts.Communicate(text, voice, rate=rate, volume=volume)
        async for chunk in communicate.stream():
            if chunk["type"] == "audio":
                yield chunk["data"]
    
    return StreamingResponse(
        generate_audio(),
        media_type="audio/mpeg",
        headers={"Content-Disposition": "inline; filename=tts_output.mp3"}
    )


# ============================================================
#  WebSocket 端点
# ============================================================

@app.websocket("/ws/chat")
async def websocket_chat(websocket: WebSocket):
    """
    WebSocket 全双工对话
    
    客户端发送:
        {"type": "text", "content": "用户输入"}
        {"type": "audio", "data": "base64编码的音频"}
    
    服务端推送:
        {"type": "asr_result", "text": "..."}
        {"type": "intent", "intent": "chat", "tool": "none"}
        {"type": "token", "content": "..."}
        {"type": "done", "full_text": "..."}
        {"type": "error", "message": "..."}
    """
    await websocket.accept()
    
    try:
        while True:
            data = await websocket.receive_json()
            msg_type = data.get("type")
            
            if msg_type == "text":
                content = data.get("content", "").strip()
                if not content:
                    await websocket.send_json({"type": "error", "message": "内容不能为空"})
                    continue
                
                async for event in process_chat(content):
                    await websocket.send_json(event)
            
            elif msg_type == "audio":
                audio_b64 = data.get("data", "")
                if not audio_b64:
                    await websocket.send_json({"type": "error", "message": "音频数据为空"})
                    continue
                
                # 检查 ASR 模型是否可用
                if model_senseVoice is None:
                    await websocket.send_json({
                        "type": "error",
                        "message": "ASR 服务暂不可用：SenseVoice 模型未能成功加载。请使用文字输入或联系管理员。"
                    })
                    continue
                
                # 解码并保存临时文件
                try:
                    audio_bytes = base64.b64decode(audio_b64)
                    with tempfile.NamedTemporaryFile(delete=False, suffix=".wav", dir=OUTPUT_DIR) as tmp:
                        tmp.write(audio_bytes)
                        tmp_path = tmp.name
                    
                    # ASR
                    asr_result = await process_audio(tmp_path)
                    await websocket.send_json({
                        "type": "asr_result",
                        "text": asr_result['text'],
                        "emotion_tags": asr_result['emotion_tags'],
                    })
                    
                    if asr_result['text'].strip():
                        user_text = asr_result['text']
                        if asr_result['emotion_tags']:
                            user_text = f"[系统提示：用户刚刚发出了{'、'.join(asr_result['emotion_tags'])}的声音] " + user_text
                        
                        async for event in process_chat(user_text):
                            await websocket.send_json(event)
                    
                    # 清理
                    try:
                        os.unlink(tmp_path)
                    except:
                        pass
                
                except HTTPException as e:
                    await websocket.send_json({"type": "error", "message": e.detail})
                
                except Exception as e:
                    await websocket.send_json({"type": "error", "message": f"音频处理失败: {e}"})
            
            elif msg_type == "ping":
                await websocket.send_json({"type": "pong"})
            
            else:
                await websocket.send_json({"type": "error", "message": f"未知消息类型: {msg_type}"})
    
    except WebSocketDisconnect:
        print("[WebSocket] 客户端断开连接")
    except Exception as e:
        print(f"[WebSocket] 错误: {e}")


# ============================================================
#  启动入口
# ============================================================

if __name__ == "__main__":
    import uvicorn
    
    print("=" * 60)
    print("  语音交互AI系统 - API Server")
    print("=" * 60)
    
    uvicorn.run(
        "api_server:app",
        host="127.0.0.1",
        port=8000,
        reload=False,
        log_level="info",
    )
