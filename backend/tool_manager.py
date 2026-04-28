# -*- coding: utf-8 -*-
"""
智能工具箱 (Smart Toolbox) v3 - 缓存 + 多轮追问 + 并行加速
================================================================
基于 LangChain 的三大工具能力：

    1. search_news      - 实时新闻搜索（DuckDuckGo）
    2. smart_compute    - 智能计算（eval优先，搞不定自动写码执行）
    3. FastPlanChain    - LangChain LCEL 并行规划执行（替代原串行版）

v3 新增：
    G. 工具结果 TTL 缓存（news=5min, calc=24h, plan=10min）
       → 相同查询直接返回缓存，零延迟
    H. 多轮追问支持（follow → LLM 补全查询 → 复用上轮工具）
       → "如果改成3万公里呢" 自动补全为完整查询

v2 优化（已保留）：
    A. 压缩 step/synth prompt → 每步 token 减半
    B. 预搜索结果截断 400 字符 → 控制 token 爆发
    C. 步骤上限 2~3 步 → 减少并发请求
    D. ChatOpenAI(max_retries=3) → 429 自动重试
    E. RunnableParallel + .batch(max_concurrency=4) → 全并行
    F. 强化 calc 路由 → 含数字运算一律走 calc

使用方法：
    toolbox = SmartToolbox(llm_client, model, rag_manager,
                           api_key=API_KEY, api_base=API_BASE_URL)
    intent, tool_name = toolbox.classify_and_route(user_input)
    if tool_name != "none":
        result = toolbox.execute(tool_name, user_input)
        formatted = toolbox.format_tool_result(tool_name, result)
"""

import ast
import io
import math
import re
import sys
import time as _time
import traceback

from langchain_core.tools import tool


# ============================================================
#  工具结果缓存（零外部依赖，自带 TTL 过期）
# ============================================================

class _TTLCache:
    """
    简易 TTL 缓存

    - 支持自动过期和容量控制
    - 无需 cachetools 等外部依赖
    """

    def __init__(self, maxsize=128, ttl=300):
        self._data = {}           # key → (value, timestamp)
        self._maxsize = maxsize
        self._ttl = ttl
        self.hits = 0
        self.misses = 0

    def get(self, key):
        """获取缓存值，过期返回 None"""
        if key in self._data:
            value, ts = self._data[key]
            if _time.time() - ts <= self._ttl:
                self.hits += 1
                return value
            del self._data[key]
        self.misses += 1
        return None

    def put(self, key, value):
        """写入缓存"""
        if len(self._data) >= self._maxsize and key not in self._data:
            oldest = min(self._data, key=lambda k: self._data[k][1])
            del self._data[oldest]
        self._data[key] = (value, _time.time())

    @property
    def size(self):
        return len(self._data)


# ============================================================
#  多轮追问：查询补全 Prompt
# ============================================================

_FOLLOW_UP_RESOLVE_PROMPT = (
    "用户上一轮的问题: {last_query}\n"
    "上一轮工具({last_tool})返回的关键结果: {last_result_short}\n\n"
    "用户现在追问: {current_input}\n\n"
    "请将追问补全为一个完整、独立的问题（可直接执行，不依赖上下文）。\n"
    "只输出补全后的问题，不要解释。"
)


# ============================================================
#  Tool 1: 实时新闻搜索
# ============================================================

@tool
def search_news(query: str) -> str:
    """搜索最新新闻和实时信息。当用户询问近期事件、时事热点、实时数据时使用。

    Args:
        query: 搜索关键词
    """
    try:
        try:
            from ddgs import DDGS
        except ImportError:
            from duckduckgo_search import DDGS

        with DDGS() as ddgs:
            results = list(ddgs.text(query, max_results=3, region="cn-zh"))

        if not results:
            return f"未找到关于「{query}」的相关新闻"

        formatted = []
        for i, r in enumerate(results, 1):
            title = r.get("title", "")
            body = r.get("body", "")
            formatted.append(f"[{i}] {title}\n{body}")
        return "\n\n".join(formatted)

    except ImportError:
        return "[错误] 未安装搜索库，请运行: pip install ddgs"
    except Exception as e:
        return f"[搜索失败] {e}"


# ============================================================
#  Tool 2: 智能计算（eval优先 → 搞不定自动写码执行）
# ============================================================

# 安全白名单：eval 允许的函数和常量
SAFE_MATH_NAMES = {
    "abs": abs, "round": round, "min": min, "max": max,
    "sum": sum, "len": len, "pow": pow, "int": int, "float": float,
    "sqrt": math.sqrt, "log": math.log, "log2": math.log2, "log10": math.log10,
    "sin": math.sin, "cos": math.cos, "tan": math.tan,
    "asin": math.asin, "acos": math.acos, "atan": math.atan,
    "pi": math.pi, "e": math.e, "inf": math.inf,
    "ceil": math.ceil, "floor": math.floor,
    "factorial": math.factorial, "gcd": math.gcd,
    "degrees": math.degrees, "radians": math.radians,
    "exp": math.exp,
    "True": True, "False": False,
}


def _try_direct_eval(expr):
    """尝试直接 eval 数学表达式（零 LLM 调用，毫秒级）"""
    try:
        tree = ast.parse(expr, mode='eval')
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                if isinstance(node.func, ast.Name):
                    if node.func.id not in SAFE_MATH_NAMES:
                        return None
                elif isinstance(node.func, ast.Attribute):
                    return None
        result = eval(expr, {"__builtins__": {}}, SAFE_MATH_NAMES)
        return result
    except Exception:
        return None


def _try_extract_expression(text):
    """从自然语言中提取可 eval 的数学表达式（无 LLM 调用）"""
    # 策略0: 整个文本直接 eval
    result = _try_direct_eval(text)
    if result is not None:
        return text, result

    candidates = set()

    # 策略1: 找出"数学味"的连续片段
    for m in re.finditer(r'[a-zA-Z_\d\.\+\-\*/\(\)\s%,]+', text):
        span = m.group().strip()
        if len(span) >= 3 and re.search(r'\d', span):
            candidates.add(span)

    # 策略2: 提取函数调用 factorial(10), sqrt(144)
    for m in re.finditer(r'[a-zA-Z_]+\([^)]+\)', text):
        candidates.add(m.group().strip())

    for candidate in sorted(candidates, key=len, reverse=True):
        if re.fullmatch(r'[\d\.\s]+', candidate):
            continue
        result = _try_direct_eval(candidate)
        if result is not None:
            return candidate, result

    return None, None


# 代码生成 Prompt
CODE_GEN_PROMPT = (
    "写一段 Python 代码解决以下计算/数据处理任务。\n\n"
    "规则:\n"
    "1. 只输出纯 Python 代码，不要 markdown 格式，不要解释\n"
    "2. 用 print() 输出最终结果\n"
    "3. 只用标准库: math, statistics, collections, itertools, json, re, datetime, decimal, random\n"
    "4. 不超过 25 行\n"
    "5. 禁止: open(), os, sys, subprocess, __import__, exec, eval, input\n\n"
    "任务: {task}"
)

# 沙箱允许的模块
SANDBOX_MODULES = {}
for _mod_name in ['math', 'statistics', 'collections', 'itertools',
                  'json', 're', 'datetime', 'decimal', 'fractions', 'random']:
    try:
        SANDBOX_MODULES[_mod_name] = __import__(_mod_name)
    except ImportError:
        pass

# 沙箱允许的内置函数
SANDBOX_BUILTINS = {
    'print': print, 'range': range, 'len': len, 'int': int, 'float': float,
    'str': str, 'list': list, 'dict': dict, 'set': set, 'tuple': tuple,
    'bool': bool, 'abs': abs, 'round': round, 'min': min, 'max': max,
    'sum': sum, 'sorted': sorted, 'reversed': reversed,
    'enumerate': enumerate, 'zip': zip, 'map': map, 'filter': filter,
    'isinstance': isinstance, 'type': type, 'format': format,
    'True': True, 'False': False, 'None': None,
}

# 危险关键词黑名单
DANGEROUS_PATTERNS = [
    'import os', 'import sys', 'import subprocess', 'import shutil',
    'import socket', 'import requests', 'import urllib',
    '__import__', 'exec(', 'eval(', 'compile(',
    'open(', 'input(', 'globals(', 'locals(',
    'getattr(', 'setattr(', 'delattr(',
]


def _safe_import(name, globals=None, locals=None, fromlist=(), level=0):
    """受限 import：只允许白名单中的标准库模块"""
    allowed = set(SANDBOX_MODULES.keys())
    if name not in allowed:
        raise ImportError(f"[安全限制] 不允许导入模块: {name}")
    return SANDBOX_MODULES[name]


def _sandbox_exec(code):
    """在受限沙箱中执行代码，捕获 stdout 输出"""
    old_stdout = sys.stdout
    sys.stdout = captured = io.StringIO()

    builtins_with_import = dict(SANDBOX_BUILTINS)
    builtins_with_import['__import__'] = _safe_import

    safe_globals = {"__builtins__": builtins_with_import}
    safe_globals.update(SANDBOX_MODULES)

    try:
        exec(code, safe_globals)
        output = captured.getvalue()
        if not output:
            return "(代码执行成功，但没有 print 输出)"
        return output.strip()
    except ImportError as e:
        return str(e)
    except Exception:
        return f"[运行时错误]\n{traceback.format_exc()}"
    finally:
        sys.stdout = old_stdout


def _code_compute(task, llm_client, model):
    """LLM 写代码 → 安全检查 → 沙箱执行"""
    try:
        response = llm_client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": CODE_GEN_PROMPT.format(task=task)}],
            max_tokens=500,
            temperature=0.1,
        )
        code = response.choices[0].message.content.strip()

        if code.startswith("```"):
            lines = code.split('\n')
            end = len(lines)
            for i in range(len(lines) - 1, 0, -1):
                if lines[i].strip() == '```':
                    end = i
                    break
            code = '\n'.join(lines[1:end])

        for pattern in DANGEROUS_PATTERNS:
            if pattern in code:
                return f"[安全限制] 代码包含危险操作: {pattern}"

        output = _sandbox_exec(code)
        print(f"[工具-编程] 生成 {len(code.splitlines())} 行代码，已执行")
        return f"[编程计算]\n{code}\n\n[执行结果]\n{output}"

    except Exception as e:
        return f"[编程执行失败] {e}"


@tool
def smart_compute(expression_or_task: str) -> str:
    """智能计算工具：先尝试直接数学计算，搞不定则自动编程解决。

    Args:
        expression_or_task: 数学表达式或计算任务描述
    """
    return "[需要通过 SmartToolbox.execute('calc', ...) 调用]"


# ============================================================
#  Tool 3: 快速规划执行（LangChain Chain 并行版）
# ============================================================
#
#  架构（3 阶段流水线）：
#      Phase 1 (RunnableParallel): Plan分解 + 预搜索  → 同时执行 ~5s
#      Phase 2 (.batch):           各步骤并行执行      → max_concurrency=4, ~3s
#      Phase 3:                    综合回答            → 单次调用 ~3s
#                                                       总计 ≈ 11s
#
#  对比原 PlanReactTool（52s）：
#      - 每步 2→1 次 LLM 调用（合并分类+执行）
#      - 步骤串行→并行（.batch）
#      - Plan+预搜索串行→并行（RunnableParallel）
#      - prompt 精简，token 减半

from langchain_core.runnables import RunnableLambda, RunnableParallel
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.output_parsers import StrOutputParser
from langchain_openai import ChatOpenAI


# ---- 优化A: 精简 Prompt（token 减半） ----

PLAN_PROMPT_TPL = (
    "将以下问题分解为2-3个简洁子步骤（不超过3步）。\n"
    "每行一个: [步骤N] 操作\n\n"
    "问题: {question}"
)

# 合并了"分类来源"和"执行"为一次调用
STEP_EXECUTE_PROMPT_TPL = (
    "简洁回答以下子问题（不超过60字，不确定就标注[不确定]）。\n"
    "{context}"
    "子问题: {step}\n回答:"
)

SYNTHESIZE_PROMPT_TPL = (
    "基于分步结果综合回答，不超200字，不确定的标注。\n"
    "问题: {question}\n结果:\n{steps_result}\n综合:"
)


class FastPlanChain:
    """
    LangChain Chain 版规划执行（并行加速）

    优化措施：
        A. prompt 精简 → 每步 token 减半
        B. 预搜索截断 400 字符 → 控制 token
        C. 步骤上限 3 → 减少请求
        D. ChatOpenAI(max_retries=3) → 429 自动重试
        E. RunnableParallel(plan, search) + .batch(max_concurrency=4)
    """

    def __init__(self, api_key, api_base, model, rag_manager=None, toolbox=None):
        # LangChain LLM（独立实例，max_retries=3 自动处理 429）
        self.lc_llm = ChatOpenAI(
            model=model,
            api_key=api_key,
            base_url=api_base,
            temperature=0.3,
            max_tokens=200,         # 优化A: 压缩输出 token
            max_retries=3,          # 优化D: 429 自动指数退避重试
            request_timeout=15,
        )
        self.rag_manager = rag_manager
        self.toolbox = toolbox

        # Phase 1: Plan chain（问题 → 步骤列表）
        self.plan_chain = (
            ChatPromptTemplate.from_template(PLAN_PROMPT_TPL)
            | self.lc_llm
            | StrOutputParser()
            | RunnableLambda(self._parse_steps)
        )

        # Phase 2: Step chain（单步执行，用 .batch() 并行）
        self.step_chain = RunnableLambda(self._execute_single_step)

        # Phase 3: Synthesize chain
        self.synth_chain = (
            ChatPromptTemplate.from_template(SYNTHESIZE_PROMPT_TPL)
            | self.lc_llm
            | StrOutputParser()
        )

    @staticmethod
    def _parse_steps(text):
        """解析 Plan 输出为步骤列表"""
        steps = [line.strip() for line in text.strip().split('\n') if line.strip()]
        return steps[:3]  # 优化C: 硬上限 3 步

    def _get_reference_context(self, query):
        """
        预搜索 + RAG 获取参考资料（优化B: 截断 400 字符）

        作为 Phase 1 的一部分，与 Plan 同时执行。
        """
        parts = []

        # 搜索（只取前 400 字符）
        try:
            result = search_news.invoke(query)
            if result and "未找到" not in result and "错误" not in result:
                parts.append(f"[搜索] {result[:400]}")
        except Exception:
            pass

        # RAG
        if self.rag_manager and self.rag_manager.is_index_ready():
            try:
                from rag_manager import format_rag_context
                retrieved = self.rag_manager.retrieve(query)
                rag_text = format_rag_context(retrieved)
                if rag_text.strip():
                    parts.append(f"[知识库] {rag_text[:400]}")
            except Exception:
                pass

        if parts:
            return "参考资料:\n" + "\n".join(parts) + "\n\n"
        return ""

    def _execute_single_step(self, input_dict):
        """
        执行单个步骤（供 .batch() 并行调用）

        合并"分类来源"和"回答"为 1 次 LLM 调用。
        先尝试 calc（零 LLM 调用），再走 LLM。
        """
        step = input_dict["step"]
        ref_context = input_dict.get("ref_context", "")

        # 快速路径：如果步骤看起来是计算，先试 calc（零 LLM 调用）
        calc_keywords = ["计算", "算", "求", "多少", "总共", "平均", "百分"]
        if self.toolbox and any(kw in step for kw in calc_keywords):
            try:
                calc_result = self.toolbox.execute("calc", step)
                if calc_result and "失败" not in calc_result:
                    return {"step": step, "result": f"[计算] {calc_result}"}
            except Exception:
                pass

        # 正常路径：1 次 LLM 调用，带参考资料
        prompt = ChatPromptTemplate.from_template(STEP_EXECUTE_PROMPT_TPL)
        chain = prompt | self.lc_llm | StrOutputParser()
        result = chain.invoke({"step": step, "context": ref_context})
        return {"step": step, "result": result.strip()}

    def run(self, question):
        """
        完整执行: Plan → 并行步骤 → 综合

        Phase 1: Plan + 预搜索（RunnableParallel，同时进行，取慢者 ~5s）
        Phase 2: 步骤并行执行（.batch, max_concurrency=4, ~3s）
        Phase 3: 综合回答（~3s）
        """
        try:
            # ---- Phase 1: Plan + 预搜索 同时执行 ----
            phase1 = RunnableParallel(
                steps=self.plan_chain,
                ref_context=RunnableLambda(
                    lambda x: self._get_reference_context(x["question"])
                ),
            )
            phase1_result = phase1.invoke({"question": question})

            steps = phase1_result["steps"]
            ref_context = phase1_result["ref_context"]

            if not steps:
                return "[规划失败] 无法分解问题"

            print(f"[Chain-Plan] 分解为 {len(steps)} 个步骤，预搜索完成")
            for s in steps:
                print(f"  {s}")

            # ---- Phase 2: 步骤并行执行 ----
            step_inputs = [
                {"step": s, "ref_context": ref_context}
                for s in steps
            ]

            # .batch() 自动并行，max_concurrency=4 全速
            step_results = self.step_chain.batch(
                step_inputs,
                config={"max_concurrency": 4},
            )

            steps_text = "\n\n".join(
                f"{r['step']}\n  => {r['result']}" for r in step_results
            )
            print(f"[Chain-Plan] 所有步骤执行完成")

            # ---- Phase 3: 综合回答 ----
            final = self.synth_chain.invoke({
                "question": question,
                "steps_result": steps_text,
            })

            return f"[分步分析]\n{steps_text}\n\n[综合结论]\n{final}"

        except Exception as e:
            return f"[规划执行失败] {e}"


# ============================================================
#  意图分类 + 工具路由（强化 calc 版）
# ============================================================

INTENT_TOOL_ROUTER_PROMPT = """你是一个智能分析器，需要同时完成三件事：
1. ASR纠错：用户输入来自语音识别，可能因口音/方言导致部分文字有误，先判断是否需要纠正
2. 对话人设：用户在聊什么领域？
3. 工具需求：用户的问题需要借助工具吗？

人设选项:
- chat: 日常闲聊、打招呼、情感交流
- finance: 金融、股票、基金、理财、经济
- auto: 汽车、新能源、驾驶、车型

工具选项:
- none: 不需要工具，直接回答即可
- news: 需要实时新闻或最新消息（如"最近""今天""目前"相关问题）
- calc: 涉及任何数字运算、数学计算、数据处理（只要出现具体数字和运算关系就选这个）
- plan: 需要多角度深入分析的复杂问题（如"对比分析""制定方案""优劣""利弊"）
- follow: 基于上一轮结果的追问或参数修改（如"如果改成...""换一个""接着上面的"）

calc 判断规则（重要！）:
- 输入中包含具体数字 + 运算意图 → 必须选 calc
- 包含数学表达式（如 1024*768）→ 必须选 calc
- 问"多少钱""多少度""多少公里""求和""求平均""费用" → 选 calc
- 即使你觉得自己能心算，也要选 calc，因为计算工具更精确

follow 判断规则:
- 用户明显在修改上一轮的条件或参数 → 选 follow
- 如"如果利率改成3.5%呢""换成比亚迪呢""接着分析" → 选 follow
- 如果是全新的问题，即使话题相似，也不要选 follow

ASR纠错规则（重要！）:
- 只在文本明显不通顺、存在谐音替换、或语义矛盾时才纠正
- 不确定时保留原文（第二行写 =）
- 不要改变用户的原意，只修正语音识别的误字
- 常见口音错误：声母混淆(n/l, zh/z, sh/s)、韵母混淆、连读吞字

返回格式（严格两行）:
第一行: 人设,工具
第二行: 纠正后的完整文本（无需纠正写 =）

示例:
"你好" →
chat,none
=

"帮我查一下鼓票行情" →
finance,none
帮我查一下股票行情

"1024 * 768 / 3.14" →
chat,calc
=

"比亚迪和特死拉哪个好" →
auto,plan
比亚迪和特斯拉哪个好

"电动车跑5万公里要多少电费" →
auto,calc
=

"如果改成3万公里呢" →
auto,follow
=

用户输入: {user_input}
判断结果:"""


def classify_intent_and_tool(llm_client, model, user_input):
    """
    合并意图分类 + 工具路由 + ASR纠错（单次 LLM 调用）

    返回:
        tuple: (intent, tool_name, corrected_text)
               corrected_text 为 None 表示无需纠正
    """
    valid_intents = {"chat", "finance", "auto"}
    valid_tools = {"none", "news", "calc", "plan", "follow"}

    try:
        response = llm_client.chat.completions.create(
            model=model,
            messages=[{
                "role": "user",
                "content": INTENT_TOOL_ROUTER_PROMPT.format(user_input=user_input),
            }],
            max_tokens=100,
            temperature=0.1,
        )
        text = response.choices[0].message.content.strip()
        lines = [l.strip() for l in text.split('\n') if l.strip()]

        # 第一行: intent,tool
        first_line = lines[0].lower() if lines else "chat,none"
        parts = [p.strip() for p in first_line.replace("\uff0c", ",").split(",")]
        intent = parts[0] if len(parts) > 0 and parts[0] in valid_intents else "chat"
        tool_name = parts[1] if len(parts) > 1 and parts[1] in valid_tools else "none"

        # 第二行: 纠正后的文本（= 表示无需纠正）
        corrected_text = None
        if len(lines) > 1:
            second_line = lines[1].strip()
            if second_line and second_line != "=":
                corrected_text = second_line

        return intent, tool_name, corrected_text

    except Exception as e:
        print(f"[路由] 分类失败: {e}，使用默认值")
        return "chat", "none", None


# ============================================================
#  SmartToolbox - 统一工具箱 v2
# ============================================================

class SmartToolbox:
    """
    智能工具箱 v3 - 缓存 + 多轮追问 + 并行加速

    工具:
        news - 实时新闻搜索（DuckDuckGo）
        calc - 智能计算（eval优先 → 自动写码）
        plan - LangChain Chain 并行规划执行（FastPlanChain）

    v3 新增:
        - 工具结果 TTL 缓存（news=5min, calc=24h, plan=10min）
        - 多轮追问支持（follow → 补全查询 → 复用上轮工具）

    对外接口:
        classify_and_route(user_input) → (intent, tool_name)
        execute(tool_name, user_input) → result_str
        format_tool_result(tool_name, result) → formatted_str
    """

    def __init__(self, llm_client, model, rag_manager=None,
                 api_key=None, api_base=None):
        self.llm_client = llm_client
        self.model = model
        self.rag_manager = rag_manager

        # FastPlanChain（LangChain LCEL 并行版）
        if api_key and api_base:
            self.fast_plan = FastPlanChain(
                api_key=api_key,
                api_base=api_base,
                model=model,
                rag_manager=rag_manager,
                toolbox=self,
            )
        else:
            self.fast_plan = None
            print("[工具箱] 警告: 未传入 api_key/api_base，plan 工具不可用")

        self.langchain_tools = [search_news, smart_compute]

        # --- 工具结果缓存（各工具独立 TTL） ---
        self._caches = {
            "news": _TTLCache(maxsize=50,  ttl=300),    # 5 分钟
            "calc": _TTLCache(maxsize=200, ttl=86400),   # 24 小时
            "plan": _TTLCache(maxsize=20,  ttl=600),     # 10 分钟
        }

        # --- 多轮工具上下文 ---
        self.last_tool_context = None   # {"tool", "query", "result"}
        self._effective_input = None    # 追问补全后的查询

    def classify_and_route(self, user_input):
        """
        合并意图分类 + 工具路由 + ASR纠错（1 次 LLM 调用）

        支持 follow（追问）：
            - 路由返回 follow 时，自动解析为上一轮的工具类型
            - 用 LLM 将追问补全为完整查询

        返回:
            tuple: (intent, tool_name, corrected_text)
        """
        intent, tool_name, corrected_text = classify_intent_and_tool(
            self.llm_client, self.model, user_input
        )

        # 重置 effective_input
        self._effective_input = None

        # 追问处理
        if tool_name == "follow":
            if self.last_tool_context:
                prev_tool = self.last_tool_context["tool"]
                resolved = self._resolve_follow_up(user_input)
                if resolved:
                    self._effective_input = resolved
                    print(f"[追问] 补全为: {resolved}")
                tool_name = prev_tool
                print(f"[追问] 复用工具: {tool_name}")
            else:
                print("[追问] 无上轮上下文，退回 none")
                tool_name = "none"

        return intent, tool_name, corrected_text

    def execute(self, tool_name, user_input):
        """
        执行指定工具（带缓存 + 多轮上下文记忆）

        流程:
            1. 确定实际查询（追问时用补全后的查询）
            2. 检查缓存，命中则直接返回
            3. 执行工具
            4. 写入缓存 + 保存上下文
        """
        # 使用追问补全后的查询（如果有）
        effective = self._effective_input or user_input
        self._effective_input = None

        print(f"[工具箱] 执行工具: {tool_name}")

        # 检查缓存
        cache = self._caches.get(tool_name)
        if cache:
            cached = cache.get(effective)
            if cached is not None:
                print(f"[工具箱] 缓存命中! (cache hits={cache.hits})")
                self._save_context(tool_name, effective, cached)
                return cached

        # 实际执行
        try:
            if tool_name == "news":
                result = search_news.invoke(effective)

            elif tool_name == "calc":
                result = self._smart_compute(effective)

            elif tool_name == "plan":
                if self.fast_plan:
                    result = self.fast_plan.run(effective)
                else:
                    result = "[plan 工具不可用：缺少 api_key/api_base 参数]"

            else:
                result = ""

        except Exception as e:
            print(f"[工具箱] 执行失败: {e}")
            result = f"[工具执行失败] {e}"

        # 写入缓存
        if cache and result and "失败" not in result:
            cache.put(effective, result)

        # 保存上下文（供下一轮追问使用）
        self._save_context(tool_name, effective, result)

        return result

    def _save_context(self, tool_name, query, result):
        """保存本轮工具执行上下文"""
        self.last_tool_context = {
            "tool": tool_name,
            "query": query,
            "result": result[:500] if result else "",  # 截断防止过长
        }

    def _resolve_follow_up(self, user_input):
        """
        用 LLM 将追问补全为完整、独立的查询

        例如:
            上轮: "电动车跑5万公里要多少电费" → calc
            追问: "如果改成3万公里呢"
            补全: "电动车跑3万公里要多少电费"
        """
        if not self.last_tool_context:
            return None

        try:
            prompt = _FOLLOW_UP_RESOLVE_PROMPT.format(
                last_query=self.last_tool_context["query"],
                last_tool=self.last_tool_context["tool"],
                last_result_short=self.last_tool_context["result"][:200],
                current_input=user_input,
            )
            response = self.llm_client.chat.completions.create(
                model=self.model,
                messages=[{"role": "user", "content": prompt}],
                max_tokens=100,
                temperature=0.1,
            )
            resolved = response.choices[0].message.content.strip()
            return resolved if resolved else None

        except Exception as e:
            print(f"[追问] 查询补全失败: {e}")
            return None

    def _smart_compute(self, user_input):
        """智能计算: eval 优先，搞不定自动写码执行"""
        # Phase 1: 直接计算
        expr, result = _try_extract_expression(user_input)
        if result is not None:
            print(f"[工具-计算] 直接求解: {expr} = {result}")
            if isinstance(result, float):
                if result == int(result) and abs(result) < 1e15:
                    return f"{expr} = {int(result)}"
                return f"{expr} = {result:.10g}"
            return f"{expr} = {result}"

        direct = _try_direct_eval(user_input)
        if direct is not None:
            print(f"[工具-计算] 直接求解: {user_input} = {direct}")
            return f"{user_input} = {direct}"

        # Phase 2: 升级为编程计算
        print(f"[工具-计算] 直接求解失败，升级为编程计算...")
        return _code_compute(user_input, self.llm_client, self.model)

    def get_cache_stats(self):
        """获取各工具缓存统计（调试用）"""
        return {
            name: {"size": c.size, "hits": c.hits, "misses": c.misses}
            for name, c in self._caches.items()
        }

    @staticmethod
    def format_tool_result(tool_name, result):
        """将工具结果格式化为可注入 prompt 的文本"""
        if not result:
            return ""

        tool_labels = {
            "news": "实时新闻搜索结果",
            "calc": "计算结果",
            "plan": "问题分析结果",
        }
        label = tool_labels.get(tool_name, "工具结果")

        return f"[{label}]\n{result}\n[结果结束]"
