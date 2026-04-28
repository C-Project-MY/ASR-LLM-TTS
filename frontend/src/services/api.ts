import type { SystemStatus, SystemConfig, SSEEvent } from '@/types'

// 根据协议判断 API 基础 URL（Electron 生产模式下使用 file:// 协议）
const isFileProtocol = window.location.protocol === 'file:'
const BASE_URL = isFileProtocol ? 'http://localhost:8000/api' : '/api'
const WS_BASE_URL = isFileProtocol ? 'ws://localhost:8000' : `ws://${window.location.host}`

/**
 * 通用 fetch 封装
 */
async function request<T>(
  endpoint: string,
  options: RequestInit = {}
): Promise<T> {
  const url = `${BASE_URL}${endpoint}`
  
  const defaultHeaders: HeadersInit = {
    'Content-Type': 'application/json'
  }

  const config: RequestInit = {
    ...options,
    headers: {
      ...defaultHeaders,
      ...options.headers
    }
  }

  const response = await fetch(url, config)

  if (!response.ok) {
    const errorData = await response.json().catch(() => ({}))
    throw new Error(errorData.detail || `HTTP error! status: ${response.status}`)
  }

  return response.json()
}

/**
 * GET 请求
 */
export async function get<T>(endpoint: string): Promise<T> {
  return request<T>(endpoint, { method: 'GET' })
}

/**
 * POST 请求
 */
export async function post<T>(endpoint: string, data?: unknown): Promise<T> {
  return request<T>(endpoint, {
    method: 'POST',
    body: data ? JSON.stringify(data) : undefined
  })
}

/**
 * DELETE 请求
 */
export async function del<T>(endpoint: string): Promise<T> {
  return request<T>(endpoint, { method: 'DELETE' })
}

/**
 * 获取系统状态
 */
export async function getSystemStatus(): Promise<SystemStatus> {
  const response = await get<{
    status: string
    models: { asr: string; llm: string }
    modules: Record<string, boolean>
    tts?: { status: boolean; voice?: string; type?: string }
  }>('/status')
  
  return {
    status: response.status === 'ready' ? 'ready' : 'loading',
    models: {
      asr: response.modules?.sensevoice ?? false,
      llm: response.modules?.llm_client ?? false,
      rag: response.modules?.rag_manager ?? false,
      tools: response.modules?.toolbox ?? false
    },
    tts: response.tts,
    message: `模型: ${response.models?.llm || 'Unknown'}`
  }
}

/**
 * 获取系统配置
 */
export async function getSystemConfig(): Promise<SystemConfig> {
  const response = await get<{
    llm_model: string
    rag_enabled: boolean
    tools_enabled: boolean
    hotwords_enabled: boolean
    asr_correction_enabled: boolean
    memory_max_rounds: number
    rag_top_k: number
  }>('/config')
  
  return {
    FLAG_KWS_USED: 0,
    FLAG_SV_USED: 0,
    RAG_ENABLED: response.rag_enabled,
    TOOLS_ENABLED: response.tools_enabled,
    HOTWORDS_ENABLED: response.hotwords_enabled,
    ASR_CORRECTION_ENABLED: response.asr_correction_enabled,
    LLM_MODEL: response.llm_model,
    MEMORY_MAX_ROUNDS: response.memory_max_rounds,
    RAG_TOP_K: response.rag_top_k,
    SET_KWS: '',
    THRED_SV: 0.5
  }
}

/**
 * 更新系统配置
 */
export async function updateSystemConfig(config: Partial<SystemConfig>): Promise<SystemConfig> {
  return post<SystemConfig>('/config', config)
}

/**
 * 获取对话历史
 */
export async function getHistory(): Promise<Array<{ role: string; content: string }>> {
  return get<Array<{ role: string; content: string }>>('/history')
}

/**
 * 清空对话历史
 */
export async function clearHistory(): Promise<void> {
  await del<{ status: string }>('/history')
}

/**
 * 调用后端 TTS 接口获取音频
 * @param text 要转换为语音的文本
 * @param voice 可选的语音类型
 * @returns 音频 Blob 数据
 */
export async function fetchTTSAudio(text: string, voice?: string): Promise<Blob> {
  const response = await fetch(`${BASE_URL.replace('/api', '')}/api/tts`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      text,
      ...(voice && { voice })
    })
  })
  
  if (!response.ok) {
    throw new Error(`TTS request failed: ${response.status}`)
  }
  
  return response.blob()
}

/**
 * SSE 事件回调类型
 */
export interface SSECallbacks {
  onAsrResult?: (text: string, emotionTags?: string[]) => void
  onIntent?: (intent: string, tool?: string, persona?: string) => void
  onToken?: (token: string) => void
  onDone?: (fullText: string, ttsEnabled?: boolean) => void
  onError?: (error: string) => void
}

/**
 * 解析 SSE 数据行
 */
function parseSSELine(line: string): SSEEvent | null {
  if (!line.startsWith('data:')) return null
  
  const dataStr = line.slice(5).trim()
  if (!dataStr) return null
  
  try {
    return JSON.parse(dataStr) as SSEEvent
  } catch {
    console.error('Failed to parse SSE data:', dataStr)
    return null
  }
}

/**
 * 分发 SSE 事件到对应回调
 */
function dispatchSSEEvent(event: SSEEvent, callbacks: SSECallbacks) {
  switch (event.type) {
    case 'asr_result':
      callbacks.onAsrResult?.(event.text || '')
      break
    case 'intent':
      callbacks.onIntent?.(event.intent || '', event.tool, event.content)
      break
    case 'token':
      callbacks.onToken?.(event.content || '')
      break
    case 'done':
      callbacks.onDone?.(event.full_text || '', event.tts_enabled)
      break
    case 'error': {
      const msg = event.error || event.message || 'Unknown error'
      callbacks.onError?.(msg)
      break
    }
    case 'heartbeat':
      // 心跳保活，不需要处理，reader.read() 返回数据会自动重置超时
      console.log('[SSE] Heartbeat:', event.message || '')
      break
  }
}

// SSE 读取超时时间（120秒，给工具执行留足时间，后端会每10秒发心跳保活）
const SSE_READ_TIMEOUT = 120000

/**
 * 发送文字消息并通过 SSE 接收流式响应
 * @param text 用户输入文本
 * @param callbacks SSE 事件回调
 * @returns AbortController 用于取消请求
 */
export function sendChatMessage(
  text: string,
  callbacks: SSECallbacks
): AbortController {
  const controller = new AbortController()
  
  const fetchSSE = async () => {
    let reader: ReadableStreamDefaultReader<Uint8Array> | null = null
    
    try {
      const response = await fetch(`${BASE_URL}/chat`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json'
        },
        body: JSON.stringify({ text }),
        signal: controller.signal
      })
      
      if (!response.ok) {
        throw new Error(`HTTP error! status: ${response.status}`)
      }
      
      reader = response.body?.getReader() || null
      if (!reader) {
        throw new Error('No response body reader')
      }
      
      const decoder = new TextDecoder()
      let buffer = ''
      
      while (true) {
        let timeoutId: ReturnType<typeof setTimeout> | undefined
        const timeoutPromise = new Promise<never>((_, reject) => {
          timeoutId = setTimeout(() => reject(new Error('SSE_READ_TIMEOUT')), SSE_READ_TIMEOUT)
        })
        
        try {
          const { done, value } = await Promise.race([
            reader.read(),
            timeoutPromise
          ])
          clearTimeout(timeoutId)
          
          if (done) break
          
          buffer += decoder.decode(value, { stream: true })
          const lines = buffer.split('\n')
          
          // 保留最后一个不完整的行
          buffer = lines.pop() || ''
          
          for (const line of lines) {
            const trimmedLine = line.trim()
            if (!trimmedLine) continue
            
            const event = parseSSELine(trimmedLine)
            if (event) {
              dispatchSSEEvent(event, callbacks)
            }
          }
        } catch (readError) {
          clearTimeout(timeoutId)
          throw readError  // 让外层 catch 处理
        }
      }
      
      // 处理 buffer 中可能残留的最后一行（没有尾部换行符的情况）
      if (buffer.trim()) {
        const event = parseSSELine(buffer.trim())
        if (event) {
          dispatchSSEEvent(event, callbacks)
        }
      }
    } catch (error) {
      if ((error as Error).name === 'AbortError') {
        console.log('Request aborted')
        return
      }
      
      // SSE 读取超时
      if ((error as Error).message === 'SSE_READ_TIMEOUT') {
        console.error('[SSE] Read timeout - no data for 120s, aborting')
        try { reader?.cancel() } catch {}
        controller.abort()
        callbacks.onError?.('响应超时，请重试')
        return
      }

      console.error('SSE fetch error:', error)
      callbacks.onError?.((error as Error).message || 'Connection error')
    }
  }

  fetchSSE()
  return controller
}

/**
 * 发送音频消息并通过 SSE 接收流式响应
 * @param audioBlob 音频 Blob 数据
 * @param callbacks SSE 事件回调
 * @returns AbortController 用于取消请求
 */
export function sendAudioMessage(
  audioBlob: Blob,
  callbacks: SSECallbacks
): AbortController {
  const controller = new AbortController()
  
  const fetchSSE = async () => {
    let reader: ReadableStreamDefaultReader<Uint8Array> | null = null
    
    try {
      const formData = new FormData()
      formData.append('file', audioBlob, 'recording.wav')
      
      const response = await fetch(`${BASE_URL}/audio`, {
        method: 'POST',
        body: formData,
        signal: controller.signal
      })
      
      if (!response.ok) {
        throw new Error(`HTTP error! status: ${response.status}`)
      }
      
      reader = response.body?.getReader() || null
      if (!reader) {
        throw new Error('No response body reader')
      }
      
      const decoder = new TextDecoder()
      let buffer = ''
      
      while (true) {
        let timeoutId: ReturnType<typeof setTimeout> | undefined
        const timeoutPromise = new Promise<never>((_, reject) => {
          timeoutId = setTimeout(() => reject(new Error('SSE_READ_TIMEOUT')), SSE_READ_TIMEOUT)
        })
        
        try {
          const { done, value } = await Promise.race([
            reader.read(),
            timeoutPromise
          ])
          clearTimeout(timeoutId)
          
          if (done) break
          
          buffer += decoder.decode(value, { stream: true })
          const lines = buffer.split('\n')
          
          buffer = lines.pop() || ''
          
          for (const line of lines) {
            const trimmedLine = line.trim()
            if (!trimmedLine) continue
            
            const event = parseSSELine(trimmedLine)
            if (event) {
              dispatchSSEEvent(event, callbacks)
            }
          }
        } catch (readError) {
          clearTimeout(timeoutId)
          throw readError  // 让外层 catch 处理
        }
      }
      
      // 处理 buffer 中可能残留的最后一行（没有尾部换行符的情况）
      if (buffer.trim()) {
        const event = parseSSELine(buffer.trim())
        if (event) {
          dispatchSSEEvent(event, callbacks)
        }
      }
    } catch (error) {
      if ((error as Error).name === 'AbortError') {
        console.log('Request aborted')
        return
      }
      
      // SSE 读取超时
      if ((error as Error).message === 'SSE_READ_TIMEOUT') {
        console.error('[SSE] Read timeout - no data for 120s, aborting')
        try { reader?.cancel() } catch {}
        controller.abort()
        callbacks.onError?.('响应超时，请重试')
        return
      }

      console.error('SSE fetch error:', error)
      callbacks.onError?.((error as Error).message || 'Connection error')
    }
  }

  fetchSSE()
  return controller
}
