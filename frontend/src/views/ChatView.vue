<template>
  <div class="chat-view">
    <!-- 侧边栏 -->
    <Sidebar />
    
    <!-- 主内容区 -->
    <main class="main-content">
      <!-- 顶部状态栏 -->
      <SystemStatus />
      
      <!-- 消息列表 -->
      <div class="messages-container" ref="messagesContainerRef">
        <!-- 空状态 -->
        <div v-if="!chatStore.hasMessages" class="empty-state">
          <div class="empty-icon">
            <el-icon :size="64"><ChatDotSquare /></el-icon>
          </div>
          <h2 class="empty-title">开始新对话</h2>
          <p class="empty-desc">
            输入文字或点击麦克风开始语音对话
          </p>
          <div class="quick-prompts">
            <button 
              v-for="prompt in quickPrompts" 
              :key="prompt"
              class="prompt-btn"
              @click="handleQuickPrompt(prompt)"
            >
              {{ prompt }}
            </button>
          </div>
        </div>
        
        <!-- 消息列表 -->
        <div v-else class="messages-list">
          <TransitionGroup name="message">
            <MessageBubble 
              v-for="message in chatStore.messages"
              :key="message.id"
              :message="message"
            />
          </TransitionGroup>
        </div>
        
        <!-- 滚动到底部按钮 -->
        <Transition name="fade">
          <button 
            v-if="showScrollButton"
            class="scroll-bottom-btn"
            @click="scrollToBottom"
          >
            <el-icon><ArrowDown /></el-icon>
          </button>
        </Transition>
      </div>
      
      <!-- 工具栏 -->
      <div class="chat-toolbar">
        <div 
          class="tts-toggle" 
          :class="{ locked: chatStore.continuousMode }"
          @click="chatStore.toggleTTS()" 
          :title="chatStore.continuousMode ? '连续对话模式下自动开启语音播报' : (chatStore.ttsEnabled ? '关闭语音播报' : '开启语音播报')"
        >
          <span class="tts-toggle-icon">{{ chatStore.ttsEnabled ? '🔊' : '🔇' }}</span>
          <span class="tts-toggle-label">{{ chatStore.continuousMode ? '语音播报(锁定)' : (chatStore.ttsEnabled ? '语音播报' : '静音模式') }}</span>
        </div>
      </div>
      
      <!-- 输入区域 -->
      <ChatInput />
    </main>
  </div>
</template>

<script setup lang="ts">
import { ref, watch, nextTick, onMounted, onUnmounted } from 'vue'
import { ChatDotSquare, ArrowDown } from '@element-plus/icons-vue'
import { useChatStore } from '@/stores/chat'
import Sidebar from '@/components/Sidebar.vue'
import SystemStatus from '@/components/SystemStatus.vue'
import MessageBubble from '@/components/MessageBubble.vue'
import ChatInput from '@/components/ChatInput.vue'

const chatStore = useChatStore()

const messagesContainerRef = ref<HTMLElement | null>(null)
const showScrollButton = ref(false)

// 快捷提示
const quickPrompts = [
  '你好，介绍一下你自己',
  '今天天气怎么样？',
  '给我讲个笑话',
  '帮我写一首诗'
]

// 处理快捷提示点击
function handleQuickPrompt(prompt: string) {
  chatStore.sendTextMessage(prompt)
}

// 滚动到底部
function scrollToBottom(smooth = true) {
  if (!messagesContainerRef.value) return
  
  messagesContainerRef.value.scrollTo({
    top: messagesContainerRef.value.scrollHeight,
    behavior: smooth ? 'smooth' : 'auto'
  })
}

// 检查是否需要显示滚动按钮
function checkScrollPosition() {
  if (!messagesContainerRef.value) return
  
  const { scrollTop, scrollHeight, clientHeight } = messagesContainerRef.value
  const distanceFromBottom = scrollHeight - scrollTop - clientHeight
  showScrollButton.value = distanceFromBottom > 100
}

// 监听消息变化，自动滚动
watch(
  () => chatStore.messages.length,
  () => {
    nextTick(() => {
      scrollToBottom(true)
    })
  }
)

// 监听流式输出，自动滚动
watch(
  () => chatStore.lastMessage?.content,
  () => {
    if (chatStore.isStreaming) {
      nextTick(() => {
        // 流式输出时不使用平滑滚动，避免跳动
        scrollToBottom(false)
      })
    }
  }
)

onMounted(() => {
  // 监听滚动事件
  messagesContainerRef.value?.addEventListener('scroll', checkScrollPosition)
})

onUnmounted(() => {
  messagesContainerRef.value?.removeEventListener('scroll', checkScrollPosition)
})
</script>

<style scoped lang="scss">
.chat-view {
  display: flex;
  width: 100%;
  height: 100%;
  background: var(--bg-primary);
}

.main-content {
  flex: 1;
  display: flex;
  flex-direction: column;
  min-width: 0;
  height: 100%;
}

.messages-container {
  flex: 1;
  overflow-y: auto;
  position: relative;
}

.empty-state {
  height: 100%;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  padding: 40px;
  text-align: center;
}

.empty-icon {
  color: var(--accent-color);
  margin-bottom: 24px;
  opacity: 0.8;
}

.empty-title {
  font-size: 24px;
  font-weight: 600;
  color: var(--text-primary);
  margin: 0 0 12px 0;
}

.empty-desc {
  font-size: 15px;
  color: var(--text-secondary);
  margin: 0 0 32px 0;
}

.quick-prompts {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  justify-content: center;
  max-width: 500px;
}

.prompt-btn {
  padding: 10px 18px;
  background: var(--bg-secondary);
  border-radius: var(--radius-round);
  color: var(--text-secondary);
  font-size: 13px;
  transition: all var(--transition-fast);
  
  &:hover {
    background: var(--bg-tertiary);
    color: var(--text-primary);
  }
}

.messages-list {
  padding: 16px 0;
}

.chat-toolbar {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  padding: 6px 16px;
  background: var(--bg-primary);
  border-top: 1px solid var(--border-lighter);
}

.tts-toggle {
  display: flex;
  align-items: center;
  gap: 4px;
  padding: 4px 10px;
  border-radius: 16px;
  cursor: pointer;
  font-size: 12px;
  user-select: none;
  background: rgba(64, 158, 255, 0.1);
  color: #409eff;
  transition: all 0.2s;
  
  &:hover {
    background: rgba(64, 158, 255, 0.2);
  }
  
  &.locked {
    opacity: 0.6;
    cursor: not-allowed;
  }
  
  .tts-toggle-icon {
    font-size: 14px;
  }
}

.scroll-bottom-btn {
  position: absolute;
  bottom: 20px;
  right: 20px;
  width: 40px;
  height: 40px;
  border-radius: 50%;
  background: var(--bg-primary);
  color: var(--text-secondary);
  box-shadow: var(--shadow-md);
  display: flex;
  align-items: center;
  justify-content: center;
  transition: all var(--transition-fast);
  
  &:hover {
    background: var(--bg-secondary);
    color: var(--accent-color);
  }
}

// 消息动画
.message-enter-active {
  transition: all 0.3s ease-out;
}

.message-leave-active {
  transition: all 0.2s ease-in;
}

.message-enter-from {
  opacity: 0;
  transform: translateY(20px);
}

.message-leave-to {
  opacity: 0;
  transform: translateX(-20px);
}

// 移动端适配
@media (max-width: 768px) {
  .chat-view {
    :deep(.sidebar) {
      position: absolute;
      left: 0;
      top: 0;
      bottom: 0;
      z-index: 100;
      transform: translateX(-100%);
      transition: transform var(--transition-normal);
      
      &:not(.collapsed) {
        transform: translateX(0);
        box-shadow: var(--shadow-lg);
      }
    }
  }
  
  .quick-prompts {
    max-width: 100%;
  }
  
  .prompt-btn {
    font-size: 12px;
    padding: 8px 14px;
  }
}
</style>
