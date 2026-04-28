<template>
  <div class="voice-recorder">
    <div class="recorder-content">
      <!-- 波形动画 -->
      <div class="waveform">
        <span 
          v-for="i in 5" 
          :key="i" 
          class="wave-bar"
          :style="{ height: `${getBarHeight(i)}px` }"
        ></span>
      </div>
      
      <!-- 录音时长 -->
      <div class="duration">
        {{ formattedDuration }}
      </div>
      
      <!-- 提示文字 -->
      <div class="hint">
        {{ isRecording ? '正在录音...' : '准备录音' }}
      </div>
    </div>
    
    <div class="recorder-actions">
      <!-- 取消按钮 -->
      <button class="cancel-btn" @click="handleCancel">
        <el-icon :size="20"><Close /></el-icon>
        取消
      </button>
      
      <!-- 完成按钮 -->
      <button 
        class="finish-btn"
        :disabled="!isRecording || duration < 0.5"
        @click="handleFinish"
      >
        <el-icon :size="20"><Check /></el-icon>
        发送
      </button>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted } from 'vue'
import { Close, Check } from '@element-plus/icons-vue'
import { useAudioRecorder } from '@/composables/useAudioRecorder'

const emit = defineEmits<{
  send: [blob: Blob]
  cancel: []
}>()

const { 
  isRecording, 
  audioLevel, 
  duration, 
  startRecording, 
  stopRecording, 
  cancelRecording 
} = useAudioRecorder()

// 格式化时长
const formattedDuration = computed(() => {
  const minutes = Math.floor(duration.value / 60)
  const seconds = Math.floor(duration.value % 60)
  return `${minutes.toString().padStart(2, '0')}:${seconds.toString().padStart(2, '0')}`
})

// 计算波形条高度
function getBarHeight(index: number): number {
  const baseHeight = 8
  const maxExtra = 32
  // 根据音量和位置计算高度
  const level = audioLevel.value
  const variance = Math.sin((index + Date.now() / 200) * 0.5) * 0.3 + 0.7
  return baseHeight + maxExtra * level * variance
}

// 处理取消
function handleCancel() {
  cancelRecording()
  emit('cancel')
}

// 处理完成
async function handleFinish() {
  if (!isRecording.value || duration.value < 0.5) return
  
  try {
    const blob = await stopRecording()
    emit('send', blob)
  } catch (error) {
    console.error('Failed to stop recording:', error)
    emit('cancel')
  }
}

onMounted(async () => {
  try {
    await startRecording()
  } catch (error) {
    console.error('Failed to start recording:', error)
    emit('cancel')
  }
})

onUnmounted(() => {
  if (isRecording.value) {
    cancelRecording()
  }
})
</script>

<style scoped lang="scss">
.voice-recorder {
  background: var(--bg-secondary);
  border-radius: var(--radius-lg);
  padding: 20px;
  border: 1px solid var(--accent-color);
  animation: fadeIn 0.2s ease-out;
}

.recorder-content {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 12px;
  margin-bottom: 20px;
}

.waveform {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 4px;
  height: 48px;
}

.wave-bar {
  width: 4px;
  background: var(--accent-color);
  border-radius: 2px;
  transition: height 0.1s ease;
  min-height: 8px;
}

.duration {
  font-size: 28px;
  font-weight: 600;
  color: var(--text-primary);
  font-variant-numeric: tabular-nums;
}

.hint {
  font-size: 13px;
  color: var(--text-secondary);
}

.recorder-actions {
  display: flex;
  justify-content: center;
  gap: 20px;
}

.cancel-btn,
.finish-btn {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 10px 24px;
  border-radius: var(--radius-round);
  font-size: 14px;
  font-weight: 500;
  transition: all var(--transition-fast);
}

.cancel-btn {
  background: var(--bg-tertiary);
  color: var(--text-secondary);
  
  &:hover {
    background: var(--bg-primary);
    color: var(--text-primary);
  }
}

.finish-btn {
  background: var(--accent-color);
  color: #fff;
  
  &:hover:not(:disabled) {
    background: var(--accent-dark);
  }
  
  &:disabled {
    opacity: 0.5;
    cursor: not-allowed;
  }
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
</style>
