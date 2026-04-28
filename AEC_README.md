# AEC与降噪重构设计与实验性实现

本目录/文件包含针对 **阶段五：AEC 回声消除整合** 的重构方案设计与核心代码骨架。

## 为什么需要重构？
当前主程序中：
1. **录音**使用 `pyaudio` (单向输入流)
2. **播放**使用 `pygame.mixer` (高层封装，直接播放 mp3 文件)

`pygame` 和 `pyaudio` 是相互独立的。而回声消除（AEC）算法的核心要求是：**必须同时获取扬声器正在播放的音频帧（Reference）和麦克风录制到的音频帧（Capture），并保证它们的时间戳是对齐的。**

## 升级方案：`sounddevice` 双工流
为了实现时间对齐，必须抛弃 `pygame` 和 `pyaudio`，改用 `sounddevice` 的 `Stream`（双工模式）。
同时，TTS 合成后不能存为 mp3，需要解码为 raw PCM 格式放入播放队列。

### 依赖安装
```bash
pip install sounddevice numpy
# 注意：在 Windows 上 webrtc-audio-processing 极难编译，
# 建议使用预编译版本或通过 WSL/Linux 运行。
# pip install webrtcvad webrtc-audio-processing
```

### 核心代码骨架 (`aec_audio_manager.py`)
请查看同目录下的 `aec_audio_manager.py`。你可以将该模块接入到主程序中，替代原有的 `audio_recorder` 和 `play_audio` 函数。
