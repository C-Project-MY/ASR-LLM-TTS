<template>
  <div class="system-status">
    <div class="status-indicator">
      <span 
        class="status-dot" 
        :class="statusClass"
      ></span>
      <span class="status-text">{{ statusText }}</span>
    </div>
    
    <div class="status-info">
      <span v-if="chatStore.modelName" class="model-name">
        <el-icon><Cpu /></el-icon>
        {{ chatStore.modelName }}
      </span>
      
      <div class="feature-badges">
        <el-tag 
          v-if="chatStore.config.RAG_ENABLED" 
          type="success" 
          size="small"
          effect="plain"
        >
          RAG
        </el-tag>
        <el-tag 
          v-if="chatStore.config.TOOLS_ENABLED" 
          type="warning" 
          size="small"
          effect="plain"
        >
          工具箱
        </el-tag>
        <el-tag 
          v-if="chatStore.status.tts?.status" 
          type="primary" 
          size="small"
          effect="plain"
          :title="ttsTooltip"
        >
          TTS{{ chatStore.status.tts?.type ? ` (${chatStore.status.tts.type})` : '' }}
        </el-tag>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted } from 'vue'
import { Cpu } from '@element-plus/icons-vue'
import { useChatStore } from '@/stores/chat'

const chatStore = useChatStore()

const statusClass = computed(() => {
  switch (chatStore.status.status) {
    case 'ready':
      return 'ready'
    case 'loading':
      return 'loading'
    case 'error':
      return 'error'
    default:
      return 'loading'
  }
})

const statusText = computed(() => {
  switch (chatStore.status.status) {
    case 'ready':
      return '系统就绪'
    case 'loading':
      return '连接中...'
    case 'error':
      return '连接失败'
    default:
      return '未知状态'
  }
})

const ttsTooltip = computed(() => {
  const tts = chatStore.status.tts
  if (!tts) return ''
  const parts = []
  if (tts.voice) parts.push(`语音: ${tts.voice}`)
  if (tts.type) parts.push(`类型: ${tts.type}`)
  return parts.join(', ') || 'TTS 已启用'
})

// 定时轮询状态
let pollInterval: number | null = null

onMounted(() => {
  // 首次获取
  chatStore.fetchStatus()
  chatStore.fetchConfig()
  
  // 每 30 秒轮询一次
  pollInterval = window.setInterval(() => {
    chatStore.fetchStatus()
  }, 30000)
})

onUnmounted(() => {
  if (pollInterval) {
    clearInterval(pollInterval)
  }
})
</script>

<style scoped lang="scss">
.system-status {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 8px 16px;
  background: var(--bg-secondary);
  border-bottom: 1px solid var(--border-lighter);
  min-height: 40px;
}

.status-indicator {
  display: flex;
  align-items: center;
  gap: 8px;
}

.status-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  
  &.ready {
    background-color: var(--success-color);
    box-shadow: 0 0 8px var(--success-color);
  }
  
  &.loading {
    background-color: var(--warning-color);
    animation: pulse 1.5s ease-in-out infinite;
  }
  
  &.error {
    background-color: var(--danger-color);
  }
}

.status-text {
  font-size: 13px;
  color: var(--text-secondary);
}

.status-info {
  display: flex;
  align-items: center;
  gap: 12px;
}

.model-name {
  display: flex;
  align-items: center;
  gap: 4px;
  font-size: 12px;
  color: var(--text-tertiary);
  
  .el-icon {
    font-size: 14px;
  }
}

.feature-badges {
  display: flex;
  gap: 6px;
}

@keyframes pulse {
  0%, 100% {
    opacity: 1;
  }
  50% {
    opacity: 0.5;
  }
}
</style>
