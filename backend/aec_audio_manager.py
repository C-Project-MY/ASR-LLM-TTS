import sounddevice as sd
import numpy as np
import queue
import webrtcvad
# import webrtc_audio_processing as webrtc_aec # 需安装 webrtc-audio-processing 库

class AECDuplexManager:
    def __init__(self, sample_rate=16000, channels=1, chunk_size=160):
        self.sample_rate = sample_rate
        self.channels = channels
        self.chunk_size = chunk_size # 10ms at 16kHz
        
        self.play_queue = queue.Queue()
        self.record_queue = queue.Queue()
        
        # 初始化 AEC 模块
        # self.aec = webrtc_aec.Aec(sample_rate)
        
        self.stream = sd.Stream(
            samplerate=self.sample_rate,
            blocksize=self.chunk_size,
            channels=self.channels,
            dtype='int16',
            callback=self._audio_callback
        )
        
    def _audio_callback(self, indata, outdata, frames, time_info, status):
        """
        双工回调：同时处理输入（麦克风）和输出（扬声器）
        保证两路音频绝对的时间对齐
        """
        if status:
            print(status)
            
        # --- 播放逻辑 (Reference) ---
        try:
            # 从队列获取要播放的 PCM 帧
            play_data = self.play_queue.get_nowait()
            outdata[:] = play_data
            ref_frame = play_data.tobytes()
        except queue.Empty:
            # 没有声音要播放，输出静音
            outdata.fill(0)
            ref_frame = (np.zeros_like(indata)).tobytes()
            
        # --- 录音逻辑 (Capture) ---
        mic_frame = indata.tobytes()
        
        # --- AEC 回声消除处理 ---
        # 核心：用 ref_frame 抵消 mic_frame 中的回声
        # clean_frame = self.aec.process(ref_frame, mic_frame)
        clean_frame = mic_frame # 暂未启用时直接放行
        
        # 将干净的音频放入录音队列，供 VAD 和 ASR 使用
        self.record_queue.put(clean_frame)
        
    def start(self):
        self.stream.start()
        
    def stop(self):
        self.stream.stop()

    def play_pcm(self, pcm_bytes):
        """
        代替原来的 pygame.mixer.play()
        需要将 TTS 生成的文件解码为 16kHz 单声道 int16 的 PCM
        """
        frames = np.frombuffer(pcm_bytes, dtype=np.int16).reshape(-1, self.channels)
        for i in range(0, len(frames), self.chunk_size):
            chunk = frames[i:i+self.chunk_size]
            if len(chunk) < self.chunk_size:
                chunk = np.pad(chunk, ((0, self.chunk_size - len(chunk)), (0, 0)), mode='constant')
            self.play_queue.put(chunk)
