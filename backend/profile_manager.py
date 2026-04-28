# -*- coding: utf-8 -*-
"""
用户画像管理器 (Profile Manager)
===========================
用于在后台分析用户的对话记录，提取用户的长效特征并持久化。
在构建 Prompt 时将这些特征注入，实现"越聊越懂你"的记忆体验。
"""

import json
import os
import threading

from config import USER_PROFILE_FILE

PROFILE_FILE = USER_PROFILE_FILE

class UserProfileManager:
    def __init__(self, profile_file=PROFILE_FILE):
        self.profile_file = profile_file
        self.profile = self._load()
        self._lock = threading.Lock()

    def _load(self):
        if os.path.exists(self.profile_file):
            try:
                with open(self.profile_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                return data
            except Exception as e:
                print(f"[画像管理] 加载失败: {e}，将使用空画像")
        return {"features": []}

    def _save(self):
        with self._lock:
            try:
                with open(self.profile_file, "w", encoding="utf-8") as f:
                    json.dump(self.profile, f, ensure_ascii=False, indent=2)
            except Exception as e:
                print(f"[画像管理] 保存失败: {e}")

    def get_profile_str(self):
        """将画像转为一句话文本用于 Prompt 注入"""
        features = self.profile.get("features", [])
        if not features:
            return ""
        return "已知用户画像：" + "，".join(features)

    def async_update_profile(self, llm_client, model, user_input, assistant_output):
        """后台异步提炼用户画像"""
        def _task():
            current_features = self.profile.get("features", [])
            prompt = (
                "你是一个专门提取用户画像的后台AI。根据以下的最新对话，提取用户的客观属性、偏好或习惯。\n"
                f"当前已有画像：{current_features}\n"
                "最新对话：\n"
                f"用户：{user_input}\n"
                f"AI：{assistant_output}\n"
                "\n"
                "如果对话中包含新的可用于画像的特征（例如用户职业、喜好、性格等），请以 JSON 列表格式返回更新后的所有特征列表，例如：[\"喜欢比亚迪\", \"讨厌罗嗦\", \"程序员\"]。\n"
                "如果没有发现新特征，请直接回复：无新信息。\n"
                "只返回 JSON 数组或「无新信息」，不要其他任何废话。"
            )
            try:
                # 使用临时较小的 token 限制来快速提炼
                res = llm_client.chat.completions.create(
                    model=model,
                    messages=[{"role": "user", "content": prompt}],
                    max_tokens=150,
                    temperature=0.1
                )
                content = res.choices[0].message.content.strip()
                
                if "无新信息" not in content and content.startswith("[") and content.endswith("]"):
                    import ast
                    try:
                        new_features = ast.literal_eval(content)
                        if isinstance(new_features, list):
                            with self._lock:
                                self.profile["features"] = new_features
                            self._save()
                            print(f"[画像管理] 画像已更新: {new_features}")
                    except:
                        pass
            except Exception as e:
                print(f"[画像管理] 提炼失败: {e}")

        t = threading.Thread(target=_task, daemon=True)
        t.start()
