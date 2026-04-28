<template>
  <aside class="sidebar" :class="{ collapsed: chatStore.sidebarCollapsed }">
    <!-- Logo 区域 -->
    <div class="sidebar-header">
      <div class="logo">
        <el-icon :size="28"><ChatDotRound /></el-icon>
        <span v-if="!chatStore.sidebarCollapsed" class="logo-text">语音交互AI</span>
      </div>
      <button 
        class="collapse-btn"
        @click="chatStore.toggleSidebar"
      >
        <el-icon :size="18">
          <Fold v-if="!chatStore.sidebarCollapsed" />
          <Expand v-else />
        </el-icon>
      </button>
    </div>
    
    <!-- 新建对话 -->
    <div class="sidebar-actions">
      <el-tooltip 
        :content="chatStore.sidebarCollapsed ? '新建对话' : ''" 
        placement="right"
        :disabled="!chatStore.sidebarCollapsed"
      >
        <button class="new-chat-btn" @click="handleNewChat">
          <el-icon :size="18"><Plus /></el-icon>
          <span v-if="!chatStore.sidebarCollapsed">新建对话</span>
        </button>
      </el-tooltip>
    </div>
    
    <!-- 对话列表 -->
    <div class="conversation-list">
      <div 
        class="conversation-item active"
        v-if="chatStore.hasMessages"
      >
        <el-icon :size="16"><ChatLineSquare /></el-icon>
        <span v-if="!chatStore.sidebarCollapsed" class="conversation-title">
          {{ currentConversationTitle }}
        </span>
      </div>
      
      <div 
        v-if="!chatStore.hasMessages && !chatStore.sidebarCollapsed" 
        class="empty-hint"
      >
        暂无对话
      </div>
    </div>
    
    <!-- 底部操作区 -->
    <div class="sidebar-footer">
      <!-- 主题切换 -->
      <el-tooltip 
        :content="chatStore.isDarkMode ? '切换到浅色' : '切换到深色'" 
        placement="right"
      >
        <button class="footer-btn" @click="chatStore.toggleDarkMode">
          <el-icon :size="18">
            <Sunny v-if="chatStore.isDarkMode" />
            <Moon v-else />
          </el-icon>
          <span v-if="!chatStore.sidebarCollapsed">
            {{ chatStore.isDarkMode ? '浅色模式' : '深色模式' }}
          </span>
        </button>
      </el-tooltip>
      
      <!-- 系统状态 -->
      <el-tooltip 
        :content="statusTooltip" 
        placement="right"
      >
        <div class="status-indicator">
          <span 
            class="status-dot" 
            :class="chatStore.status.status"
          ></span>
          <span v-if="!chatStore.sidebarCollapsed" class="status-text">
            {{ statusText }}
          </span>
        </div>
      </el-tooltip>
    </div>
  </aside>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { 
  ChatDotRound, 
  Plus, 
  ChatLineSquare,
  Sunny,
  Moon,
  Fold,
  Expand
} from '@element-plus/icons-vue'
import { useChatStore } from '@/stores/chat'
import { ElMessageBox } from 'element-plus'

const chatStore = useChatStore()

// 当前对话标题（取第一条消息的前 20 字符）
const currentConversationTitle = computed(() => {
  if (!chatStore.hasMessages) return '新对话'
  const firstMessage = chatStore.messages[0]
  const title = firstMessage?.content || '新对话'
  return title.length > 20 ? title.slice(0, 20) + '...' : title
})

// 状态文本
const statusText = computed(() => {
  switch (chatStore.status.status) {
    case 'ready':
      return '已连接'
    case 'loading':
      return '连接中'
    case 'error':
      return '已断开'
    default:
      return '未知'
  }
})

// 状态提示
const statusTooltip = computed(() => {
  const status = chatStore.status
  let text = statusText.value
  if (status.message) {
    text += `\n${status.message}`
  }
  return text
})

// 新建对话
async function handleNewChat() {
  if (!chatStore.hasMessages) return
  
  try {
    await ElMessageBox.confirm(
      '确定要清空当前对话吗？',
      '新建对话',
      {
        confirmButtonText: '确定',
        cancelButtonText: '取消',
        type: 'warning'
      }
    )
    chatStore.clearMessages()
  } catch {
    // 用户取消
  }
}
</script>

<style scoped lang="scss">
.sidebar {
  width: 260px;
  height: 100%;
  display: flex;
  flex-direction: column;
  background: var(--bg-primary);
  border-right: 1px solid var(--border-lighter);
  transition: width var(--transition-normal);
  
  &.collapsed {
    width: 64px;
  }
}

.sidebar-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 16px;
  border-bottom: 1px solid var(--border-lighter);
}

.logo {
  display: flex;
  align-items: center;
  gap: 10px;
  color: var(--accent-color);
}

.logo-text {
  font-size: 16px;
  font-weight: 600;
  color: var(--text-primary);
  white-space: nowrap;
}

.collapse-btn {
  width: 28px;
  height: 28px;
  border-radius: var(--radius-sm);
  display: flex;
  align-items: center;
  justify-content: center;
  background: transparent;
  color: var(--text-secondary);
  transition: all var(--transition-fast);
  
  &:hover {
    background: var(--bg-secondary);
    color: var(--text-primary);
  }
}

.sidebar-actions {
  padding: 12px;
}

.new-chat-btn {
  width: 100%;
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  padding: 10px 16px;
  background: var(--bg-secondary);
  border-radius: var(--radius-md);
  color: var(--text-primary);
  font-size: 14px;
  transition: all var(--transition-fast);
  
  &:hover {
    background: var(--bg-tertiary);
  }
  
  .collapsed & {
    padding: 10px;
  }
}

.conversation-list {
  flex: 1;
  overflow-y: auto;
  padding: 0 12px;
}

.conversation-item {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px 12px;
  border-radius: var(--radius-md);
  color: var(--text-secondary);
  cursor: pointer;
  transition: all var(--transition-fast);
  
  &:hover {
    background: var(--bg-secondary);
  }
  
  &.active {
    background: var(--bg-tertiary);
    color: var(--text-primary);
  }
  
  .collapsed & {
    justify-content: center;
    padding: 10px;
  }
}

.conversation-title {
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 13px;
}

.empty-hint {
  text-align: center;
  color: var(--text-tertiary);
  font-size: 13px;
  padding: 20px;
}

.sidebar-footer {
  padding: 12px;
  border-top: 1px solid var(--border-lighter);
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.footer-btn {
  width: 100%;
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px 12px;
  border-radius: var(--radius-md);
  background: transparent;
  color: var(--text-secondary);
  font-size: 13px;
  transition: all var(--transition-fast);
  
  &:hover {
    background: var(--bg-secondary);
    color: var(--text-primary);
  }
  
  .collapsed & {
    justify-content: center;
    padding: 10px;
  }
}

.status-indicator {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 8px 12px;
  
  .collapsed & {
    justify-content: center;
    padding: 8px;
  }
}

.status-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  flex-shrink: 0;
  
  &.ready {
    background: var(--success-color);
    box-shadow: 0 0 6px var(--success-color);
  }
  
  &.loading {
    background: var(--warning-color);
    animation: pulse 1.5s ease-in-out infinite;
  }
  
  &.error {
    background: var(--danger-color);
  }
}

.status-text {
  font-size: 12px;
  color: var(--text-tertiary);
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
