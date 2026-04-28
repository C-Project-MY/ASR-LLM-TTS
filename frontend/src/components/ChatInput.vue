<template>
  <div class="chat-input-container">
    <!-- 连续对话面板 -->
    <div v-if="chatStore.continuousMode" class="continuous-panel">
      <div class="continuous-content">
        <!-- 波形动画 -->
        <div class="continuous-waveform">
          <span 
            v-for="i in 7" 
            :key="i" 
            class="wave-bar"
            :style="{ height: `${getContinuousBarHeight(i)}px` }"
          ></span>
        </div>
        
        <!-- 状态文字 -->
        <div class="continuous-status">
          {{ continuousStatusText }}
        </div>
        
        <!-- 状态指示器（脉冲动画） -->
        <div class="status-indicator" :class="chatStore.continuousStatus">
        </div>
      </div>
      
      <!-- 结束按钮 -->
      <button class="end-continuous-btn" @click="chatStore.stopContinuousMode()">
        <el-icon :size="18"><Close /></el-icon>
        结束对话
      </button>
      
      <div class="continuous-hint">
        说"结束对话"可退出
      </div>
    </div>
    
    <!-- 录音面板（手动模式） -->
    <VoiceRecorder 
      v-else-if="isRecordingMode"
      @send="handleAudioSend"
      @cancel="isRecordingMode = false"
    />
    
    <!-- 常规输入区 -->
    <div v-else class="input-wrapper">
      <textarea
        ref="textareaRef"
        v-model="inputText"
        class="message-input"
        :placeholder="placeholder"
        :disabled="chatStore.isSending"
        @keydown="handleKeydown"
        @input="adjustHeight"
      ></textarea>
      
      <div class="input-actions">
        <!-- 连续对话按钮 -->
        <el-tooltip content="连续语音对话" placement="top">
          <button 
            class="action-btn continuous-btn"
            :class="{ active: chatStore.continuousMode }"
            :disabled="chatStore.isSending"
            @click="chatStore.startContinuousMode()"
          >
            <el-icon :size="20"><Phone /></el-icon>
          </button>
        </el-tooltip>
        
        <!-- 语音按钮 -->
        <el-tooltip content="语音输入" placement="top">
          <button 
            class="action-btn voice-btn"
            :disabled="chatStore.isSending || !isRecordingSupported"
            @click="startVoiceInput"
          >
            <el-icon :size="20"><Microphone /></el-icon>
          </button>
        </el-tooltip>
        
        <!-- 发送/停止按钮 -->
        <el-tooltip :content="chatStore.isStreaming ? '停止生成' : '发送'" placement="top">
          <button 
            v-if="chatStore.isStreaming"
            class="action-btn stop-btn"
            @click="chatStore.stopStreaming"
          >
            <el-icon :size="20"><VideoPause /></el-icon>
          </button>
          <button 
            v-else
            class="action-btn send-btn"
            :disabled="!canSend"
            @click="handleSend"
          >
            <el-icon :size="20"><Promotion /></el-icon>
          </button>
        </el-tooltip>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, nextTick, onMounted, onUnmounted } from 'vue'
import { Microphone, Promotion, VideoPause, Phone, Close } from '@element-plus/icons-vue'
import { useChatStore } from '@/stores/chat'
import { useAudioRecorder } from '@/composables/useAudioRecorder'
import VoiceRecorder from './VoiceRecorder.vue'

const emit = defineEmits<{
  send: [text: string]
  sendAudio: [blob: Blob]
}>()

const chatStore = useChatStore()
const { isSupported: isRecordingSupported, audioLevel } = useAudioRecorder()

const inputText = ref('')
const textareaRef = ref<HTMLTextAreaElement | null>(null)
const isRecordingMode = ref(false)

const placeholder = computed(() => {
  if (chatStore.isSending) {
    return 'AI 正在思考...'
  }
  return '输入消息，Enter 发送，Shift+Enter 换行'
})

const canSend = computed(() => {
  return inputText.value.trim().length > 0 && !chatStore.isSending
})

const continuousStatusText = computed(() => {
  switch (chatStore.continuousStatus) {
    case 'listening': return '正在聆听...'
    case 'recording': return '正在录音...'
    case 'processing': return '正在思考...'
    case 'speaking': return '正在播报...'
    default: return '准备就绪'
  }
})

function getContinuousBarHeight(index: number): number {
  const baseHeight = 6
  const maxExtra = 40
  const level = audioLevel.value
  const variance = Math.sin((index + Date.now() / 150) * 0.6) * 0.3 + 0.7
  return baseHeight + maxExtra * level * variance
}

// 调整文本框高度
function adjustHeight() {
  const textarea = textareaRef.value
  if (!textarea) return
  
  textarea.style.height = 'auto'
  const scrollHeight = textarea.scrollHeight
  const maxHeight = 120 // 约 4 行
  textarea.style.height = `${Math.min(scrollHeight, maxHeight)}px`
}

// 处理键盘事件
function handleKeydown(event: KeyboardEvent) {
  if (event.key === 'Enter' && !event.shiftKey) {
    event.preventDefault()
    handleSend()
  }
}

// 发送消息
function handleSend() {
  if (!canSend.value) return
  
  const text = inputText.value.trim()
  chatStore.sendTextMessage(text)
  inputText.value = ''
  
  nextTick(() => {
    adjustHeight()
  })
}

// 开始语音输入（手动模式）
function startVoiceInput() {
  if (!isRecordingSupported.value) {
    return
  }
  
  // 与连续对话模式互斥
  if (chatStore.continuousMode) {
    console.warn('[ChatInput] Cannot start voice input while continuous mode is active')
    return
  }
  
  isRecordingMode.value = true
}

// 处理语音发送
function handleAudioSend(blob: Blob) {
  isRecordingMode.value = false
  chatStore.sendAudioMessage(blob)
}

onMounted(() => {
  adjustHeight()
})

// 组件卸载时清理连续对话模式
onUnmounted(() => {
  if (chatStore.continuousMode) {
    chatStore.stopContinuousMode()
  }
})
</script>

<style scoped lang="scss">
.chat-input-container {
  padding: 16px;
  background: var(--bg-primary);
  border-top: 1px solid var(--border-lighter);
}

.input-wrapper {
  display: flex;
  gap: 12px;
  align-items: flex-end;
  background: var(--bg-secondary);
  border-radius: var(--radius-lg);
  padding: 8px 12px;
  border: 1px solid var(--border-light);
  transition: border-color var(--transition-fast), box-shadow var(--transition-fast);
  
  &:focus-within {
    border-color: var(--accent-color);
    box-shadow: 0 0 0 2px rgba(64, 158, 255, 0.1);
  }
}

.message-input {
  flex: 1;
  min-height: 24px;
  max-height: 120px;
  padding: 4px 0;
  background: transparent;
  resize: none;
  line-height: 1.5;
  color: var(--text-primary);
  
  &::placeholder {
    color: var(--text-placeholder);
  }
  
  &:disabled {
    cursor: not-allowed;
    opacity: 0.6;
  }
}

.input-actions {
  display: flex;
  gap: 4px;
  flex-shrink: 0;
}

.action-btn {
  width: 36px;
  height: 36px;
  border-radius: var(--radius-md);
  display: flex;
  align-items: center;
  justify-content: center;
  transition: all var(--transition-fast);
  background: transparent;
  color: var(--text-secondary);
  
  &:hover:not(:disabled) {
    background: var(--bg-tertiary);
    color: var(--text-primary);
  }
  
  &:disabled {
    opacity: 0.4;
    cursor: not-allowed;
  }
  
  &.voice-btn:hover:not(:disabled) {
    color: var(--accent-color);
  }
  
  &.send-btn {
    background: var(--accent-color);
    color: #fff;
    
    &:hover:not(:disabled) {
      background: var(--accent-dark);
      color: #fff;
    }
    
    &:disabled {
      background: var(--bg-tertiary);
      color: var(--text-tertiary);
    }
  }
  
  &.stop-btn {
    background: var(--danger-color);
    color: #fff;
    
    &:hover {
      background: #e64646;
    }
  }
}

// 连续对话面板样式
.continuous-panel {
  display: flex;
  flex-direction: column;
  align-items: center;
  padding: 24px 16px 16px;
  background: var(--bg-secondary);
  border-radius: var(--radius-lg);
  border: 2px solid var(--accent-color);
  animation: fadeIn 0.3s ease-out;
}

@keyframes fadeIn {
  from {
    opacity: 0;
    transform: translateY(10px);
  }
  to {
    opacity: 1;
    transform: translateY(0);
  }
}

.continuous-content {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 12px;
  margin-bottom: 20px;
}

.continuous-waveform {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 5px;
  height: 56px;
}

.continuous-waveform .wave-bar {
  width: 5px;
  background: var(--accent-color);
  border-radius: 3px;
  transition: height 0.1s ease;
  min-height: 6px;
}

.continuous-status {
  font-size: 15px;
  font-weight: 500;
  color: var(--text-primary);
}

.status-indicator {
  width: 12px;
  height: 12px;
  border-radius: 50%;
  
  &.listening {
    background: #67c23a;
    animation: pulse 1.5s infinite;
  }
  
  &.recording {
    background: #e6a23c;
    animation: pulse 0.8s infinite;
  }
  
  &.processing {
    background: #409eff;
    animation: pulse 1s infinite;
  }
  
  &.speaking {
    background: #e6a23c;
    animation: pulse 1.2s infinite;
  }
  
  &.idle {
    background: #909399;
  }
}

@keyframes pulse {
  0%, 100% { opacity: 1; transform: scale(1); }
  50% { opacity: 0.5; transform: scale(1.3); }
}

.end-continuous-btn {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 10px 28px;
  background: #f56c6c;
  color: #fff;
  border-radius: var(--radius-round);
  font-size: 14px;
  font-weight: 500;
  transition: all 0.2s;
  
  &:hover {
    background: #e64646;
  }
}

.continuous-hint {
  margin-top: 10px;
  font-size: 12px;
  color: var(--text-tertiary);
}

.continuous-btn {
  &:hover:not(:disabled) {
    color: #67c23a;
  }
  
  &.active {
    color: #f56c6c !important;
    background: rgba(245, 108, 108, 0.1) !important;
  }
}
</style>
