# -*- coding: utf-8 -*-
"""
打断管理器 (Interruption Manager)
==================================
Barge-in 打断支持 + 三层惩罚记忆架构

三层记忆：
    Layer 1: 原始记录（滚动窗口，每人设最近 N 条，FIFO 淘汰）
    Layer 2: 聚合统计（永久累加，不保存原始文本，不会膨胀）
    Layer 3: 结晶规则（永久，LLM 蒸馏的自然语言规则，注入 system prompt）

组件：
    InterruptSignal       — 线程安全的轻量中断信号
    InterruptionRecord    — 单次打断事件（含延迟惩罚计算）
    InterruptionAggregator — Layer 2 永久聚合统计
    RuleCrystallizer      — Layer 3 LLM 蒸馏结晶规则
    InterruptionManager   — 统一门面，整合三层 + 持久化

使用方法:
    from interruption_manager import InterruptSignal, InterruptionRecord, InterruptionManager

    signal = InterruptSignal()           # 每轮 Inference 创建
    manager = InterruptionManager()      # 启动时创建一次

    # 打断发生时
    record = InterruptionRecord(intent, user_input, partial_output, progress)
    # 下一轮开始时延迟计算惩罚
    record.compute_penalty(next_input, next_intent)
    manager.record_interruption(intent, record, llm_client, model)
"""

import json
import os
import threading
import time
from datetime import datetime

_INTENTS = ("chat", "finance", "auto")


# ============================================================
#  InterruptSignal — 线程安全中断信号
# ============================================================

class InterruptSignal:
    """基于 threading.Event 的轻量级中断信号"""

    def __init__(self):
        self._event = threading.Event()

    def interrupt(self):
        self._event.set()

    def is_interrupted(self):
        return self._event.is_set()

    def reset(self):
        self._event.clear()


# ============================================================
#  InterruptionRecord — 单次打断事件
# ============================================================

class InterruptionRecord:
    """
    一次打断事件的完整记录。

    惩罚分延迟计算：在下一轮对话开始时，根据用户的后续行为来确定。
    这避免了因 VAD 误检或话题切换而错误惩罚。
    """

    def __init__(self, intent, user_input, partial_output, progress):
        """
        参数:
            intent:         被打断时的意图分类
            user_input:     被打断那轮的用户问题
            partial_output: 被打断时已生成的文本
            progress:       已播放比例 (0.0 ~ 1.0)
        """
        self.intent = intent
        self.user_input = user_input
        self.partial_output = partial_output
        self.progress = progress
        self.penalty = 0
        self.next_input = None
        self.timestamp = time.strftime("%Y-%m-%d %H:%M:%S")

    def compute_penalty(self, next_user_input, next_intent):
        """
        在下一轮对话开始时计算惩罚分。

        返回: 0（不惩罚）~ -3（重罚）
        """
        self.next_input = next_user_input

        if next_user_input is None or len(next_user_input.strip()) < 2:
            self.penalty = 0
            return 0

        if self.progress < 0.3:
            base = -3
        elif self.progress < 0.7:
            base = -2
        else:
            base = -1

        if next_intent != self.intent:
            base = max(base + 1, -1)

        if self._is_rephrase(self.user_input, next_user_input):
            base = max(base - 1, -3)

        self.penalty = base
        return base

    @staticmethod
    def _is_rephrase(original, followup):
        """粗判断用户是否在重述同一个问题（字符集重叠率 > 50%）"""
        if not original or not followup:
            return False
        common = set(original) & set(followup)
        overlap = len(common) / max(len(set(original)), 1)
        return overlap > 0.5

    def to_dict(self):
        return {
            "user": self.user_input,
            "partial_output": self.partial_output[:200],
            "progress": round(self.progress, 2),
            "penalty": self.penalty,
            "timestamp": self.timestamp,
        }


# ============================================================
#  InterruptionAggregator — Layer 2 永久聚合统计
# ============================================================

class InterruptionAggregator:
    """永久聚合统计，只增不删，不保存原始文本。"""

    def __init__(self, data=None):
        self.stats = {}
        for intent in _INTENTS:
            self.stats[intent] = self._empty_stats()
        if data:
            for intent in _INTENTS:
                if intent in data:
                    self.stats[intent].update(data[intent])

    @staticmethod
    def _empty_stats():
        return {
            "total_interrupts": 0,
            "total_conversations": 0,
            "penalty_sum": 0,
            "early_interrupts": 0,
            "mid_interrupts": 0,
            "late_interrupts": 0,
            "avg_partial_length": 0.0,
        }

    def absorb(self, intent, record_dict):
        """吸收一条原始记录到聚合统计（Layer 1 淘汰前调用）"""
        s = self.stats.get(intent)
        if s is None:
            return
        s["total_interrupts"] += 1
        s["penalty_sum"] += abs(record_dict.get("penalty", 0))

        progress = record_dict.get("progress", 0.5)
        if progress < 0.3:
            s["early_interrupts"] += 1
        elif progress < 0.7:
            s["mid_interrupts"] += 1
        else:
            s["late_interrupts"] += 1

        n = s["total_interrupts"]
        new_len = len(record_dict.get("partial_output", ""))
        s["avg_partial_length"] += (new_len - s["avg_partial_length"]) / n

    def increment_conversation(self, intent):
        """每轮对话 +1（提供打断率的分母）"""
        if intent in self.stats:
            self.stats[intent]["total_conversations"] += 1

    def get_interrupt_rate(self, intent):
        s = self.stats.get(intent, {})
        total = s.get("total_conversations", 0)
        if total < 1:
            return 0.0
        return s.get("total_interrupts", 0) / total

    def to_dict(self):
        return dict(self.stats)


# ============================================================
#  RuleCrystallizer — Layer 3 LLM 蒸馏结晶规则
# ============================================================

DISTILL_PROMPT = (
    "你是一个对话系统优化器。以下是用户与「{persona_name}」对话时的打断记录。\n"
    "请分析这些打断的共同模式，总结出一条简洁的行为规则（不超过30字），\n"
    "告诉助手下次应该怎么调整回答方式来避免被打断。\n\n"
    "打断记录:\n{records}\n\n"
    "只输出一条规则，格式: [规则] 具体内容\n"
    "如果看不出明显模式，输出: [无]"
)


class RuleCrystallizer:
    """从打断记录中蒸馏永久规则"""

    def __init__(self, rules_data=None, pending_counts=None,
                 max_rules=5, distill_threshold=5, stale_days=60):
        self.max_rules = max_rules
        self.distill_threshold = distill_threshold
        self.stale_days = stale_days

        self.rules = {}
        self._pending_count = {}
        for intent in _INTENTS:
            self.rules[intent] = []
            self._pending_count[intent] = 0

        if rules_data:
            for intent in _INTENTS:
                if intent in rules_data:
                    self.rules[intent] = rules_data[intent]

        if pending_counts:
            for intent in _INTENTS:
                if intent in pending_counts:
                    self._pending_count[intent] = pending_counts[intent]

    def maybe_distill(self, intent, raw_records, llm_client, model):
        """每 N 条新打断触发一次 LLM 蒸馏"""
        self._pending_count[intent] = self._pending_count.get(intent, 0) + 1

        if self._pending_count[intent] < self.distill_threshold:
            return None

        self._pending_count[intent] = 0

        records_text = "\n".join(
            f"- 用户问「{r.get('user', '')[:30]}」，"
            f"回答到{int(r.get('progress', 0.5) * 100)}%时被打断，"
            f"惩罚={r.get('penalty', 0)}"
            for r in raw_records[-10:]
        )

        prompt = DISTILL_PROMPT.format(
            persona_name=intent,
            records=records_text,
        )

        try:
            response = llm_client.chat.completions.create(
                model=model,
                messages=[{"role": "user", "content": prompt}],
                max_tokens=60,
                temperature=0.1,
            )
            rule_text = response.choices[0].message.content.strip()

            if "[无]" in rule_text:
                return None

            rule_text = rule_text.replace("[规则]", "").strip()
            if not rule_text:
                return None
            return self._add_rule(intent, rule_text)

        except Exception as e:
            print(f"[规则蒸馏] 失败: {e}")
            return None

    def _add_rule(self, intent, rule_text):
        rules = self.rules.get(intent, [])

        for existing in rules:
            common = set(existing["rule"]) & set(rule_text)
            if len(common) / max(len(set(rule_text)), 1) > 0.6:
                existing["reinforced"] += 1
                existing["last_reinforced"] = time.strftime("%Y-%m-%d")
                existing.pop("_stale", None)
                print(f"[规则强化] {intent}: {existing['rule']} "
                      f"(强化{existing['reinforced']}次)")
                return existing

        if len(rules) >= self.max_rules:
            weakest = min(rules, key=lambda r: r["reinforced"])
            rules.remove(weakest)
            print(f"[规则淘汰] {intent}: {weakest['rule']}")

        new_rule = {
            "rule": rule_text,
            "created_at": time.strftime("%Y-%m-%d"),
            "last_reinforced": time.strftime("%Y-%m-%d"),
            "reinforced": 1,
        }
        rules.append(new_rule)
        self.rules[intent] = rules
        print(f"[新规则] {intent}: {rule_text}")
        return new_rule

    def validate_rules(self):
        """标记过期规则（stale_days 天未被强化）"""
        now = datetime.now()
        for intent in _INTENTS:
            for rule in self.rules.get(intent, []):
                try:
                    last = datetime.strptime(rule["last_reinforced"], "%Y-%m-%d")
                except (ValueError, KeyError):
                    continue
                days_stale = (now - last).days
                if days_stale > self.stale_days:
                    rule["_stale"] = True
                else:
                    rule.pop("_stale", None)

    def get_rules_prompt(self, intent):
        """将该人设的有效结晶规则格式化为 prompt 注入文本"""
        rules = self.rules.get(intent, [])
        active = [r for r in rules if not r.get("_stale")]
        if not active:
            return ""

        active.sort(key=lambda r: -r.get("reinforced", 0))
        lines = [r["rule"] for r in active]
        return "\n\n[历史经验规则，请务必遵守]\n" + "\n".join(f"- {l}" for l in lines)

    def to_dict(self):
        return dict(self.rules)

    def pending_to_dict(self):
        return dict(self._pending_count)


# ============================================================
#  InterruptionManager — 统一门面
# ============================================================

class InterruptionManager:
    """
    打断管理器统一门面。

    整合三层记忆 + 持久化 + 延迟惩罚处理。
    """

    def __init__(self, data_file=None, raw_max=20, rules_max=5,
                 distill_threshold=5, stale_days=60):
        from config import (
            INTERRUPTION_DATA_FILE,
            INTERRUPTION_RAW_MAX,
            INTERRUPTION_RULES_MAX,
            INTERRUPTION_DISTILL_THRESHOLD,
            INTERRUPTION_RULE_STALE_DAYS,
        )

        self.data_file = data_file or INTERRUPTION_DATA_FILE
        self.raw_max = raw_max if raw_max != 20 else INTERRUPTION_RAW_MAX
        self._lock = threading.Lock()

        saved = self._load()

        # Layer 1: 原始记录
        self.raw_records = {}
        for intent in _INTENTS:
            self.raw_records[intent] = saved.get("_interruption_raw", {}).get(intent, [])

        # Layer 2: 聚合统计
        self.aggregator = InterruptionAggregator(
            saved.get("_interruption_aggregated")
        )

        # Layer 3: 结晶规则
        self.crystallizer = RuleCrystallizer(
            rules_data=saved.get("_interruption_rules"),
            pending_counts=saved.get("_pending_counts"),
            max_rules=rules_max if rules_max != 5 else INTERRUPTION_RULES_MAX,
            distill_threshold=distill_threshold if distill_threshold != 5 else INTERRUPTION_DISTILL_THRESHOLD,
            stale_days=stale_days if stale_days != 60 else INTERRUPTION_RULE_STALE_DAYS,
        )

        self.crystallizer.validate_rules()

        # 待处理的上一轮打断记录（延迟惩罚用）
        self.pending_record = None

        total = sum(len(v) for v in self.raw_records.values())
        if total:
            print(f"[打断管理] 已加载 {total} 条原始记录")

    def _load(self):
        if os.path.exists(self.data_file):
            try:
                with open(self.data_file, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception as e:
                print(f"[打断管理] 加载失败: {e}")
        return {}

    def _save(self):
        data = {
            "_interruption_raw": self.raw_records,
            "_interruption_aggregated": self.aggregator.to_dict(),
            "_interruption_rules": self.crystallizer.to_dict(),
            "_pending_counts": self.crystallizer.pending_to_dict(),
        }
        try:
            with open(self.data_file, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        except Exception as e:
            print(f"[打断管理] 保存失败: {e}")

    def set_pending(self, record):
        """暂存被打断的记录，等待下一轮计算惩罚"""
        self.pending_record = record

    def process_pending_penalty(self, next_input, next_intent, llm_client=None, model=None):
        """
        延迟惩罚计算：在下一轮对话开始时调用。

        根据用户的后续行为计算上一轮打断的惩罚分，
        然后写入三层记忆。
        """
        record = self.pending_record
        if record is None:
            return

        self.pending_record = None
        penalty = record.compute_penalty(next_input, next_intent)

        if penalty == 0:
            print(f"[打断管理] 上一轮打断惩罚=0（可能是误检），不记录")
            return

        print(f"[打断管理] 上一轮打断惩罚={penalty} "
              f"(进度={record.progress:.0%}, 人设={record.intent})")

        self.record_interruption(record.intent, record.to_dict(), llm_client, model)

    def record_interruption(self, intent, record_dict, llm_client=None, model=None):
        """写入 Layer 1，触发 Layer 2 吸收 + Layer 3 蒸馏"""
        with self._lock:
            records = self.raw_records.get(intent, [])

            # Layer 1 FIFO：淘汰前先让 Layer 2 吸收
            if len(records) >= self.raw_max:
                evicted = records.pop(0)
                self.aggregator.absorb(intent, evicted)

            records.append(record_dict)
            self.raw_records[intent] = records

            # Layer 3：尝试蒸馏
            if llm_client and model:
                self.crystallizer.maybe_distill(intent, records, llm_client, model)

            self._save()

    def get_dynamic_length_hint(self, intent):
        """根据近期打断率生成动态长度建议"""
        records = self.raw_records.get(intent, [])
        if len(records) < 3:
            return ""

        recent = records[-10:]
        avg_penalty = sum(abs(r.get("penalty", 0)) for r in recent) / len(recent)

        # 近期打断率很低，说明规则已生效，不再额外干预
        recent_rate = self.aggregator.get_interrupt_rate(intent)
        if recent_rate < 0.1 and self.aggregator.stats[intent]["total_conversations"] >= 10:
            return ""

        if avg_penalty >= 2.0:
            return ("\n\n[注意] 近期用户频繁打断你的回答，"
                    "请大幅缩短回复长度，控制在2-3句话以内。")
        elif avg_penalty >= 1.0:
            return ("\n\n[注意] 请适当精简回复，"
                    "优先给出核心结论，细节让用户追问。")
        return ""

    def get_crystal_rules_prompt(self, intent):
        """获取结晶规则 prompt 注入文本"""
        return self.crystallizer.get_rules_prompt(intent)
