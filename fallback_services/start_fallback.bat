@echo off
echo ========================================================
echo 启动本地兜底服务 (Ollama LLM + Mock 本地 TTS)
echo ========================================================

echo [1/2] 启动 Ollama qwen2.5:1.5b 模型...
echo 请确保系统已安装 Ollama，且已 pull qwen2.5:1.5b
start cmd /k "ollama run qwen2.5:1.5b"

echo [2/2] 启动本地 TTS 兜底服务 (运行在 5000 端口)...
echo 这只是一个示例，你可以替换为 CosyVoice 或 VITS 服务的启动命令。
start cmd /k "python mock_tts_server.py"

echo ========================================================
echo 本地降级服务已启动，按任意键退出本窗口
echo ========================================================
pause
