import { defineStore } from 'pinia'
import { ref, computed, watch } from 'vue'
import type { ChatMessage, SystemStatus, SystemConfig } from '@/types'
import { 
  sendChatMessage, 
  sendAudioMessage, 
  getSystemStatus, 
  getSystemConfig,
  clearHistory 
} from '@/services/api'
import { useAudioPlayer } from '@/composables/useAudioPlayer'
import { useAudioRecorder } from '@/composables/useAudioRecorder'

export const useChatStore = defineStore('chat', () => {
  // ============== 单例实例（在 store 级别创建一次） ==============
  const recorder = useAudioRecorder()
  const player = useAudioPlayer()
  
  // ============== 状态 ==============
  const messages = ref<ChatMessage[]>([])
  const status = ref<SystemStatus>({
    status: 'loading',
    models: {
      asr: false,
      llm: false,
      rag: false,
      tools: false
    }
  })
  const config = ref<SystemConfig>({
    FLAG_KWS_USED: 0,
    FLAG_SV_USED: 0,
    RAG_ENABLED: false,
    TOOLS_ENABLED: false,
    HOTWORDS_ENABLED: false,
    ASR_CORRECTION_ENABLED: false,
    LLM_MODEL: '',
    MEMORY_MAX_ROUNDS: 10,
    RAG_TOP_K: 3,
    SET_KWS: '',
    THRED_SV: 0.5
  })
  
  // UI 状态
  const isRecording = ref(false)
  const isSending = ref(false)
  const currentStreamingMessageId = ref<string | null>(null)
  const isDarkMode = ref(false)
  const sidebarCollapsed = ref(false)
  
  // TTS 状态
  const ttsEnabled = ref(true)
  const ttsVoice = ref('zh-CN-XiaoxiaoNeural')
  
  // 逐句 TTS 缓冲
  let sentenceBuffer = ''
  let isFirstSentence = true
  
  // 中英文句子结束标点
  const SENTENCE_DELIMITERS = /([。！？!?；;\n])/
  // 小停顿符（用于拆分超长句子）
  const CLAUSE_DELIMITERS = /([，,、：:])/
  
  // 最小句子长度（避免太短的句子单独发送）
  const MIN_SENTENCE_LENGTH = 3
  // 最大句子长度（超过此长度的句子按逗号再拆）
  const MAX_SENTENCE_LENGTH = 30
  // 首句最大长度（首句优先发送，长度更短）
  const FIRST_SENTENCE_MAX = 15
  
  /**
   * 去除 markdown 格式，保留纯文本用于 TTS 播报
   */
  function stripMarkdown(text: string): string {
    const result = text
      // 去除标题 # ## ### 等
      .replace(/^#{1,6}\s+/gm, '')
      // 去除加粗 **text** 或 __text__
      .replace(/\*\*(.*?)\*\*/g, '$1')
      .replace(/__(.*?)__/g, '$1')
      // 去除斜体 *text* 或 _text_
      .replace(/\*(.*?)\*/g, '$1')
      .replace(/_(.*?)_/g, '$1')
      // 去除删除线 ~~text~~
      .replace(/~~(.*?)~~/g, '$1')
      // 去除行内代码 `code`
      .replace(/`([^`]+)`/g, '$1')
      // 去除代码块 ```...```
      .replace(/```[\s\S]*?```/g, '')
      // 去除链接 [text](url) → text
      .replace(/\[([^\]]+)\]\([^)]+\)/g, '$1')
      // 去除图片 ![alt](url)
      .replace(/!\[([^\]]*)\]\([^)]+\)/g, '')
      // 去除无序列表符号 - * +
      .replace(/^[\s]*[-*+]\s+/gm, '')
      // 去除有序列表数字 1. 2. 3.
      .replace(/^[\s]*\d+\.\s+/gm, '')
      // 去除引用 >
      .replace(/^>\s+/gm, '')
      // 去除水平线 --- *** ___
      .replace(/^[-*_]{3,}\s*$/gm, '')
      // 压缩多个空行为一个
      .replace(/\n{3,}/g, '\n\n')
      .trim()

    // 异常检测：全是重复特殊字符则返回空
    if (result && result.length > 3) {
      const stripped = result.replace(/\s/g, '')
      const charSet = new Set(stripped)
      if (charSet.size <= 2 && [...charSet].every(c => '!！。？；'.includes(c))) {
        console.warn('[TTS] 检测到异常重复字符文本，跳过播报')
        return ''
      }
    }

    return result
  }

  /**
   * 将文本拆分为合适长度并加入 TTS 队列
   */
  function splitAndQueue(text: string) {
    const maxLen = isFirstSentence ? FIRST_SENTENCE_MAX : MAX_SENTENCE_LENGTH

    if (text.length <= maxLen) {
      player.queueTTS(text, ttsVoice.value)
      isFirstSentence = false
      return
    }

    // 超长句子按逗号等小停顿符再拆
    const clauses = text.split(CLAUSE_DELIMITERS)
    let current = ''

    for (let i = 0; i < clauses.length; i++) {
      const part = clauses[i]

      if ((current + part).length > maxLen && current.trim()) {
        // 当前累积已超长，先发送
        player.queueTTS(current.trim(), ttsVoice.value)
        isFirstSentence = false
        current = part
      } else {
        current += part
      }
    }

    // 剩余部分
    if (current.trim()) {
      player.queueTTS(current.trim(), ttsVoice.value)
      isFirstSentence = false
    }
  }

  /**
   * 将缓冲区中的完整句子发送到 TTS 队列
   * @param force 是否强制发送剩余内容（用于流式结束时）
   */
  function flushSentenceToTTS(force = false) {
    if (!sentenceBuffer.trim()) return

    if (force) {
      const cleanText = stripMarkdown(sentenceBuffer.trim())
      if (cleanText && cleanText.length >= MIN_SENTENCE_LENGTH) {
        // 强制 flush 时也要拆分过长句子
        splitAndQueue(cleanText)
      }
      sentenceBuffer = ''
      return
    }

    // 按句子边界拆分
    // split 会产生 [text, delimiter, text, delimiter, ...] 的交替形式
    const parts = sentenceBuffer.split(SENTENCE_DELIMITERS)

    let consumed = ''
    for (let i = 0; i < parts.length - 1; i += 2) {
      const text = parts[i]
      const delimiter = parts[i + 1] || ''
      const sentence = text + delimiter

      // 只发送有意义的句子
      if (sentence.trim() && sentence.trim().length >= MIN_SENTENCE_LENGTH) {
        const cleanText = stripMarkdown(sentence.trim())
        if (cleanText) {
          splitAndQueue(cleanText)
        }
      }
      consumed += sentence
    }

    // 保留最后一段（还没遇到结束标点的部分）
    sentenceBuffer = sentenceBuffer.slice(consumed.length)
  }

  /**
   * 重置句子缓冲区（每次新发送开始时调用）
   */
  function resetSentenceBuffer() {
    sentenceBuffer = ''
    isFirstSentence = true
  }
  
  // 连续对话状态
  const continuousMode = ref(false)
  const continuousStatus = ref('idle')  // idle / listening / recording / processing / speaking
  
  // 当前请求控制器（用于取消）
  let currentAbortController: AbortController | null = null

  // ============== 计算属性 ==============
  const isReady = computed(() => status.value.status === 'ready')
  const hasMessages = computed(() => messages.value.length > 0)
  const lastMessage = computed(() => 
    messages.value.length > 0 ? messages.value[messages.value.length - 1] : null
  )
  const isStreaming = computed(() => currentStreamingMessageId.value !== null)
  const modelName = computed(() => config.value.LLM_MODEL || status.value.message || '')

  // ============== 初始化 ==============
  // 从 localStorage 恢复深色模式设置
  const savedDarkMode = localStorage.getItem('darkMode')
  if (savedDarkMode) {
    isDarkMode.value = savedDarkMode === 'true'
  } else {
    // 检测系统偏好
    isDarkMode.value = window.matchMedia('(prefers-color-scheme: dark)').matches
  }

  // 监听深色模式变化，同步到 DOM
  watch(isDarkMode, (dark) => {
    if (dark) {
      document.documentElement.classList.add('dark')
    } else {
      document.documentElement.classList.remove('dark')
    }
    localStorage.setItem('darkMode', String(dark))
  }, { immediate: true })

  // ============== 方法 ==============
  function generateMessageId(): string {
    return `msg_${Date.now()}_${Math.random().toString(36).substring(2, 9)}`
  }

  function addMessage(message: ChatMessage) {
    messages.value.push(message)
  }

  function updateMessage(id: string, updates: Partial<ChatMessage>) {
    const index = messages.value.findIndex(m => m.id === id)
    if (index !== -1) {
      messages.value[index] = { ...messages.value[index], ...updates }
    }
  }

  function appendToken(messageId: string, token: string) {
    const index = messages.value.findIndex(m => m.id === messageId)
    if (index !== -1) {
      messages.value[index].content += token
    }
  }

  function finishStreaming(messageId: string, fullText: string) {
    const index = messages.value.findIndex(m => m.id === messageId)
    if (index !== -1) {
      messages.value[index].content = fullText
      messages.value[index].isStreaming = false
    }
    currentStreamingMessageId.value = null
    isSending.value = false
  }

  function clearMessages() {
    messages.value = []
    clearHistory().catch(console.error)
  }

  function setStatus(newStatus: SystemStatus) {
    status.value = newStatus
  }

  function setConfig(newConfig: SystemConfig) {
    config.value = newConfig
  }

  function updateConfig(updates: Partial<SystemConfig>) {
    config.value = { ...config.value, ...updates }
  }

  function setRecording(recording: boolean) {
    isRecording.value = recording
  }

  function setSending(sending: boolean) {
    isSending.value = sending
  }

  function setStreamingMessageId(id: string | null) {
    currentStreamingMessageId.value = id
  }

  function toggleDarkMode() {
    isDarkMode.value = !isDarkMode.value
  }

  function toggleSidebar() {
    sidebarCollapsed.value = !sidebarCollapsed.value
  }

  function toggleTTS() {
    if (continuousMode.value) return  // 连续模式下不允许关闭 TTS
    ttsEnabled.value = !ttsEnabled.value
    // 关闭TTS时停止当前播放
    if (!ttsEnabled.value) {
      player.stop()
    }
  }

  /**
   * 发送文字消息
   */
  function sendTextMessage(text: string) {
    if (!text.trim() || isSending.value) return
    
    // 重置句子缓冲区
    resetSentenceBuffer()
    
    // 1. 创建用户消息
    const userMessage: ChatMessage = {
      id: generateMessageId(),
      role: 'user',
      content: text.trim(),
      timestamp: Date.now()
    }
    addMessage(userMessage)
    
    // 2. 创建 AI 占位消息
    const aiMessage: ChatMessage = {
      id: generateMessageId(),
      role: 'assistant',
      content: '',
      timestamp: Date.now(),
      isStreaming: true
    }
    addMessage(aiMessage)
    
    // 3. 设置状态
    isSending.value = true
    currentStreamingMessageId.value = aiMessage.id
    
    // 4. 调用 API
    currentAbortController = sendChatMessage(text.trim(), {
      onIntent: (intent, tool) => {
        if (intent) {
          updateMessage(aiMessage.id, { intent })
        }
      },
      onToken: (token) => {
        appendToken(aiMessage.id, token)  // UI 显示保留原始 markdown
        if (ttsEnabled.value) {
          // TTS 缓冲使用去除 markdown 的文本
          const cleanToken = stripMarkdown(token)
          if (cleanToken) {
            sentenceBuffer += cleanToken
            flushSentenceToTTS(false)
          }
        }
      },
      onDone: (fullText: string, ttsEnabled_server?: boolean) => {
        finishStreaming(aiMessage.id, fullText)
        currentAbortController = null
        // flush 剩余句子到 TTS 队列
        if (ttsEnabled.value && ttsEnabled_server !== false) {
          flushSentenceToTTS(true)
        }
      },
      onError: (error) => {
        finishStreaming(aiMessage.id, `抱歉，发生了错误：${error}`)
        currentAbortController = null
        // 出错时清空缓冲区
        resetSentenceBuffer()
      }
    })
  }

  /**
   * 发送语音消息
   */
  function sendAudioMessageAction(audioBlob: Blob) {
    if (isSending.value) return
    
    // 重置句子缓冲区
    resetSentenceBuffer()
    
    // 1. 创建用户消息占位（等待 ASR 结果）
    const userMessage: ChatMessage = {
      id: generateMessageId(),
      role: 'user',
      content: '🎙️ 正在识别语音...',
      timestamp: Date.now()
    }
    addMessage(userMessage)
    
    // 2. 创建 AI 占位消息
    const aiMessage: ChatMessage = {
      id: generateMessageId(),
      role: 'assistant',
      content: '',
      timestamp: Date.now(),
      isStreaming: true
    }
    addMessage(aiMessage)
    
    // 3. 设置状态
    isSending.value = true
    currentStreamingMessageId.value = aiMessage.id
    
    // 4. 调用 API
    currentAbortController = sendAudioMessage(audioBlob, {
      onAsrResult: (text) => {
        // 更新用户消息为识别结果
        updateMessage(userMessage.id, { content: text || '（未识别到语音）' })
      },
      onIntent: (intent, tool) => {
        if (intent) {
          updateMessage(aiMessage.id, { intent })
        }
      },
      onToken: (token) => {
        appendToken(aiMessage.id, token)  // UI 显示保留原始 markdown
        if (ttsEnabled.value) {
          // TTS 缓冲使用去除 markdown 的文本
          const cleanToken = stripMarkdown(token)
          if (cleanToken) {
            sentenceBuffer += cleanToken
            flushSentenceToTTS(false)
          }
        }
      },
      onDone: (fullText: string, ttsEnabled_server?: boolean) => {
        finishStreaming(aiMessage.id, fullText)
        currentAbortController = null
        // flush 剩余句子到 TTS 队列
        if (ttsEnabled.value && ttsEnabled_server !== false) {
          flushSentenceToTTS(true)
        }
      },
      onError: (error) => {
        finishStreaming(aiMessage.id, `抱歉，发生了错误：${error}`)
        currentAbortController = null
        // 出错时清空缓冲区
        resetSentenceBuffer()
      }
    })
  }

  /**
   * 连续对话模式专用的音频发送方法
   */
  function sendAudioMessageContinuous(audioBlob: Blob) {
    if (!continuousMode.value) return
    
    // 重置句子缓冲区
    resetSentenceBuffer()
    
    // 1. 创建用户消息占位
    const userMessage: ChatMessage = {
      id: generateMessageId(),
      role: 'user',
      content: '🎙️ 正在识别语音...',
      timestamp: Date.now()
    }
    addMessage(userMessage)
    
    // 2. 创建 AI 占位消息
    const aiMessage: ChatMessage = {
      id: generateMessageId(),
      role: 'assistant',
      content: '',
      timestamp: Date.now(),
      isStreaming: true
    }
    addMessage(aiMessage)
    
    // 3. 设置状态
    isSending.value = true
    currentStreamingMessageId.value = aiMessage.id
    
    // 用于保存 ASR 识别文本，检测结束词
    let asrText = ''
    
    // 4. 调用 API（使用 try-catch 确保异常时重置 isSending）
    try {
      currentAbortController = sendAudioMessage(audioBlob, {
        onAsrResult: (text) => {
          asrText = text || ''
          updateMessage(userMessage.id, { content: text || '（未识别到语音）' })
          
          // 检查结束词
          const endWords = ['结束对话', '退出对话', '停止对话', '结束', '退出']
          if (endWords.some(w => asrText.includes(w))) {
            // 用户说了结束词，标记需要退出
            updateMessage(userMessage.id, { content: asrText + '（已退出连续对话）' })
          }
        },
        onIntent: (intent, tool) => {
          if (intent) {
            updateMessage(aiMessage.id, { intent })
          }
        },
        onToken: (token) => {
          appendToken(aiMessage.id, token)  // UI 显示保留原始 markdown
          if (ttsEnabled.value) {
            // TTS 缓冲使用去除 markdown 的文本
            const cleanToken = stripMarkdown(token)
            if (cleanToken) {
              sentenceBuffer += cleanToken
              flushSentenceToTTS(false)
            }
          }
        },
        onDone: (fullText: string, ttsEnabled_server?: boolean) => {
          finishStreaming(aiMessage.id, fullText)
          isSending.value = false  // 显式确保重置
          currentAbortController = null
          
          // 检查是否需要退出连续模式
          const endWords = ['结束对话', '退出对话', '停止对话', '结束', '退出']
          if (endWords.some(w => asrText.includes(w))) {
            stopContinuousMode()
            return
          }
          
          // flush 剩余句子到 TTS 队列
          continuousStatus.value = 'speaking'
          flushSentenceToTTS(true)
          // 注意：不再调用 player.playTTS(fullText, ttsVoice.value)
          // TTS 已在 onToken 中逐句发送，队列播完后会触发 onPlaybackEnded
        },
        onError: (error) => {
          console.error('[Chat] sendAudioMessageContinuous onError:', error)
          finishStreaming(aiMessage.id, `语音识别失败: ${error}`)
          isSending.value = false  // 确保重置
          currentAbortController = null
          // 出错时清空缓冲区
          resetSentenceBuffer()
          
          // 出错后也恢复监听
          if (continuousMode.value) {
            continuousStatus.value = 'listening'
            setTimeout(() => {
              if (continuousMode.value) {
                recorder.resumeContinuousListening()
              }
            }, 1000)
          }
        }
      })
    } catch (e) {
      console.error('[Chat] sendAudioMessageContinuous exception:', e)
      isSending.value = false  // 异常时确保重置
      currentStreamingMessageId.value = null
      currentAbortController = null
      // 出错时清空缓冲区
      resetSentenceBuffer()
      
      // 更新消息显示异常
      finishStreaming(aiMessage.id, `发送失败: ${e}`)
      
      // 异常后也恢复监听
      if (continuousMode.value) {
        continuousStatus.value = 'listening'
        setTimeout(() => {
          if (continuousMode.value) {
            recorder.resumeContinuousListening()
          }
        }, 1000)
      }
    }
  }

  /**
   * 启动连续对话模式
   */
  function startContinuousMode() {
    if (continuousMode.value || isSending.value) return
    
    continuousMode.value = true
    ttsEnabled.value = true  // 连续对话必须开 TTS
    
    // 注册 TTS 播放结束回调 → 自动恢复监听
    player.onPlaybackEnded(() => {
      if (continuousMode.value) {
        continuousStatus.value = 'listening'
        // 延迟 500ms 恢复监听，避免录到 TTS 的尾音
        setTimeout(() => {
          if (continuousMode.value) {
            recorder.resumeContinuousListening()
          }
        }, 500)
      }
    })
    
    // 启动 VAD 连续监听
    recorder.startContinuousListening({
      onSpeechEnd: (blob: Blob) => {
        continuousStatus.value = 'processing'
        sendAudioMessageContinuous(blob)
      },
      onStatusChange: (status: string) => {
        continuousStatus.value = status
      }
    }).catch((error: any) => {
      console.error('Failed to start continuous listening:', error)
      continuousMode.value = false
      continuousStatus.value = 'idle'
      player.onPlaybackEnded(null)
    })
  }

  /**
   * 停止连续对话模式
   */
  function stopContinuousMode() {
    continuousMode.value = false
    continuousStatus.value = 'idle'
    
    recorder.stopContinuousListening()
    
    // 清除播放结束回调
    player.onPlaybackEnded(null)
    
    // 如果正在播放 TTS，停止并清空队列
    player.clearQueue()
    
    // 清空句子缓冲区
    resetSentenceBuffer()
  }

  /**
   * 停止当前流式输出
   */
  function stopStreaming() {
    if (currentAbortController) {
      currentAbortController.abort()
      currentAbortController = null
    }
    if (currentStreamingMessageId.value) {
      const msg = messages.value.find(m => m.id === currentStreamingMessageId.value)
      if (msg) {
        msg.isStreaming = false
        msg.content += '\n\n_[已停止]_'
      }
      currentStreamingMessageId.value = null
    }
    isSending.value = false
    // 清空 TTS 队列
    player.clearQueue()
    // 清空句子缓冲区
    resetSentenceBuffer()
  }

  /**
   * 获取系统状态
   */
  async function fetchStatus() {
    try {
      const newStatus = await getSystemStatus()
      setStatus(newStatus)
    } catch (error) {
      setStatus({
        status: 'error',
        models: { asr: false, llm: false, rag: false, tools: false },
        message: '无法连接到服务器'
      })
    }
  }

  /**
   * 获取系统配置
   */
  async function fetchConfig() {
    try {
      const newConfig = await getSystemConfig()
      setConfig(newConfig)
    } catch (error) {
      console.error('Failed to fetch config:', error)
    }
  }

  return {
    // 状态
    messages,
    status,
    config,
    isRecording,
    isSending,
    currentStreamingMessageId,
    isDarkMode,
    sidebarCollapsed,
    ttsEnabled,
    ttsVoice,
    continuousMode,
    continuousStatus,
    // 从 recorder 暴露的状态（供 ChatInput.vue 使用）
    recorderAudioLevel: recorder.audioLevel,
    // 计算属性
    isReady,
    hasMessages,
    lastMessage,
    isStreaming,
    modelName,
    // 方法
    addMessage,
    updateMessage,
    appendToken,
    finishStreaming,
    clearMessages,
    setStatus,
    setConfig,
    updateConfig,
    setRecording,
    setSending,
    setStreamingMessageId,
    toggleDarkMode,
    toggleSidebar,
    toggleTTS,
    generateMessageId,
    sendTextMessage,
    sendAudioMessage: sendAudioMessageAction,
    stopStreaming,
    fetchStatus,
    fetchConfig,
    startContinuousMode,
    stopContinuousMode,
  }
})
