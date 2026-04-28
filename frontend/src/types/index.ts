// 消息类型
export interface ChatMessage {
  id: string
  role: 'user' | 'assistant' | 'system'
  content: string
  timestamp: number
  intent?: string
  emotion?: string
  isStreaming?: boolean
}

// 系统状态
export interface SystemStatus {
  status: 'loading' | 'ready' | 'error'
  models: {
    asr: boolean
    llm: boolean
    rag: boolean
    tools: boolean
  }
  tts?: {
    status: boolean
    voice?: string
    type?: string
  }
  message?: string
}

// 配置
export interface SystemConfig {
  FLAG_KWS_USED: number
  FLAG_SV_USED: number
  RAG_ENABLED: boolean
  TOOLS_ENABLED: boolean
  HOTWORDS_ENABLED: boolean
  ASR_CORRECTION_ENABLED: boolean
  LLM_MODEL: string
  MEMORY_MAX_ROUNDS: number
  RAG_TOP_K: number
  SET_KWS: string
  THRED_SV: number
}

// SSE 事件
export interface SSEEvent {
  type: 'asr_result' | 'intent' | 'token' | 'done' | 'error' | 'heartbeat'
  content?: string
  text?: string
  intent?: string
  tool?: string
  full_text?: string
  tts_enabled?: boolean
  error?: string
  message?: string  // 兼容后端 error 事件的 message 字段
}
