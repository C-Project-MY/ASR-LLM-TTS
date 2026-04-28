import { ref } from 'vue'
import { fetchTTSAudio } from '@/services/api'

/**
 * TTS 音频播放 Composable
 * 单例模式：全局共享播放状态，支持打断
 * 支持逐句流式播报：TTS 队列系统
 * 支持音频预取：入队时立即开始获取音频，消除句间停顿
 */

// TTS 队列项（携带预取 Promise）
interface TTSQueueItem {
  text: string
  voice?: string
  audioPromise: Promise<Blob>  // 入队时立即开始获取
  queuedAt: number             // 入队时间戳，用于调试
}

// 模块顶层定义，使得它们是全局单例状态
const isPlaying = ref(false)
const currentText = ref('')
let currentAudio: HTMLAudioElement | null = null
let onPlaybackEndedCallback: (() => void) | null = null

// TTS 队列系统（预取模式）
const ttsQueue: TTSQueueItem[] = []
let isProcessingQueue = false
let currentVoice: string | undefined = undefined

export function useAudioPlayer() {
  
  function onPlaybackEnded(callback: (() => void) | null) {
    onPlaybackEndedCallback = callback
  }

  /**
   * 清空 TTS 队列并停止当前播放（用于打断/停止）
   * 预取的 Promise 会自然完成但结果不被使用（不需要 abort）
   */
  function clearQueue() {
    ttsQueue.length = 0  // 清空队列，预取的 Promise 会自然完成但结果不被使用
    if (currentAudio) {
      currentAudio.pause()
      currentAudio.currentTime = 0
      URL.revokeObjectURL(currentAudio.src)
      currentAudio = null
    }
    isProcessingQueue = false
    isPlaying.value = false
    currentText.value = ''
  }

  /**
   * 停止当前播放
   */
  function stop() {
    clearQueue()
  }

  /**
   * 将一段文本加入 TTS 队列并开始播放
   * 入队时立即启动音频预取，消除句间停顿
   * @param text 要转换为语音的文本
   * @param voice 可选的语音类型
   */
  function queueTTS(text: string, voice?: string) {
    if (!text.trim()) return
    currentVoice = voice
    
    const queuedAt = Date.now()
    // 立即开始获取 TTS 音频（不等待）
    const audioPromise = fetchTTSAudio(text, voice)
    console.log(`[AudioPlayer] Prefetch started for: "${text.substring(0, 30)}..."`)
    
    ttsQueue.push({ text, voice, audioPromise, queuedAt })
    
    if (!isProcessingQueue) {
      processQueue()
    }
  }

  /**
   * 处理 TTS 队列（从预取的 Promise 获取音频并播放）
   */
  async function processQueue() {
    isProcessingQueue = true
    isPlaying.value = true
    
    while (ttsQueue.length > 0) {
      const item = ttsQueue.shift()!
      currentText.value = item.text
      
      try {
        // 等待预取的音频（大概率已完成，几乎无等待）
        const waitStart = Date.now()
        const audioBlob = await item.audioPromise
        const waitTime = Date.now() - waitStart
        const prefetchTime = Date.now() - item.queuedAt
        console.log(`[AudioPlayer] Prefetch ready for: "${item.text.substring(0, 30)}..." (waited: ${waitTime}ms, total prefetch: ${prefetchTime}ms)`)
        
        const audioUrl = URL.createObjectURL(audioBlob)
        
        await new Promise<void>((resolve) => {
          currentAudio = new Audio(audioUrl)
          currentAudio.onended = () => {
            URL.revokeObjectURL(audioUrl)
            currentAudio = null
            resolve()
          }
          currentAudio.onerror = () => {
            console.error('[AudioPlayer] TTS playback error for:', item.text)
            URL.revokeObjectURL(audioUrl)
            currentAudio = null
            resolve()  // 出错也继续
          }
          currentAudio.play().catch((e) => {
            console.error('[AudioPlayer] TTS play() failed:', e)
            resolve()
          })
        })
      } catch (error) {
        console.error('[AudioPlayer] TTS prefetch failed:', error)
        // 继续处理下一个
      }
    }
    
    isProcessingQueue = false
    isPlaying.value = false
    currentText.value = ''
    // 整个队列播完后通知外部
    onPlaybackEndedCallback?.()
  }

  /**
   * 播放 TTS 音频（非流式场景，清空队列后单独播放）
   * @param text 要转换为语音的文本
   * @param voice 可选的语音类型
   */
  async function playTTS(text: string, voice?: string) {
    // 清空队列并停止当前播放
    clearQueue()
    
    if (!text.trim()) return
    
    // 使用队列机制播放
    queueTTS(text, voice)
  }

  return {
    isPlaying,
    currentText,
    playTTS,
    stop,
    onPlaybackEnded,
    queueTTS,
    clearQueue
  }
}
