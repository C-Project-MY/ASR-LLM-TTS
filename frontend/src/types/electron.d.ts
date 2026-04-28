export interface ElectronAPI {
  // Python 后端管理
  startBackend: () => Promise<boolean>
  stopBackend: () => Promise<void>
  getBackendStatus: () => Promise<string>
  
  // 后端日志监听
  onBackendLog: (callback: (log: string) => void) => void
  onBackendStatus: (callback: (status: string) => void) => void
  
  // 移除监听器
  removeBackendLogListener: () => void
  removeBackendStatusListener: () => void
  
  // 应用控制
  minimizeWindow: () => Promise<void>
  maximizeWindow: () => Promise<void>
  closeWindow: () => Promise<void>
  
  // 系统信息
  getAppVersion: () => Promise<string>
  getPlatform: string
}

declare global {
  interface Window {
    electronAPI?: ElectronAPI
  }
}

export {}
