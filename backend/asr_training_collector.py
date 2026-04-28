# -*- coding: utf-8 -*-
"""
ASR 训练数据自动收集器
======================
每次对话后自动收集 (音频, 原始文本, 纠正文本) 三元组，
为后续 SenseVoice LoRA 微调积累高质量训练样本。

质量过滤策略：
    1. 只在 ASR 原始文本 ≠ LLM 纠正文本时才记录（有意义的纠正）
    2. 编辑距离过滤：纠正幅度过大的样本丢弃（可能是 LLM 幻觉）
    3. 长度异常过滤：过短或过长的文本不收集
    4. 去重：相同音频路径不重复收集

使用方法:
    from asr_training_collector import ASRTrainingCollector
    collector = ASRTrainingCollector()
    collector.collect(audio_path, raw_text, corrected_text, intent)
"""

import json
import os
import shutil
import time
import threading


class ASRTrainingCollector:
    """
    ASR 训练数据收集器

    线程安全：使用 Lock 保护文件读写，可在后台线程中安全调用。
    """

    def __init__(self, data_file=None, audio_archive_dir=None,
                 max_edit_ratio=0.5, min_text_len=2, max_text_len=200):
        from config import ASR_TRAINING_DATA_FILE, ASR_TRAINING_DATA_DIR

        self.data_file = data_file or ASR_TRAINING_DATA_FILE
        self.audio_archive_dir = audio_archive_dir or os.path.join(
            ASR_TRAINING_DATA_DIR, "audio"
        )
        self.max_edit_ratio = max_edit_ratio
        self.min_text_len = min_text_len
        self.max_text_len = max_text_len

        self._lock = threading.Lock()

        os.makedirs(self.audio_archive_dir, exist_ok=True)
        os.makedirs(os.path.dirname(self.data_file), exist_ok=True)

        self.samples = self._load()

    def _load(self):
        if os.path.exists(self.data_file):
            try:
                with open(self.data_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                print(f"[ASR收集] 已加载 {len(data)} 条训练样本")
                return data
            except Exception as e:
                print(f"[ASR收集] 加载失败: {e}，使用空记录")
        return []

    def _save(self):
        try:
            with open(self.data_file, "w", encoding="utf-8") as f:
                json.dump(self.samples, f, ensure_ascii=False, indent=2)
        except Exception as e:
            print(f"[ASR收集] 保存失败: {e}")

    def collect(self, audio_path, raw_text, corrected_text, intent="chat"):
        """
        收集一条训练样本

        参数:
            audio_path:     原始音频文件路径
            raw_text:       ASR 原始识别文本
            corrected_text: LLM 纠正后的文本（None 表示无纠正）
            intent:         意图分类结果

        返回:
            bool: 是否成功收集（通过质量过滤）
        """
        effective_text = corrected_text if corrected_text else raw_text
        is_corrected = corrected_text is not None and corrected_text != raw_text

        if not self._quality_check(raw_text, effective_text, is_corrected):
            return False

        archived_audio = self._archive_audio(audio_path)
        if not archived_audio:
            return False

        sample = {
            "id": f"sample_{int(time.time() * 1000)}",
            "audio_path": archived_audio,
            "raw_text": raw_text,
            "corrected_text": corrected_text,
            "final_text": effective_text,
            "is_corrected": is_corrected,
            "intent": intent,
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
            "used_for_training": False,
        }

        with self._lock:
            # 去重：相同音频不重复收集
            existing_audios = {s["audio_path"] for s in self.samples}
            if archived_audio in existing_audios:
                print("[ASR收集] 该音频已收集过，跳过")
                return False

            self.samples.append(sample)
            self._save()

        status = "纠正" if is_corrected else "原文"
        print(f"[ASR收集] +1 样本 ({status}, 共{len(self.samples)}条)")
        return True

    def _quality_check(self, raw_text, effective_text, is_corrected):
        """质量过滤"""
        if len(effective_text) < self.min_text_len:
            return False
        if len(effective_text) > self.max_text_len:
            return False

        if is_corrected:
            edit_dist = self._edit_distance(raw_text, effective_text)
            max_len = max(len(raw_text), len(effective_text))
            if max_len > 0 and edit_dist / max_len > self.max_edit_ratio:
                print(f"[ASR收集] 纠正幅度过大 ({edit_dist}/{max_len})，可能是幻觉，跳过")
                return False

        return True

    def _archive_audio(self, audio_path):
        """将音频文件复制到训练数据归档目录"""
        if not os.path.exists(audio_path):
            print(f"[ASR收集] 音频文件不存在: {audio_path}")
            return None

        filename = f"train_{int(time.time() * 1000)}.wav"
        dest = os.path.join(self.audio_archive_dir, filename)

        try:
            shutil.copy2(audio_path, dest)
            return dest
        except Exception as e:
            print(f"[ASR收集] 音频归档失败: {e}")
            return None

    @staticmethod
    def _edit_distance(s1, s2):
        """Levenshtein 编辑距离"""
        if len(s1) < len(s2):
            return ASRTrainingCollector._edit_distance(s2, s1)
        if len(s2) == 0:
            return len(s1)
        prev_row = range(len(s2) + 1)
        for i, c1 in enumerate(s1):
            curr_row = [i + 1]
            for j, c2 in enumerate(s2):
                insertions = prev_row[j + 1] + 1
                deletions = curr_row[j] + 1
                substitutions = prev_row[j] + (c1 != c2)
                curr_row.append(min(insertions, deletions, substitutions))
            prev_row = curr_row
        return prev_row[-1]

    def get_trainable_samples(self, min_count=0):
        """
        获取可用于微调的样本

        返回:
            list: 未使用过的训练样本
        """
        unused = [s for s in self.samples if not s.get("used_for_training")]
        if len(unused) < min_count:
            return []
        return unused

    def mark_as_trained(self, sample_ids):
        """将指定样本标记为已用于训练"""
        with self._lock:
            id_set = set(sample_ids)
            for s in self.samples:
                if s["id"] in id_set:
                    s["used_for_training"] = True
            self._save()

    def cleanup_trained_samples(self, keep_trained=100):
        """
        清理已训练样本：保留最新 keep_trained 条，超出的删除音频文件并移除记录。
        未训练样本全部保留。
        """
        with self._lock:
            trained = [s for s in self.samples if s.get("used_for_training")]
            untrained = [s for s in self.samples if not s.get("used_for_training")]

            if len(trained) <= keep_trained:
                return 0

            trained.sort(key=lambda s: s.get("timestamp", ""))
            to_remove = trained[:-keep_trained]
            to_keep = trained[-keep_trained:]

            removed_count = 0
            for sample in to_remove:
                audio_path = sample.get("audio_path", "")
                if audio_path and os.path.exists(audio_path):
                    try:
                        os.remove(audio_path)
                        removed_count += 1
                    except Exception as e:
                        print(f"[ASR清理] 删除音频失败 {audio_path}: {e}")
                else:
                    removed_count += 1

            self.samples = untrained + to_keep
            self._save()
            print(f"[ASR清理] 清理完成: 删除 {removed_count} 条已训练样本"
                  f"（保留 {len(to_keep)} 条已训练 + {len(untrained)} 条未训练）")
            return removed_count

    def get_stats(self):
        """获取收集统计信息"""
        total = len(self.samples)
        corrected = sum(1 for s in self.samples if s.get("is_corrected"))
        trained = sum(1 for s in self.samples if s.get("used_for_training"))
        return {
            "total": total,
            "corrected": corrected,
            "untrained": total - trained,
            "trained": trained,
        }
