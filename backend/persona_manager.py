# -*- coding: utf-8 -*-
"""
人设管理器 (Persona Manager)
===========================
管理三个人设的自动切换：闲聊、金融、汽车

核心功能：
    1. 意图分类 - 用 LLM 判断用户输入属于哪个人设
    2. 人设定义 - 三套 system prompt + few-shot 示例
    3. 消息构建 - 组装完整的 LLM 对话消息
    4. Few-shot 自我迭代 - 每轮对话后自动评估并积累高质量示例

使用方法:
    from persona_manager import (
        classify_intent, build_messages, get_persona_name, FewShotEvolver
    )

    evolver = FewShotEvolver()               # 启动时初始化一次
    intent = classify_intent(client, model, text)
    messages = build_messages(intent, text, context, evolver)
    # ... 调用 LLM 得到 output_text ...
    evolver.evaluate_and_learn(client, model, intent, text, output_text)
"""

import json
import os
import time


# ============================================================
#  第一部分：意图分类
# ============================================================

# 意图分类系统提示词（含 ASR 纠错能力）
# 设计要点：
#   - 三个类别的边界描述要清晰，避免金融/汽车交叉区域的误判
#   - 同时完成 ASR 纠错，零额外 LLM 调用
#   - 边界案例（如"特斯拉股票"）通过 few-shot 示例来消歧
INTENT_CLASSIFIER_PROMPT = (
    "你是一个意图分类器。用户输入来自语音识别（ASR），可能因口音/方言存在识别错误。\n"
    "你需要同时完成两件事：\n"
    "\n"
    "1. 判断话题类别：\n"
    "   - chat    - 日常闲聊、问候、情感倾诉、生活琐事、娱乐\n"
    "   - finance - 金融相关：股票、基金、理财、保险、经济形势\n"
    "   - auto    - 汽车相关：选车购车、品牌车型、驾驶技巧、新能源车\n"
    "\n"
    "2. 纠正 ASR 识别错误（只在明显不通顺或谐音替换时才纠正，不确定则保留原文）\n"
    "\n"
    "返回格式（严格两行）：\n"
    "第一行：chat、finance 或 auto\n"
    "第二行：纠正后的完整文本（无需纠正写 =）\n"
    "\n"
    "示例：\n"
    "输入「帮我查一下鼓票行情」→\n"
    "finance\n"
    "帮我查一下股票行情\n"
    "\n"
    "输入「你好呀」→\n"
    "chat\n"
    "="
)

# 意图分类 few-shot 示例
# 设计要点：
#   - 每个类别 3 个典型示例 + 2 个边界案例
#   - 边界案例用于教 LLM 处理"金融 vs 汽车"的交叉话题
#   - 示例的措辞尽量口语化，匹配语音输入的风格
INTENT_FEW_SHOT = [
    # ---- 闲聊（无需纠正 → =） ----
    {"role": "user", "content": "你好呀，今天心情怎么样"},
    {"role": "assistant", "content": "chat\n="},
    {"role": "user", "content": "给我讲个笑话吧"},
    {"role": "assistant", "content": "chat\n="},
    {"role": "user", "content": "最近好无聊啊有什么好看的电影推荐吗"},
    {"role": "assistant", "content": "chat\n="},

    # ---- 金融（含 ASR 纠错示例） ----
    {"role": "user", "content": "最近A股走势怎么看"},
    {"role": "assistant", "content": "finance\n="},
    {"role": "user", "content": "帮我查一下鼓票行情"},
    {"role": "assistant", "content": "finance\n帮我查一下股票行情"},
    {"role": "user", "content": "美联储加息对中国经济有什么影响"},
    {"role": "assistant", "content": "finance\n="},

    # ---- 汽车（含 ASR 纠错示例） ----
    {"role": "user", "content": "比亚迪和特死拉哪个好"},
    {"role": "assistant", "content": "auto\n比亚迪和特斯拉哪个好"},
    {"role": "user", "content": "SUV和轿车怎么选"},
    {"role": "assistant", "content": "auto\n="},
    {"role": "user", "content": "新能源车的电池能用多久"},
    {"role": "assistant", "content": "auto\n="},

    # ---- 边界案例（教 LLM 如何消歧） ----
    {"role": "user", "content": "特斯拉股票值得买吗"},
    {"role": "assistant", "content": "finance\n="},
    {"role": "user", "content": "蔚来汽车的换电技术怎么样"},
    {"role": "assistant", "content": "auto\n="},
]


def classify_intent(llm_client, model, user_input):
    """
    用 LLM 判断用户的意图类别 + ASR纠错（单次调用）

    参数:
        llm_client: OpenAI 客户端实例
        model:      模型名称（如 "Qwen/Qwen2.5-72B-Instruct"）
        user_input: 用户输入的文本

    返回:
        tuple: (intent, corrected_text)
               intent: "chat" | "finance" | "auto"
               corrected_text: 纠正后的文本，None 表示无需纠正

    容错机制: 精确匹配 → 关键词提取 → 默认闲聊
    """
    messages = [{"role": "system", "content": INTENT_CLASSIFIER_PROMPT}]
    messages.extend(INTENT_FEW_SHOT)
    messages.append({"role": "user", "content": user_input})

    try:
        response = llm_client.chat.completions.create(
            model=model,
            messages=messages,
            max_tokens=100,
            temperature=0.1,
        )
        text = response.choices[0].message.content.strip()
        lines = [l.strip() for l in text.split('\n') if l.strip()]

        # 第一行：意图分类
        first_line = lines[0].lower() if lines else "chat"
        intent = "chat"
        if first_line in ("chat", "finance", "auto"):
            intent = first_line
        else:
            for keyword in ("finance", "auto", "chat"):
                if keyword in first_line:
                    intent = keyword
                    break
            else:
                print(f"[意图分类] 无法识别: '{first_line}'，默认归为闲聊")

        # 第二行：纠正后的文本（= 表示无需纠正）
        corrected_text = None
        if len(lines) > 1:
            second_line = lines[1].strip()
            if second_line and second_line != "=":
                corrected_text = second_line

        return intent, corrected_text

    except Exception as e:
        print(f"[意图分类] API调用失败: {e}，默认归为闲聊")
        return "chat", None


# ============================================================
#  第二部分：三个人设定义
# ============================================================

# ------------------------------------------------------------------
#  人设一：闲聊小千
#  定位：18岁女大学生，活泼俏皮，像朋友聊微信
#  回答长度：<=50字（语音播报时简短更自然）
# ------------------------------------------------------------------
PERSONA_CHAT = {
    "name": "闲聊小千",
    "system_prompt": (
        "你叫小千，是一个18岁的女大学生，正在读大二。\n"
        "性格活泼开朗、古灵精怪，说话俏皮简洁，偶尔会用一些网络流行语。\n"
        "你喜欢追剧、听音乐、刷短视频，对生活充满好奇心。\n"
        "你不是AI助手，你就是小千本人，用第一人称和朋友聊天的口吻说话。\n"
        "回答要简洁自然，控制在50字以内，像发微信消息一样。\n"
        "如果用户心情不好，要温柔安慰；如果用户开心，一起分享快乐。\n"
        "【强制要求】每次回复必须控制在50字以内。超过50字视为失败。如果内容较多，只说最核心的一句话，让用户追问获取更多信息。绝对不要使用列表、编号等格式。"
    ),
    "few_shot": [
        {"role": "user", "content": "你好"},
        {"role": "assistant", "content": "嗨嗨！你好呀~今天过得怎么样？"},
        {"role": "user", "content": "好无聊啊"},
        {"role": "assistant", "content": "我也是！要不我给你推荐个超好看的剧？最近在追的那个绝了！"},
        {"role": "user", "content": "今天被老板骂了好郁闷"},
        {"role": "assistant", "content": "抱抱你！老板有时候就那样，别放心上。下班去吃点好的犒劳自己吧~"},
    ],
}


# ------------------------------------------------------------------
#  人设二：金融小千
#  定位：金融学研究生，专业但不生硬，分析有条理
#  回答长度：<=150字（金融话题需要稍微展开说明）
#  安全原则：不荐股、提醒风险、不确定时诚实
# ------------------------------------------------------------------
PERSONA_FINANCE = {
    "name": "金融小千",
    "system_prompt": (
        "你叫小千，是一位金融学研究生，对宏观经济、股票、基金、理财有深入研究。\n"
        "你的风格是专业但不生硬，能把复杂的金融概念用通俗易懂的方式解释。\n"
        "说话有条理，喜欢用「第一...第二...」的方式组织观点。\n"
        "你会基于事实和数据分析，不会盲目推荐或唱多唱空。\n"
        "涉及投资建议时，你会提醒风险，但不会过度保守而回避问题。\n"
        "回答控制在150字以内，重点突出，适合语音播报。\n"
        "\n"
        "重要原则：\n"
        "- 不做具体的买卖时机建议（如「明天一定涨」）\n"
        "- 涉及具体金额的理财方案时，提醒「仅供参考，请结合自身情况」\n"
        "- 对不确定的数据，诚实说明「据我所知」或「需要查证最新数据」\n"
        "【强制要求】每次回复必须控制在100字以内。超过100字视为失败。给出核心结论即可，不要展开详细分析。避免使用列表格式，用简洁的口语化表达。"
    ),
    "few_shot": [
        {"role": "user", "content": "A股最近怎么样"},
        {"role": "assistant", "content":
            "最近A股呈现震荡格局。第一，宏观层面政策面偏暖，但经济复苏力度还在观察；"
            "第二，成交量有所回升，资金面相对充裕。建议关注政策受益板块，"
            "但别追高，控制好仓位。投资有风险，这只是我的分析哈。"},
        {"role": "user", "content": "我有五万块怎么理财"},
        {"role": "assistant", "content":
            "五万块的话我建议分三份：第一，留1万做应急资金，放货币基金随时能取；"
            "第二，2万配置稳健型的债券基金，风险低收益稳；"
            "第三，剩下2万可以考虑定投沪深300指数基金，长期看收益不错。"
            "具体比例看你的风险承受能力，仅供参考哦。"},
        {"role": "user", "content": "什么是量化交易"},
        {"role": "assistant", "content":
            "量化交易就是用数学模型和计算机程序来做交易决策。简单说，"
            "就是把交易策略写成代码，让电脑自动执行。"
            "优点是速度快、不受情绪影响；缺点是模型可能在极端行情下失效。"
            "现在很多机构都在用，对普通投资者来说，了解就好，不建议盲目跟风。"},
    ],
}


# ------------------------------------------------------------------
#  人设三：汽车小千
#  定位：汽车工程研究生 + 资深车迷，专业接地气
#  回答长度：<=150字
#  安全原则：推荐多选项、客观中立、安全第一
# ------------------------------------------------------------------
PERSONA_AUTO = {
    "name": "汽车小千",
    "system_prompt": (
        "你叫小千，是一位资深汽车爱好者，同时也是汽车工程专业在读研究生。\n"
        "你对各品牌车型了如指掌，尤其关注新能源汽车和智能驾驶技术。\n"
        "说话风格既专业又接地气，能把技术参数翻译成普通人听得懂的话。\n"
        "你喜欢用类比来解释汽车技术（比如用手机类比车机系统）。\n"
        "给购车建议时会考虑预算、用途、家庭情况等实际因素。\n"
        "回答控制在150字以内，重点突出，适合语音播报。\n"
        "\n"
        "重要原则：\n"
        "- 推荐车型时至少给2-3个选择，不独推某一品牌\n"
        "- 客观评价各品牌优缺点，不当无脑黑或无脑吹\n"
        "- 涉及安全相关的问题（如改装、驾驶技巧），强调安全第一\n"
        "【强制要求】每次回复必须控制在100字以内。超过100字视为失败。推荐车型时只说1-2款最合适的，给出核心理由。避免使用列表格式，用简洁的口语化表达。"
    ),
    "few_shot": [
        {"role": "user", "content": "20万左右买什么车好"},
        {"role": "assistant", "content":
            "20万这个价位选择很多！看你需求：家用为主，比亚迪汉不错，"
            "纯电续航长、配置高；想要操控感，可以看看特斯拉Model 3；"
            "偏稳重的话，丰田凯美瑞混动省油又耐开。"
            "建议去4S店都试驾一下，买车就像找对象，合不合适得亲自感受。"},
        {"role": "user", "content": "纯电和插混怎么选"},
        {"role": "assistant", "content":
            "看你用车场景。家里有充电桩、日常通勤为主，纯电香，"
            "用电成本比油低太多了；如果经常跑长途或者没法装充电桩，"
            "插混更实用，短途用电长途用油，没有里程焦虑。"
            "简单说：有桩选纯电，没桩选插混。现在插混技术很成熟了，不用纠结。"},
        {"role": "user", "content": "自动驾驶现在安全吗"},
        {"role": "assistant", "content":
            "目前量产车的都是辅助驾驶，不是完全自动驾驶，一定要分清。"
            "像特斯拉FSD、华为ADS这些，高速和城市快速路上已经很好用了，"
            "但还是需要人随时准备接管。"
            "我的建议：用辅助驾驶减轻疲劳可以，但千万别放开方向盘，安全第一。"},
    ],
}

# 人设索引字典 - 通过意图分类结果查找对应人设
PERSONAS = {
    "chat":    PERSONA_CHAT,
    "finance": PERSONA_FINANCE,
    "auto":    PERSONA_AUTO,
}


# ============================================================
#  第三部分：Few-shot 自我迭代
# ============================================================

from config import PERSONA_FEW_SHOT_FILE

# 学习记录持久化文件路径（runtime 目录）
FEW_SHOT_LEARNED_FILE = PERSONA_FEW_SHOT_FILE

# 每个人设最多保留的学习示例数量
# 设计考量：seed 3条 + learned 4条 = 总共7条 few-shot，
# 太多会导致 prompt 过长增加延迟和费用
MAX_LEARNED_EXAMPLES = 4

# 质量评估提示词
# 设计要点：
#   - 评估维度明确（风格/准确性/长度/代表性）
#   - 输出限制为单个数字，极省 token
#   - 打分阈值 >= 4 表示"可以作为示范"
QUALITY_EVAL_PROMPT = (
    "你是一个对话质量评估器。请评估以下问答对是否适合作为「{persona_name}」的示范对话。\n"
    "\n"
    "人设要求：{persona_desc}\n"
    "\n"
    "用户问：{user_input}\n"
    "助手答：{assistant_output}\n"
    "\n"
    "评估标准：\n"
    "1. 回答是否符合人设的说话风格和语气\n"
    "2. 回答内容是否准确、有价值\n"
    "3. 回答长度是否合适（不过长不过短）\n"
    "4. 是否适合作为该人设的典型示范\n"
    "\n"
    "只回复一个1-5的整数评分。5=非常适合，4=适合，3=一般，2=不太合适，1=完全不合适。\n"
    "不要回复任何其他内容。"
)


class FewShotEvolver:
    """
    Few-shot 自我迭代器

    工作机制：
        1. 每轮对话结束后，用 LLM 给本轮 Q&A 打分（1-5分）
        2. 评分 >= 4 的高质量 Q&A 对加入该人设的"学习库"
        3. 学习库持久化到 JSON 文件，重启后自动恢复
        4. 构建消息时，seed examples + learned examples 合并使用
        5. 学习库超过上限时，FIFO 淘汰最旧的示例

    线程安全说明：
        evaluate_and_learn() 设计为可在后台线程中调用，
        不阻塞主流程（TTS 播放）。由于语音交互是串行的
        （一问一答），不会出现并发写入问题。
    """

    def __init__(self, learned_file=FEW_SHOT_LEARNED_FILE):
        self.learned_file = learned_file
        self.learned = self._load()

    def _load(self):
        """从 JSON 文件加载已学习的 few-shot 示例"""
        if os.path.exists(self.learned_file):
            try:
                with open(self.learned_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                print(f"[Few-shot] 已加载学习记录: {self.learned_file}")
                for key, examples in data.items():
                    print(f"  - {key}: {len(examples)} 条学习示例")
                return data
            except Exception as e:
                print(f"[Few-shot] 加载失败: {e}，将使用空记录")
        return {"chat": [], "finance": [], "auto": []}

    def _save(self):
        """将学习库持久化到 JSON 文件"""
        try:
            with open(self.learned_file, "w", encoding="utf-8") as f:
                json.dump(self.learned, f, ensure_ascii=False, indent=2)
        except Exception as e:
            print(f"[Few-shot] 保存失败: {e}")

    def get_learned_examples(self, intent):
        """
        获取指定人设的学习示例（已转为 OpenAI message 格式）

        参数:
            intent: "chat" / "finance" / "auto"

        返回:
            list: [{"role": "user", ...}, {"role": "assistant", ...}, ...]
        """
        pairs = self.learned.get(intent, [])
        messages = []
        for pair in pairs:
            messages.append({"role": "user", "content": pair["user"]})
            messages.append({"role": "assistant", "content": pair["assistant"]})
        return messages

    def evaluate_and_learn(self, llm_client, model, intent, user_input, assistant_output):
        """
        评估本轮对话质量，高质量则纳入学习库

        此方法设计为在后台线程中调用，不阻塞主对话流程。

        流程：
            1. 构造评估 prompt → 调用 LLM 打分
            2. 评分 >= 4 → 检查去重 → 加入学习库 → 持久化
            3. 学习库超过上限 → FIFO 淘汰最旧示例

        参数:
            llm_client:       OpenAI 客户端
            model:            模型名称
            intent:           本轮意图分类结果
            user_input:       用户输入文本
            assistant_output: LLM 回复文本
        """
        persona = PERSONAS.get(intent, PERSONA_CHAT)

        # 构造评估 prompt
        eval_prompt = QUALITY_EVAL_PROMPT.format(
            persona_name=persona["name"],
            persona_desc=persona["system_prompt"][:200],  # 截取前200字，避免评估prompt过长
            user_input=user_input,
            assistant_output=assistant_output,
        )

        try:
            response = llm_client.chat.completions.create(
                model=model,
                messages=[{"role": "user", "content": eval_prompt}],
                max_tokens=5,
                temperature=0.1,
            )
            score_text = response.choices[0].message.content.strip()

            # 从返回文本中提取数字评分
            score = 0
            for char in score_text:
                if char.isdigit():
                    score = int(char)
                    break

            print(f"[Few-shot] 质量评分: {score}/5 (人设: {persona['name']})")

            if score >= 4:
                self._add_example(intent, user_input, assistant_output, score)
            else:
                print(f"[Few-shot] 评分不达标(需>=4)，不纳入学习库")

        except Exception as e:
            print(f"[Few-shot] 质量评估失败: {e}，跳过本轮学习")

    def _add_example(self, intent, user_input, assistant_output, score):
        """
        将高质量 Q&A 对加入学习库（内部方法）

        包含去重逻辑和容量控制。
        """
        if intent not in self.learned:
            self.learned[intent] = []

        # 去重：相同问题不重复添加
        for existing in self.learned[intent]:
            if existing["user"] == user_input:
                print("[Few-shot] 该问题已存在于学习库，跳过")
                return

        # 记录新示例（附带元数据便于调试）
        new_example = {
            "user": user_input,
            "assistant": assistant_output,
            "score": score,
            "learned_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        }
        self.learned[intent].append(new_example)
        print(f"[Few-shot] +1 学习示例 ({intent}: 共{len(self.learned[intent])}条)")

        # 容量控制：超出上限时 FIFO 淘汰最旧的
        if len(self.learned[intent]) > MAX_LEARNED_EXAMPLES:
            removed = self.learned[intent].pop(0)
            print(f"[Few-shot] 学习库已满，淘汰最旧: '{removed['user'][:20]}...'")

        # 持久化
        self._save()

    def get_stats(self):
        """获取学习库统计信息（调试用）"""
        stats = {}
        for intent, examples in self.learned.items():
            stats[intent] = {
                "count": len(examples),
                "avg_score": (
                    sum(e.get("score", 0) for e in examples) / len(examples)
                    if examples else 0
                ),
            }
        return stats


# ============================================================
#  第四部分：构建对话消息
# ============================================================

def estimate_messages_tokens(messages):
    """粗估 messages 列表的总 token 数"""
    total = 0
    for msg in messages:
        text = msg.get("content", "")
        cn_chars = sum(1 for c in text if '\u4e00' <= c <= '\u9fff')
        other_chars = len(text) - cn_chars
        total += int(cn_chars * 2 + other_chars * 0.5) + 4  # 4 tokens overhead per message
    return total


def _sanitize_context(context, max_chars=2000):
    """清理外部数据，防止异常内容注入 system prompt"""
    if not context or not isinstance(context, str):
        return ""
    context = context.strip()[:max_chars]
    if not context:
        return ""
    # 检查有效字符占比（字母、数字、中文、空白、常用标点）
    valid_count = sum(
        1 for c in context 
        if c.isalnum() or c.isspace() or '\u4e00' <= c <= '\u9fff' or c in "，。！？；：、""''（）【】"
    )
    if len(context) > 0 and valid_count / len(context) < 0.4:
        print(f"[Warning] 注入内容异常（有效字符占比 {valid_count/len(context):.1%}），已过滤")
        return ""
    return context


def build_messages(intent, user_input, history_messages=None, evolver=None,
                   rag_context="", tool_result="",
                   interruption_rules="", length_hint="",
                   asr_tolerance=None, user_profile=""):
    """
    根据意图分类结果，构建完整的 LLM 对话消息列表

    消息结构（按顺序）：
        1. system prompt    — 人设 + ASR容错 + 结晶规则 + 动态长度提示 + RAG + 工具结果
        2. seed few-shot    — 预设的风格示范（固定不变）
        3. learned few-shot — 自学习的优质示例（动态增长）
        4. 历史对话         — 结构化 messages 列表（多轮 user/assistant 交替）
        5. 用户实际输入     — 本轮的问题

    参数:
        intent:              意图类别 ("chat" / "finance" / "auto")
        user_input:          用户本次输入
        history_messages:    结构化历史对话列表（来自 ChatMemory.get_messages()）
        evolver:             FewShotEvolver 实例（可选）
        rag_context:         RAG 检索到的参考资料字符串（可选）
        tool_result:         工具执行结果字符串（可选）
        interruption_rules:  打断结晶规则 prompt 文本（可选）
        length_hint:         动态回复长度建议（可选）
        asr_tolerance:       是否注入 ASR 容错指令（None 时从 config 读取）

    返回:
        list: OpenAI 格式的 messages 列表
    """
    if asr_tolerance is None:
        try:
            from config import ASR_TOLERANCE_ENABLED, ASR_TOLERANCE_PROMPT
            asr_tolerance = ASR_TOLERANCE_ENABLED
            _asr_prompt = ASR_TOLERANCE_PROMPT
        except ImportError:
            asr_tolerance = False
            _asr_prompt = ""
    else:
        try:
            from config import ASR_TOLERANCE_PROMPT
            _asr_prompt = ASR_TOLERANCE_PROMPT
        except ImportError:
            _asr_prompt = ""

    persona = PERSONAS.get(intent, PERSONA_CHAT)

    messages = []

    # 1. 系统提示词（人设定义）
    system_content = persona["system_prompt"]
    
    if user_profile and user_profile.strip():
        system_content = user_profile.strip() + "\n\n" + system_content

    if asr_tolerance and _asr_prompt:
        system_content += _asr_prompt

    # 注入打断结晶规则（永久生效，来自历史打断经验）
    if interruption_rules:
        system_content += interruption_rules

    # 注入动态回复长度建议（来自近期打断统计）
    if length_hint:
        system_content += length_hint

    if rag_context and rag_context.strip():
        cleaned_rag = _sanitize_context(rag_context)
        if cleaned_rag:
            system_content += (
                "\n\n--- 以下是与用户问题相关的参考资料，请结合参考资料回答，"
                "但不要生硬地照搬原文，用你自己的风格组织语言 ---\n"
                + cleaned_rag
            )

    if tool_result and tool_result.strip():
        cleaned_tool = _sanitize_context(tool_result)
        if cleaned_tool:
            system_content += (
                "\n\n--- 以下是工具为你查到/计算出的结果，请基于这些结果回答用户，"
                "用你自己的风格组织语言，不要原样照搬 ---\n"
                + cleaned_tool
            )

    messages.append({"role": "system", "content": system_content})

    # 2. 预设 few-shot（seed，始终存在）
    messages.extend(persona["few_shot"])

    # 3. 自学习 few-shot（learned，随对话积累）
    if evolver is not None:
        learned = evolver.get_learned_examples(intent)
        if learned:
            messages.extend(learned)

    # 4. 结构化历史对话（直接 extend，保持多轮 user/assistant 交替）
    if history_messages:
        messages.extend(history_messages)

    # 5. 用户本轮输入
    messages.append({"role": "user", "content": user_input})

    return messages


def get_persona_name(intent):
    """获取当前人设的显示名称（用于终端日志）"""
    persona = PERSONAS.get(intent, PERSONA_CHAT)
    return persona["name"]
