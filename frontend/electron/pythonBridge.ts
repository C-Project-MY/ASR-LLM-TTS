import { spawn, ChildProcess, execSync } from 'child_process'
import { join, dirname } from 'path'
import { fileURLToPath } from 'url'
import { EventEmitter } from 'events'
import { existsSync, readFileSync } from 'fs'
import { app } from 'electron'
import http from 'http'

// ESM 中获取 __dirname
const __filename = fileURLToPath(import.meta.url)
const __dirname = dirname(__filename)

export type BackendStatus = 'stopped' | 'starting' | 'running' | 'stopping' | 'error'

export class PythonBridge extends EventEmitter {
  private process: ChildProcess | null = null
  private status: BackendStatus = 'stopped'
  private isDev: boolean
  private healthCheckInterval: NodeJS.Timeout | null = null

  constructor(isDev: boolean) {
    super()
    this.isDev = isDev
  }

  /**
   * 获取 Python 可执行文件路径
   */
  private getPythonPath(): string {
    if (this.isDev) {
      // 开发模式：使用系统 python
      // 尝试使用 conda 环境或系统 python
      try {
        // 尝试获取 conda 环境中的 python
        const condaPath = execSync('where python', { encoding: 'utf-8' }).split('\n')[0].trim()
        if (condaPath && existsSync(condaPath)) {
          return condaPath
        }
      } catch {
        // 忽略错误，使用默认 python
      }
      return 'python'
    } else {
      // 生产模式：使用打包后的 backend.exe
      const resourcesPath = process.resourcesPath
      const backendPath = join(resourcesPath, 'backend', 'backend.exe')
      if (existsSync(backendPath)) {
        return backendPath
      }
      // 回退到 python
      return 'python'
    }
  }

  /**
   * 获取后端工作目录
   */
  private getBackendWorkDir(): string {
    if (this.isDev) {
      // 开发模式：后端代码在项目根目录
      // 从 frontend 目录向上一级
      return join(__dirname, '..', '..', 'backend')
    } else {
      // 生产模式：在 resources/backend 目录
      return join(process.resourcesPath, 'backend')
    }
  }

  /**
   * 获取后端脚本路径
   */
  private getBackendScript(): string {
    if (this.isDev) {
      return 'api_server.py'
    } else {
      // 生产模式下可能是打包后的 exe
      return ''
    }
  }

  /**
   * 加载环境变量
   */
  private loadEnvVars(): Record<string, string> {
    const envVars: Record<string, string> = { ...process.env } as Record<string, string>
    
    const workDir = this.getBackendWorkDir()
    let envFile = join(workDir, '.env')
    
    if (existsSync(envFile)) {
      try {
        const envContent = readFileSync(envFile, 'utf-8')
        const lines = envContent.split('\n')
        
        for (const line of lines) {
          const trimmedLine = line.trim()
          if (trimmedLine && !trimmedLine.startsWith('#')) {
            const [key, ...valueParts] = trimmedLine.split('=')
            if (key && valueParts.length > 0) {
              const value = valueParts.join('=').replace(/^["']|["']$/g, '')
              envVars[key.trim()] = value
            }
          }
        }
      } catch (error) {
        this.emit('log', `[WARN] Failed to load .env file: ${error}`)
      }
    }
    
    return envVars
  }

  /**
   * 启动 Python 后端进程
   */
  async start(): Promise<void> {
    if (this.process) {
      this.emit('log', '[INFO] Backend is already running')
      return
    }

    this.setStatus('starting')
    this.emit('log', '[INFO] Starting Python backend...')

    const pythonPath = this.getPythonPath()
    const workDir = this.getBackendWorkDir()
    const script = this.getBackendScript()
    const envVars = this.loadEnvVars()

    this.emit('log', `[INFO] Python path: ${pythonPath}`)
    this.emit('log', `[INFO] Work directory: ${workDir}`)
    this.emit('log', `[INFO] Script: ${script}`)

    try {
      if (this.isDev || script) {
        // 开发模式：运行 python api_server.py
        this.process = spawn(pythonPath, [script], {
          cwd: workDir,
          env: envVars,
          stdio: ['ignore', 'pipe', 'pipe'],
          windowsHide: true
        })
      } else {
        // 生产模式：直接运行 backend.exe
        this.process = spawn(pythonPath, [], {
          cwd: workDir,
          env: envVars,
          stdio: ['ignore', 'pipe', 'pipe'],
          windowsHide: true
        })
      }

      // 监听 stdout
      this.process.stdout?.on('data', (data: Buffer) => {
        const log = data.toString().trim()
        this.emit('log', log)
        
        // 检测启动成功标志
        if (log.includes('Uvicorn running on') || log.includes('Application startup complete')) {
          this.setStatus('running')
          this.emit('log', '[INFO] Backend started successfully')
          this.startHealthCheck()
        }
      })

      // 监听 stderr
      this.process.stderr?.on('data', (data: Buffer) => {
        const log = data.toString().trim()
        this.emit('log', `[STDERR] ${log}`)
      })

      // 进程退出
      this.process.on('exit', (code, signal) => {
        this.emit('log', `[INFO] Backend process exited with code ${code}, signal ${signal}`)
        this.process = null
        this.stopHealthCheck()
        
        if (this.status !== 'stopping') {
          this.setStatus('error')
        } else {
          this.setStatus('stopped')
        }
      })

      // 进程错误
      this.process.on('error', (error) => {
        this.emit('log', `[ERROR] Backend process error: ${error.message}`)
        this.setStatus('error')
      })

      // 等待后端就绪
      await this.waitForReady()

    } catch (error) {
      this.emit('log', `[ERROR] Failed to start backend: ${error}`)
      this.setStatus('error')
      throw error
    }
  }

  /**
   * 等待后端就绪
   */
  private waitForReady(timeout: number = 60000): Promise<void> {
    return new Promise((resolve, reject) => {
      const startTime = Date.now()
      
      const checkHealth = () => {
        this.checkHealthEndpoint()
          .then((isHealthy) => {
            if (isHealthy) {
              this.setStatus('running')
              resolve()
            } else if (Date.now() - startTime > timeout) {
              reject(new Error('Backend startup timeout'))
            } else {
              setTimeout(checkHealth, 1000)
            }
          })
          .catch(() => {
            if (Date.now() - startTime > timeout) {
              reject(new Error('Backend startup timeout'))
            } else {
              setTimeout(checkHealth, 1000)
            }
          })
      }
      
      // 等待 2 秒后开始检查
      setTimeout(checkHealth, 2000)
    })
  }

  /**
   * 检查健康检查端点
   */
  private checkHealthEndpoint(): Promise<boolean> {
    return new Promise((resolve) => {
      const req = http.request(
        {
          hostname: 'localhost',
          port: 8000,
          path: '/api/status',
          method: 'GET',
          timeout: 5000
        },
        (res) => {
          resolve(res.statusCode === 200)
        }
      )
      
      req.on('error', () => {
        resolve(false)
      })
      
      req.on('timeout', () => {
        req.destroy()
        resolve(false)
      })
      
      req.end()
    })
  }

  /**
   * 启动健康检查
   */
  private startHealthCheck(): void {
    this.stopHealthCheck()
    
    this.healthCheckInterval = setInterval(async () => {
      const isHealthy = await this.checkHealthEndpoint()
      if (!isHealthy && this.status === 'running') {
        this.emit('log', '[WARN] Backend health check failed')
        this.setStatus('error')
      }
    }, 30000) // 每 30 秒检查一次
  }

  /**
   * 停止健康检查
   */
  private stopHealthCheck(): void {
    if (this.healthCheckInterval) {
      clearInterval(this.healthCheckInterval)
      this.healthCheckInterval = null
    }
  }

  /**
   * 停止 Python 后端进程
   */
  async stop(): Promise<void> {
    if (!this.process) {
      return
    }

    this.setStatus('stopping')
    this.emit('log', '[INFO] Stopping Python backend...')
    this.stopHealthCheck()

    return new Promise((resolve) => {
      const pid = this.process!.pid

      if (!pid) {
        this.process = null
        this.setStatus('stopped')
        resolve()
        return
      }

      // Windows: 使用 taskkill 终止进程树
      if (process.platform === 'win32') {
        try {
          execSync(`taskkill /pid ${pid} /T /F`, { stdio: 'ignore' })
        } catch {
          // 忽略错误，进程可能已经退出
        }
      } else {
        // Unix: 发送 SIGTERM
        this.process!.kill('SIGTERM')
      }

      // 等待进程退出
      const timeout = setTimeout(() => {
        // 如果 5 秒后还没退出，强制终止
        if (this.process && this.process.pid) {
          this.emit('log', '[WARN] Backend did not exit gracefully, force killing...')
          try {
            if (process.platform === 'win32') {
              execSync(`taskkill /pid ${this.process.pid} /T /F`, { stdio: 'ignore' })
            } else {
              this.process.kill('SIGKILL')
            }
          } catch {
            // 忽略错误
          }
        }
        this.process = null
        this.setStatus('stopped')
        resolve()
      }, 5000)

      this.process!.once('exit', () => {
        clearTimeout(timeout)
        this.process = null
        this.setStatus('stopped')
        this.emit('log', '[INFO] Backend stopped')
        resolve()
      })
    })
  }

  /**
   * 检查进程是否运行中
   */
  isRunning(): boolean {
    return this.process !== null && this.status === 'running'
  }

  /**
   * 获取当前状态
   */
  getStatus(): BackendStatus {
    return this.status
  }

  /**
   * 设置状态并触发事件
   */
  private setStatus(status: BackendStatus): void {
    this.status = status
    this.emit('status', status)
  }
}
