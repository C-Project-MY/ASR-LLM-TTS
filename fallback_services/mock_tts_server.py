from flask import Flask, request, send_file
import os

app = Flask(__name__)

@app.route('/tts', methods=['POST', 'GET'])
def tts():
    text = request.args.get('text') or request.form.get('text')
    print(f"[本地TTS] 收到合成请求: {text}")
    
    # 这里应该替换为真实的 CosyVoice / VITS 合成逻辑
    # 我们这里只是为了演示降级，返回一个预先准备好的静音或提示音文件
    # 这里只是占位，实际应该生成音频文件并返回
    output_path = "fallback_audio.mp3"
    
    # 模拟合成过程 (这里需要真实的文件，如果没有我们创建一个空的)
    if not os.path.exists(output_path):
        with open(output_path, "wb") as f:
            pass # 模拟空文件
            
    return send_file(output_path, mimetype="audio/mpeg")

if __name__ == '__main__':
    app.run(host='127.0.0.1', port=5000)
