import { ref } from 'vue'

// ==================== VAD 连续监听常量 ====================
// 使用 PCM RMS 能量检测（比频域分析更可靠）
// PCM float 值范围 -1~1，RMS 典型值：静默 0.001-0.005，说话 0.02-0.3
const SPEECH_THRESHOLD = 0.015   // RMS 超过此值判定为说话
const SILENCE_THRESHOLD = 0.008  // RMS 低于此值判定为静默
const SILENCE_DURATION = 1500    // 静默持续时间(ms) → 判定说完
const SPEECH_MIN_FRAMES = 3      // 至少连续3帧超阈值才算开始说话

// ==================== 模块顶层状态（单例） ====================
// 响应式状态 - 移到模块顶层实现单例
const isRecording = ref(false)
const isSupported = ref(true)
const audioLevel = ref(0) // 实时音量 0-1
const duration = ref(0) // 录制时长（秒）
const continuousStatus = ref<string>('idle')  // idle / listening / recording / processing

// 内部状态 - 移到模块顶层
let audioContext: AudioContext | null = null
let analyser: AnalyserNode | null = null
let mediaStream: MediaStream | null = null
let scriptNode: ScriptProcessorNode | null = null
let sourceNode: MediaStreamAudioSourceNode | null = null
let animationFrameId: number | null = null
let durationIntervalId: number | null = null
let pcmChunks: Float32Array[] = []

// VAD 连续监听状态
let isContinuousListening = false
let vadState: 'idle' | 'speaking' | 'silence_detected' = 'idle'
let speechFrameCount = 0         // 连续检测到语音的帧数
let silenceStartTime = 0         // 静默开始时间
let vadFrameCounter = 0          // VAD 帧计数器（用于心跳日志）
let continuousCallbacks: {
  onSpeechEnd: (blob: Blob) => void
  onStatusChange: (status: string) => void
} | null = null

// 检测浏览器支持（SSR 安全）
if (typeof navigator !== 'undefined' && (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia)) {
  isSupported.value = false
}

/**
 * 音频录制 Composable
 * 使用 ScriptProcessorNode 直接采集 PCM 数据
 * 输出 WAV 格式，16kHz 单声道（匹配后端 SenseVoice 要求）
 * 
 * 单例模式：所有调用者共享同一份状态
 */
export function useAudioRecorder() {
  
  /**
   * 更新实时音量
   */
  function updateAudioLevel() {
    if (!analyser) return
    
    const dataArray = new Uint8Array(analyser.frequencyBinCount)
    analyser.getByteFrequencyData(dataArray)
    
    // 计算平均音量
    let sum = 0
    for (let i = 0; i < dataArray.length; i++) {
      sum += dataArray[i]
    }
    const average = sum / dataArray.length
    audioLevel.value = Math.min(average / 128, 1) // 归一化到 0-1
    
    // 在录制或连续监听模式下持续更新
    if (isRecording.value || isContinuousListening) {
      animationFrameId = requestAnimationFrame(updateAudioLevel)
    }
  }
  
  /**
   * 开始录音（手动模式）
   */
  async function startRecording(): Promise<void> {
    if (isRecording.value) return
    
    // 与连续监听模式互斥
    if (isContinuousListening) {
      console.warn('[AudioRecorder] Cannot start manual recording while continuous listening is active')
      return
    }
    
    try {
      // 先创建 AudioContext（在 await 之前，仍在用户手势上下文中）
      audioContext = new AudioContext()
      
      // 获取麦克风权限
      mediaStream = await navigator.mediaDevices.getUserMedia({
        audio: {
          sampleRate: 16000,
          channelCount: 1,
          echoCancellation: true,
          noiseSuppression: true
        }
      })
      
      // 确保 AudioContext 在运行
      if (audioContext.state === 'suspended') {
        await audioContext.resume()
      }
      sourceNode = audioContext.createMediaStreamSource(mediaStream)
      
      // 创建 AnalyserNode 用于音量分析
      analyser = audioContext.createAnalyser()
      analyser.fftSize = 256
      sourceNode.connect(analyser)
      
      // 创建 ScriptProcessorNode 用于采集 PCM 数据
      pcmChunks = []
      scriptNode = audioContext.createScriptProcessor(4096, 1, 1)
      
      scriptNode.onaudioprocess = (event) => {
        if (isRecording.value) {
          // 捕获输入通道的 PCM 数据（必须复制，因为 buffer 会被重用）
          const inputData = event.inputBuffer.getChannelData(0)
          pcmChunks.push(new Float32Array(inputData))
        }
      }
      
      // 连接：source -> scriptNode -> destination
      // 必须连接到 destination，否则某些浏览器会垃圾回收 scriptNode
      sourceNode.connect(scriptNode)
      scriptNode.connect(audioContext.destination)
      
      // 开始录制
      isRecording.value = true
      duration.value = 0
      
      // 开始音量监测
      updateAudioLevel()
      
      // 开始计时
      durationIntervalId = window.setInterval(() => {
        duration.value += 0.1
      }, 100)
      
    } catch (error) {
      console.error('Failed to start recording:', error)
      cleanup()  // 清理已创建的 AudioContext 等资源
      throw error
    }
  }
  
  /**
   * 停止录音并返回 WAV Blob
   */
  function stopRecording(): Promise<Blob> {
    return new Promise((resolve, reject) => {
      if (!isRecording.value || !audioContext) {
        reject(new Error('Not recording'))
        return
      }
      
      isRecording.value = false
      
      // 获取当前 AudioContext 的采样率（在 cleanup 之前）
      const sourceSampleRate = audioContext.sampleRate
      
      // 合并所有 PCM 数据
      const totalLength = pcmChunks.reduce((sum, chunk) => sum + chunk.length, 0)
      
      if (totalLength === 0) {
        cleanup()
        reject(new Error('No audio data recorded'))
        return
      }
      
      const mergedPcm = new Float32Array(totalLength)
      let offset = 0
      for (const chunk of pcmChunks) {
        mergedPcm.set(chunk, offset)
        offset += chunk.length
      }
      
      // 重采样到 16kHz（如果 AudioContext 采样率不是 16000）
      const targetSampleRate = 16000
      let finalPcm: Float32Array
      
      if (sourceSampleRate !== targetSampleRate) {
        const ratio = sourceSampleRate / targetSampleRate
        const newLength = Math.floor(mergedPcm.length / ratio)
        finalPcm = new Float32Array(newLength)
        for (let i = 0; i < newLength; i++) {
          // 简单的线性插值重采样
          const srcIndex = i * ratio
          const index = Math.floor(srcIndex)
          const frac = srcIndex - index
          if (index + 1 < mergedPcm.length) {
            finalPcm[i] = mergedPcm[index] * (1 - frac) + mergedPcm[index + 1] * frac
          } else {
            finalPcm[i] = mergedPcm[index]
          }
        }
      } else {
        finalPcm = mergedPcm
      }
      
      // 用 encodeWav 函数编码为 WAV
      const wavData = encodeWav(finalPcm, targetSampleRate)
      const wavBlob = new Blob([wavData], { type: 'audio/wav' })
      
      cleanup()
      resolve(wavBlob)
    })
  }
  
  /**
   * 取消录音
   */
  function cancelRecording(): void {
    cleanup()
  }
  
  /**
   * 清理资源
   */
  function cleanup(): void {
    isRecording.value = false
    audioLevel.value = 0
    
    if (animationFrameId) {
      cancelAnimationFrame(animationFrameId)
      animationFrameId = null
    }
    
    if (durationIntervalId) {
      clearInterval(durationIntervalId)
      durationIntervalId = null
    }
    
    // 断开 ScriptProcessorNode
    if (scriptNode) {
      scriptNode.disconnect()
      scriptNode.onaudioprocess = null
      scriptNode = null
    }
    
    // 断开 sourceNode
    if (sourceNode) {
      sourceNode.disconnect()
      sourceNode = null
    }
    
    if (mediaStream) {
      mediaStream.getTracks().forEach(track => track.stop())
      mediaStream = null
    }
    
    if (audioContext) {
      audioContext.close()
      audioContext = null
    }
    
    analyser = null
    pcmChunks = []
  }
  
  /**
   * 编码 WAV 文件
   */
  function encodeWav(samples: Float32Array, sampleRate: number): ArrayBuffer {
    const buffer = new ArrayBuffer(44 + samples.length * 2)
    const view = new DataView(buffer)
    
    // WAV 文件头
    writeString(view, 0, 'RIFF')
    view.setUint32(4, 36 + samples.length * 2, true)
    writeString(view, 8, 'WAVE')
    writeString(view, 12, 'fmt ')
    view.setUint32(16, 16, true) // fmt chunk size
    view.setUint16(20, 1, true) // audio format (PCM)
    view.setUint16(22, 1, true) // num channels
    view.setUint32(24, sampleRate, true)
    view.setUint32(28, sampleRate * 2, true) // byte rate
    view.setUint16(32, 2, true) // block align
    view.setUint16(34, 16, true) // bits per sample
    writeString(view, 36, 'data')
    view.setUint32(40, samples.length * 2, true)
    
    // 写入采样数据
    let offset = 44
    for (let i = 0; i < samples.length; i++) {
      const s = Math.max(-1, Math.min(1, samples[i]))
      view.setInt16(offset, s < 0 ? s * 0x8000 : s * 0x7FFF, true)
      offset += 2
    }
    
    return buffer
  }
  
  function writeString(view: DataView, offset: number, str: string): void {
    for (let i = 0; i < str.length; i++) {
      view.setUint8(offset + i, str.charCodeAt(i))
    }
  }
  
  /**
   * 将 PCM 数据处理为 WAV Blob（共享逻辑）
   * @param chunks PCM 数据块数组
   * @param sourceSampleRate 源采样率
   * @returns WAV Blob 或 null（如果数据为空）
   */
  function processPcmToWavBlob(chunks: Float32Array[], sourceSampleRate: number): Blob | null {
    const totalLength = chunks.reduce((sum, chunk) => sum + chunk.length, 0)
    
    if (totalLength === 0) {
      return null
    }
    
    // 合并所有 PCM 数据
    const mergedPcm = new Float32Array(totalLength)
    let offset = 0
    for (const chunk of chunks) {
      mergedPcm.set(chunk, offset)
      offset += chunk.length
    }
    
    // 重采样到 16kHz（如果 AudioContext 采样率不是 16000）
    const targetSampleRate = 16000
    let finalPcm: Float32Array
    
    if (sourceSampleRate !== targetSampleRate) {
      const ratio = sourceSampleRate / targetSampleRate
      const newLength = Math.floor(mergedPcm.length / ratio)
      finalPcm = new Float32Array(newLength)
      for (let i = 0; i < newLength; i++) {
        // 简单的线性插值重采样
        const srcIndex = i * ratio
        const index = Math.floor(srcIndex)
        const frac = srcIndex - index
        if (index + 1 < mergedPcm.length) {
          finalPcm[i] = mergedPcm[index] * (1 - frac) + mergedPcm[index + 1] * frac
        } else {
          finalPcm[i] = mergedPcm[index]
        }
      }
    } else {
      finalPcm = mergedPcm
    }
    
    // 用 encodeWav 函数编码为 WAV
    const wavData = encodeWav(finalPcm, targetSampleRate)
    return new Blob([wavData], { type: 'audio/wav' })
  }
  
  // ==================== VAD 连续监听函数 ====================
  
  /**
   * 从 PCM 数据直接计算 RMS 音量（比频域分析更可靠）
   * @param pcmData Float32Array PCM 数据
   * @returns RMS 值 (0 ~ 1)
   */
  function calculateRmsLevel(pcmData: Float32Array): number {
    let sum = 0
    for (let i = 0; i < pcmData.length; i++) {
      sum += pcmData[i] * pcmData[i]
    }
    return Math.sqrt(sum / pcmData.length)
  }
  
  /**
   * 完成一段连续录音
   */
  function finishContinuousSegment(): void {
    if (!audioContext || !continuousCallbacks) return
    
    console.log('[AudioRecorder] finishContinuousSegment called, pcmChunks:', pcmChunks.length)
    
    // 重置 VAD 状态
    vadState = 'idle'
    speechFrameCount = 0
    silenceStartTime = 0
    
    // 通知状态变更为处理中
    continuousStatus.value = 'processing'
    continuousCallbacks.onStatusChange('processing')
    
    // 获取采样率
    const sourceSampleRate = audioContext.sampleRate
    
    // 处理 PCM 为 WAV
    const wavBlob = processPcmToWavBlob(pcmChunks, sourceSampleRate)
    
    // 清空 pcmChunks（为下一轮准备）
    pcmChunks = []
    
    // 调用回调
    if (wavBlob && continuousCallbacks) {
      console.log('[AudioRecorder] Sending WAV blob, size:', wavBlob.size, 'bytes')
      continuousCallbacks.onSpeechEnd(wavBlob)
    }
  }
  
  /**
   * 开始连续监听模式（VAD）
   */
  async function startContinuousListening(callbacks: {
    onSpeechEnd: (blob: Blob) => void
    onStatusChange: (status: string) => void
  }): Promise<void> {
    // 如果正在录音，先清理
    if (isRecording.value || isContinuousListening) {
      cleanup()
    }
    
    try {
      // 设置状态
      isContinuousListening = true
      continuousCallbacks = callbacks
      vadState = 'idle'
      speechFrameCount = 0
      silenceStartTime = 0
      vadFrameCounter = 0
      pcmChunks = []
      
      // 关键：先创建 AudioContext（在 await 之前，仍在用户手势上下文中）
      // 这样 AudioContext 直接以 'running' 状态创建，避免 suspended 问题
      audioContext = new AudioContext()
      console.log('[AudioRecorder] AudioContext created, state:', audioContext.state)
      
      // 然后获取麦克风权限（await 会消耗用户手势上下文，但 AudioContext 已创建）
      mediaStream = await navigator.mediaDevices.getUserMedia({
        audio: {
          sampleRate: 16000,
          channelCount: 1,
          echoCancellation: true,
          noiseSuppression: true
        }
      })
      
      // 确保 AudioContext 在运行（双重保障）
      if (audioContext.state === 'suspended') {
        console.warn('[AudioRecorder] AudioContext suspended after getUserMedia, resuming...')
        await audioContext.resume()
      }
      console.log('[AudioRecorder] AudioContext state after mic:', audioContext.state, 'sampleRate:', audioContext.sampleRate)
      sourceNode = audioContext.createMediaStreamSource(mediaStream)
      
      // 创建 AnalyserNode 用于音量分析
      analyser = audioContext.createAnalyser()
      analyser.fftSize = 256
      
      // 创建 ScriptProcessorNode 用于采集 PCM 数据和 VAD 检测
      scriptNode = audioContext.createScriptProcessor(4096, 1, 1)
      
      scriptNode.onaudioprocess = (event) => {
        if (!isContinuousListening) return
        
        // 直接从 PCM 数据计算 RMS 音量（最可靠的方式）
        const inputData = event.inputBuffer.getChannelData(0)
        const rmsLevel = calculateRmsLevel(inputData)
        
        // 更新 audioLevel（用于 UI 波形显示，放大 RMS 到 0-1 范围）
        audioLevel.value = Math.min(rmsLevel * 10, 1)
        
        // 心跳日志：每 ~5 秒打印一次，确认 onaudioprocess 在运行
        vadFrameCounter++
        if (vadFrameCounter % 60 === 1) {
          console.log('[VAD heartbeat] frame:', vadFrameCounter, 'rms:', rmsLevel.toFixed(4), 'state:', vadState, 'audioCtx:', audioContext?.state)
        }
        
        // VAD 逻辑（基于 RMS 能量）
        if (vadState === 'idle') {
          // 检测是否开始说话
          if (rmsLevel > SPEECH_THRESHOLD) {
            speechFrameCount++
            console.log('[VAD] Speech detected, frame:', speechFrameCount, 'rms:', rmsLevel.toFixed(4))
            if (speechFrameCount >= SPEECH_MIN_FRAMES) {
              // 进入 speaking 状态
              vadState = 'speaking'
              pcmChunks = []
              silenceStartTime = 0
              continuousStatus.value = 'recording'
              if (continuousCallbacks) {
                continuousCallbacks.onStatusChange('recording')
              }
              // 开始录制当前帧
              pcmChunks.push(new Float32Array(inputData))
            }
          } else {
            speechFrameCount = 0
          }
        } else if (vadState === 'speaking') {
          // 正常录制 PCM 数据（inputData 已在上面获取）
          pcmChunks.push(new Float32Array(inputData))
          
          // 检测静默
          if (rmsLevel < SILENCE_THRESHOLD) {
            if (silenceStartTime === 0) {
              silenceStartTime = Date.now()
              console.log('[VAD] Silence started, rms:', rmsLevel.toFixed(4))
            } else if (Date.now() - silenceStartTime > SILENCE_DURATION) {
              // 静默超过阈值，触发完成
              console.log('[VAD] Silence duration exceeded, finishing segment')
              finishContinuousSegment()
            }
          } else {
            // 重置静默计时
            silenceStartTime = 0
          }
        }
      }
      
      // 连接音频节点
      sourceNode.connect(analyser)
      sourceNode.connect(scriptNode)
      scriptNode.connect(audioContext.destination)
      
      // 注意：连续模式下不使用 updateAudioLevel()（requestAnimationFrame）
      // 因为 onaudioprocess 已直接从 PCM 数据更新 audioLevel，避免与 analyser 频域数据冲突
      
      // 设置状态为监听中
      continuousStatus.value = 'listening'
      if (continuousCallbacks) {
        continuousCallbacks.onStatusChange('listening')
      }
      
      console.log('[AudioRecorder] Continuous listening started successfully, AudioContext state:', audioContext.state)
      
    } catch (error) {
      console.error('Failed to start continuous listening:', error)
      isContinuousListening = false
      continuousCallbacks = null
      cleanup()  // 清理已创建的 AudioContext 等资源
      throw error
    }
  }
  
  /**
   * 恢复连续监听（在 AI 回复完成后调用）
   */
  function resumeContinuousListening(): void {
    if (isContinuousListening) {
      // 确保 AudioContext 在运行
      if (audioContext && audioContext.state === 'suspended') {
        audioContext.resume().catch(err => {
          console.warn('[AudioRecorder] Failed to resume AudioContext:', err)
        })
      }
      
      // 重置 VAD 状态
      vadState = 'idle'
      speechFrameCount = 0
      silenceStartTime = 0
      pcmChunks = []
      
      // 设置状态为监听中
      continuousStatus.value = 'listening'
      if (continuousCallbacks) {
        continuousCallbacks.onStatusChange('listening')
      }
      
      console.log('[AudioRecorder] Continuous listening resumed')
    }
  }
  
  /**
   * 停止连续监听模式
   */
  function stopContinuousListening(): void {
    console.log('[AudioRecorder] Stopping continuous listening')
    isContinuousListening = false
    continuousCallbacks = null
    cleanup()
    continuousStatus.value = 'idle'
  }

  // 注意：移除了 onUnmounted 钩子
  // 因为单例状态不应随任何组件卸载而清理
  // 如果需要清理，应由组件自行调用 stopContinuousListening 或 cancelRecording

  return {
    isRecording,
    isSupported,
    audioLevel,
    duration,
    startRecording,
    stopRecording,
    cancelRecording,
    // VAD 连续监听
    continuousStatus,
    startContinuousListening,
    stopContinuousListening,
    resumeContinuousListening
  }
}
