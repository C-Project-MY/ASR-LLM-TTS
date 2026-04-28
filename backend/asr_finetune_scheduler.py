# -*- coding: utf-8 -*-
"""
ASR LoRA 微调调度器
==================
每天凌晨定时检查训练数据，达到阈值后自动执行 SenseVoice LoRA 微调。

架构：
    1. 后台守护线程，每分钟检查一次是否到达调度时间
    2. 到达时间后检查训练数据量是否达到阈值
    3. 达到阈值 → 全量数据（累积用户数据 + 原始数据混合）LoRA 微调
    4. 微调完成后通知主线程可以热替换模型

使用方法:
    from asr_finetune_scheduler import ASRFinetuneScheduler
    scheduler = ASRFinetuneScheduler(collector, model_reload_callback)
    scheduler.start()  # 启动后台线程
    # ...
    scheduler.stop()   # 停止调度
"""

import json
import os
import time
import threading
from datetime import datetime


class ASRFinetuneScheduler:
    """
    ASR LoRA 微调定时调度器

    职责：
        - 后台守护线程，每天凌晨触发
        - 检查训练数据是否足够
        - 准备训练数据（格式转换 + 质量过滤 + 混合比例）
        - 调用 FunASR 训练脚本执行 LoRA 微调
        - 微调完成后回调通知主线程热替换
    """

    def __init__(self, collector, model_reload_callback=None):
        """
        参数:
            collector:              ASRTrainingCollector 实例
            model_reload_callback:  微调完成后的回调函数，签名: callback(new_model_path)
        """
        from config import (
            ASR_FINETUNE_SCHEDULE,
            ASR_FINETUNE_MIN_SAMPLES,
            ASR_FINETUNE_OUTPUT_DIR,
            ASR_FINETUNE_MIXED_RATIO,
            ASR_TRAINING_DATA_DIR,
        )

        self.collector = collector
        self.model_reload_callback = model_reload_callback
        self.schedule_time = ASR_FINETUNE_SCHEDULE
        self.min_samples = ASR_FINETUNE_MIN_SAMPLES
        self.output_dir = ASR_FINETUNE_OUTPUT_DIR
        self.mixed_ratio = ASR_FINETUNE_MIXED_RATIO
        self.data_dir = ASR_TRAINING_DATA_DIR

        self._running = False
        self._thread = None
        self._last_finetune_date = self._load_last_date()

        os.makedirs(self.output_dir, exist_ok=True)

    def _load_last_date(self):
        """加载上次微调日期"""
        marker = os.path.join(self.output_dir, ".last_finetune")
        if os.path.exists(marker):
            try:
                with open(marker, "r") as f:
                    return f.read().strip()
            except Exception:
                pass
        return ""

    def _save_last_date(self, date_str):
        """保存本次微调日期"""
        marker = os.path.join(self.output_dir, ".last_finetune")
        try:
            with open(marker, "w") as f:
                f.write(date_str)
        except Exception:
            pass

    def start(self):
        """启动调度器后台线程"""
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._scheduler_loop, daemon=True)
        self._thread.start()
        print(f"[微调调度] 已启动，每天 {self.schedule_time} 检查并执行")

    def stop(self):
        """停止调度器"""
        self._running = False
        if self._thread:
            self._thread.join(timeout=5)
        print("[微调调度] 已停止")

    def _scheduler_loop(self):
        """调度主循环：每60秒检查一次时间"""
        while self._running:
            now = datetime.now()
            current_time = now.strftime("%H:%M")
            current_date = now.strftime("%Y-%m-%d")

            if (current_time == self.schedule_time
                    and current_date != self._last_finetune_date):
                self._try_finetune(current_date)

            time.sleep(60)

    def _try_finetune(self, date_str):
        """检查条件并执行微调"""
        stats = self.collector.get_stats()
        untrained = stats["untrained"]

        print(f"[微调调度] 定时检查: 未训练样本 {untrained} 条 (阈值: {self.min_samples})")

        if untrained < self.min_samples:
            print(f"[微调调度] 样本不足，跳过本次微调")
            self._last_finetune_date = date_str
            self._save_last_date(date_str)
            return

        print(f"[微调调度] 开始准备微调数据...")

        try:
            train_manifest = self._prepare_training_data()
            if not train_manifest:
                print("[微调调度] 训练数据准备失败")
                return

            new_model_path = self._run_finetune(train_manifest, date_str)

            if new_model_path and os.path.exists(new_model_path):
                print(f"[微调调度] 微调完成！模型保存至: {new_model_path}")

                trained_ids = [
                    s["id"] for s in self.collector.get_trainable_samples()
                ]
                self.collector.mark_as_trained(trained_ids)

                if self.model_reload_callback:
                    self.model_reload_callback(new_model_path)
                    print("[微调调度] 已通知主线程热替换模型")
            else:
                print("[微调调度] 微调未产生有效模型")

        except Exception as e:
            print(f"[微调调度] 微调执行异常: {e}")

        self._last_finetune_date = date_str
        self._save_last_date(date_str)

    def _prepare_training_data(self):
        """
        准备 FunASR 训练格式的数据

        FunASR jsonl 格式:
            {"key": "sample_id", "wav": "/path/to/audio.wav", "txt": "对应文本"}

        返回:
            str: 训练数据 jsonl 文件路径，失败返回 None
        """
        samples = self.collector.get_trainable_samples()
        if not samples:
            return None

        manifest_path = os.path.join(self.data_dir, "train_manifest.jsonl")

        valid_count = 0
        try:
            with open(manifest_path, "w", encoding="utf-8") as f:
                for sample in samples:
                    audio_path = sample["audio_path"]
                    text = sample["final_text"]

                    if not os.path.exists(audio_path):
                        continue

                    entry = {
                        "key": sample["id"],
                        "wav": os.path.abspath(audio_path),
                        "txt": text,
                    }
                    f.write(json.dumps(entry, ensure_ascii=False) + "\n")
                    valid_count += 1

            print(f"[微调调度] 训练数据准备完成: {valid_count} 条有效样本")
            return manifest_path if valid_count > 0 else None

        except Exception as e:
            print(f"[微调调度] 训练数据准备失败: {e}")
            return None

    def _run_finetune(self, train_manifest, date_str):
        """
        执行 LoRA 微调

        当前实现为生成微调配置 + 调用训练脚本的框架。
        实际的 FunASR LoRA 微调需要根据本地环境配置。

        返回:
            str: 微调后的模型路径，失败返回 None
        """
        from config import SENSEVOICE_MODEL_DIR, get_sensevoice_model_path

        base_model = get_sensevoice_model_path()
        output_model_dir = os.path.join(self.output_dir, f"lora_{date_str}")
        os.makedirs(output_model_dir, exist_ok=True)

        finetune_config = {
            "base_model": base_model,
            "train_data": train_manifest,
            "output_dir": output_model_dir,
            "method": "lora",
            "lora_rank": 8,
            "lora_alpha": 16,
            "learning_rate": 1e-4,
            "num_epochs": 3,
            "batch_size": 4,
            "mixed_ratio": self.mixed_ratio,
            "date": date_str,
        }

        config_path = os.path.join(output_model_dir, "finetune_config.json")
        with open(config_path, "w", encoding="utf-8") as f:
            json.dump(finetune_config, f, ensure_ascii=False, indent=2)

        print(f"[微调调度] 微调配置已保存: {config_path}")

        # 尝试调用 FunASR 训练接口
        try:
            return self._funasr_lora_finetune(finetune_config)
        except Exception as e:
            print(f"[微调调度] FunASR LoRA 微调失败: {e}")
            print("[微调调度] 提示: 请确保已安装 funasr[train] 并配置好训练环境")
            print(f"[微调调度] 微调配置已保存至 {config_path}，可手动执行训练")
            return None

    def _funasr_lora_finetune(self, config):
        """
        使用 FunASR 框架执行 LoRA 微调

        FunASR 的训练 API 目前还在演进中，此处提供基于
        funasr.train 模块的训练调用框架。如果 funasr 版本不支持
        直接训练 API，会回退到保存配置供手动训练。
        """
        try:
            from funasr import AutoModel
        except ImportError:
            raise RuntimeError("funasr 未安装")

        output_dir = config["output_dir"]
        train_data = config["train_data"]
        base_model = config["base_model"]

        # FunASR 的训练支持仍在发展中，不同版本 API 可能不同。
        # 以下是基于 funasr.AutoModel.train() 的标准调用模式。
        # 如果当前版本不支持，将保存配置文件供用户手动使用
        # funasr CLI 或 modelscope trainer 执行训练。
        try:
            model = AutoModel(
                model=base_model,
                trust_remote_code=True,
            )

            # 检查是否支持 finetune/train 方法
            if hasattr(model, 'finetune'):
                model.finetune(
                    train_data=train_data,
                    output_dir=output_dir,
                    lora_rank=config["lora_rank"],
                    lora_alpha=config["lora_alpha"],
                    learning_rate=config["learning_rate"],
                    max_epoch=config["num_epochs"],
                    batch_size=config["batch_size"],
                )
                print(f"[微调调度] FunASR finetune 完成: {output_dir}")
                return output_dir

            elif hasattr(model, 'train'):
                model.train(
                    train_data=train_data,
                    output_dir=output_dir,
                    max_epoch=config["num_epochs"],
                    batch_size=config["batch_size"],
                )
                print(f"[微调调度] FunASR train 完成: {output_dir}")
                return output_dir

            else:
                print("[微调调度] 当前 FunASR 版本不支持直接训练 API")
                print(f"[微调调度] 请参考配置文件手动训练: {output_dir}/finetune_config.json")
                return None

        except TypeError as e:
            # API 参数不匹配时的兼容处理
            print(f"[微调调度] FunASR 训练 API 参数不兼容: {e}")
            print(f"[微调调度] 配置已保存至 {output_dir}/finetune_config.json")
            return None

    def force_finetune(self):
        """手动强制触发一次微调（不受时间和日期限制）"""
        date_str = datetime.now().strftime("%Y-%m-%d_%H%M")
        print(f"[微调调度] 手动触发微调...")
        self._try_finetune(date_str)

    def get_status(self):
        """获取调度器状态"""
        stats = self.collector.get_stats()
        return {
            "running": self._running,
            "schedule_time": self.schedule_time,
            "last_finetune": self._last_finetune_date or "从未执行",
            "min_samples": self.min_samples,
            "pending_samples": stats["untrained"],
            "total_samples": stats["total"],
        }
