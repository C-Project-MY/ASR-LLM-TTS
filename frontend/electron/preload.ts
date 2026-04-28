import { contextBridge, ipcRenderer } from 'electron'

// 定义暴露给渲染进程的 API
const electronAPI = {
  // Python 后端管理
  startBackend: (): Promise<boolean> => ipcRenderer.invoke('start-backend'),
  stopBackend: (): Promise<void> => ipcRenderer.invoke('stop-backend'),
  getBackendStatus: (): Promise<string> => ipcRenderer.invoke('get-backend-status'),
  
  // 后端日志监听
  onBackendLog: (callback: (log: string) => void): void => {
    ipcRenderer.on('backend-log', (_event, log) => callback(log))
  },
  onBackendStatus: (callback: (status: string) => void): void => {
    ipcRenderer.on('backend-status', (_event, status) => callback(status))
  },
  
  // 移除监听器
  removeBackendLogListener: (): void => {
    ipcRenderer.removeAllListeners('backend-log')
  },
  removeBackendStatusListener: (): void => {
    ipcRenderer.removeAllListeners('backend-status')
  },
  
  // 应用控制
  minimizeWindow: (): Promise<void> => ipcRenderer.invoke('minimize-window'),
  maximizeWindow: (): Promise<void> => ipcRenderer.invoke('maximize-window'),
  closeWindow: (): Promise<void> => ipcRenderer.invoke('close-window'),
  
  // 系统信息
  getAppVersion: (): Promise<string> => ipcRenderer.invoke('get-app-version'),
  getPlatform: process.platform
}

// 安全地暴露 API 给渲染进程
contextBridge.exposeInMainWorld('electronAPI', electronAPI)

// 导出类型供 TypeScript 使用
export type ElectronAPI = typeof electronAPI
