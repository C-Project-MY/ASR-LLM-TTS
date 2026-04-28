<template>
  <div 
    class="message-bubble"
    :class="[message.role, { streaming: message.isStreaming }]"
  >
    <!-- AI 头像 -->
    <div v-if="message.role === 'assistant'" class="avatar ai-avatar">
      <el-icon :size="20"><ChatDotRound /></el-icon>
    </div>
    
    <div class="bubble-content">
      <!-- 意图/情感标签 -->
      <div v-if="message.intent || message.emotion" class="message-tags">
        <el-tag 
          v-if="message.intent" 
          size="small" 
          :type="intentTagType"
          effect="light"
        >
          {{ intentLabel }}
        </el-tag>
        <span v-if="message.emotion" class="emotion-icon">
          {{ emotionIcon }}
        </span>
      </div>
      
      <!-- 消息内容 -->
      <div 
        class="message-text"
        v-html="renderedContent"
      ></div>
      
      <!-- 流式光标 -->
      <span v-if="message.isStreaming" class="streaming-cursor">|</span>
      
      <!-- TTS 播放按钮 - 仅 AI 消息显示 -->
      <div v-if="message.role === 'assistant' && message.content && !message.isStreaming" class="tts-controls">
        <button 
          class="tts-play-btn"
          @click="handleTTSPlay"
          :class="{ 'playing': isCurrentPlaying }"
          title="播放语音"
        >
          <span class="tts-icon">{{ isCurrentPlaying ? '⏹' : '🔊' }}</span>
        </button>
      </div>
      
      <!-- 时间戳 -->
      <div class="message-time">
        {{ formattedTime }}
      </div>
    </div>
    
    <!-- 用户头像 -->
    <div v-if="message.role === 'user'" class="avatar user-avatar">
      <el-icon :size="20"><User /></el-icon>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { ChatDotRound, User } from '@element-plus/icons-vue'
import { marked } from 'marked'
import type { ChatMessage } from '@/types'
import { useAudioPlayer } from '@/composables/useAudioPlayer'

const props = defineProps<{
  message: ChatMessage
}>()

const { isPlaying, currentText, playTTS, stop } = useAudioPlayer()

// 配置 marked
marked.setOptions({
  breaks: true,
  gfm: true
})

// 简单的 HTML 净化函数
function sanitizeHtml(html: string): string {
  const allowedTags = ['p', 'br', 'strong', 'em', 'code', 'pre', 'ul', 'ol', 'li', 'a', 'blockquote', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6']
  const tagPattern = /<\/?([a-z][a-z0-9]*)\b[^>]*>/gi
  
  return html.replace(tagPattern, (match, tag) => {
    if (allowedTags.includes(tag.toLowerCase())) {
      // 对于 a 标签，移除危险属性
      if (tag.toLowerCase() === 'a') {
        return match.replace(/\s+(on\w+|javascript:)[^\s>]*/gi, '')
      }
      return match
    }
    return ''
  })
}

// 渲染 Markdown 内容
const renderedContent = computed(() => {
  if (!props.message.content) return ''
  
  // 使用 marked 渲染 Markdown
  const html = marked(props.message.content) as string
  
  // 简单净化 HTML
  return sanitizeHtml(html)
})

// 格式化时间
const formattedTime = computed(() => {
  const date = new Date(props.message.timestamp)
  return date.toLocaleTimeString('zh-CN', { 
    hour: '2-digit', 
    minute: '2-digit' 
  })
})

// 意图标签类型
const intentTagType = computed(() => {
  switch (props.message.intent) {
    case 'finance':
      return 'warning'
    case 'auto':
      return 'success'
    case 'chat':
    default:
      return 'info'
  }
})

// 意图标签文本
const intentLabel = computed(() => {
  switch (props.message.intent) {
    case 'finance':
      return '金融'
    case 'auto':
      return '汽车'
    case 'chat':
      return '闲聊'
    default:
      return props.message.intent
  }
})

// 情感图标
const emotionIcon = computed(() => {
  const emotion = props.message.emotion?.toLowerCase()
  switch (emotion) {
    case '笑声':
    case 'laugh':
      return '😄'
    case '叹气':
    case 'sigh':
      return '😔'
    case '咳嗽':
    case 'cough':
      return '😷'
    case '哭泣':
    case 'cry':
      return '😢'
    default:
      return ''
  }
})

// TTS 播放状态
const isCurrentPlaying = computed(() => {
  return isPlaying.value && currentText.value === props.message.content
})

function handleTTSPlay() {
  if (isCurrentPlaying.value) {
    stop()
  } else {
    playTTS(props.message.content)
  }
}
</script>

<style scoped lang="scss">
.message-bubble {
  display: flex;
  gap: 12px;
  padding: 12px 16px;
  animation: slideUp 0.3s ease-out;
  
  &.user {
    flex-direction: row-reverse;
    
    .bubble-content {
      background: var(--accent-color);
      color: #fff;
      border-radius: var(--radius-lg) var(--radius-sm) var(--radius-lg) var(--radius-lg);
      
      .message-time {
        color: rgba(255, 255, 255, 0.7);
      }
      
      :deep(a) {
        color: #fff;
        text-decoration: underline;
      }
      
      :deep(code) {
        background: rgba(255, 255, 255, 0.2);
        color: #fff;
      }
    }
  }
  
  &.assistant {
    .bubble-content {
      background: var(--bg-tertiary);
      color: var(--text-primary);
      border-radius: var(--radius-sm) var(--radius-lg) var(--radius-lg) var(--radius-lg);
    }
  }
  
  &.streaming {
    .bubble-content {
      min-height: 40px;
    }
  }
}

.avatar {
  flex-shrink: 0;
  width: 36px;
  height: 36px;
  border-radius: 50%;
  display: flex;
  align-items: center;
  justify-content: center;
  
  &.ai-avatar {
    background: linear-gradient(135deg, var(--accent-color), var(--accent-dark));
    color: #fff;
  }
  
  &.user-avatar {
    background: var(--bg-tertiary);
    color: var(--text-secondary);
  }
}

.bubble-content {
  max-width: 70%;
  min-width: 60px;
  padding: 10px 14px;
  position: relative;
  word-break: break-word;
  
  :deep(p) {
    margin: 0;
    
    & + p {
      margin-top: 8px;
    }
  }
  
  :deep(code) {
    font-family: 'Monaco', 'Menlo', 'Ubuntu Mono', monospace;
    font-size: 13px;
    background: var(--bg-secondary);
    padding: 2px 6px;
    border-radius: var(--radius-sm);
  }
  
  :deep(pre) {
    margin: 8px 0;
    padding: 12px;
    background: var(--bg-primary);
    border-radius: var(--radius-md);
    overflow-x: auto;
    
    code {
      background: none;
      padding: 0;
    }
  }
  
  :deep(ul), :deep(ol) {
    margin: 8px 0;
    padding-left: 20px;
  }
  
  :deep(blockquote) {
    margin: 8px 0;
    padding-left: 12px;
    border-left: 3px solid var(--border-color);
    color: var(--text-secondary);
  }
}

.message-tags {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-bottom: 6px;
}

.emotion-icon {
  font-size: 16px;
}

.message-text {
  line-height: 1.6;
  font-size: 14px;
}

.streaming-cursor {
  display: inline-block;
  color: var(--accent-color);
  animation: blink 1s step-end infinite;
  font-weight: bold;
  margin-left: 2px;
}

.message-time {
  font-size: 11px;
  color: var(--text-tertiary);
  margin-top: 6px;
  text-align: right;
}

.tts-controls {
  display: flex;
  align-items: center;
  margin-top: 4px;
}

.tts-play-btn {
  background: none;
  border: none;
  cursor: pointer;
  padding: 2px 6px;
  border-radius: 4px;
  font-size: 14px;
  opacity: 0.6;
  transition: opacity 0.2s, background-color 0.2s;
  
  &:hover {
    opacity: 1;
    background-color: rgba(0, 0, 0, 0.05);
  }
  
  &.playing {
    opacity: 1;
    
    .tts-icon {
      animation: pulse 1s ease-in-out infinite;
    }
  }
}

@keyframes pulse {
  0%, 100% { opacity: 1; }
  50% { opacity: 0.4; }
}

@keyframes slideUp {
  from {
    opacity: 0;
    transform: translateY(10px);
  }
  to {
    opacity: 1;
    transform: translateY(0);
  }
}

@keyframes blink {
  0%, 100% {
    opacity: 1;
  }
  50% {
    opacity: 0;
  }
}
</style>
