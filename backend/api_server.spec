# -*- mode: python ; coding: utf-8 -*-
"""
PyInstaller spec 文件
将 api_server.py 及其所有依赖打包为 backend.exe

使用方法：
    pyinstaller api_server.spec --noconfirm

注意事项：
1. 使用 --onedir 模式（不用 --onefile，因为模型文件太大）
2. 生成的 exe 命名为 backend.exe，与 pythonBridge.ts 中的路径匹配
3. 不显示控制台窗口但保留日志输出到文件
"""

import sys
import os
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

# 获取当前目录
SPEC_ROOT = os.path.abspath(SPECPATH)

# 收集 funasr 和 modelscope 的隐藏导入
funasr_hiddenimports = collect_submodules('funasr')
modelscope_hiddenimports = collect_submodules('modelscope')
langchain_hiddenimports = collect_submodules('langchain')

# 所有隐藏导入
hiddenimports = [
    # Uvicorn 相关
    'uvicorn',
    'uvicorn.logging',
    'uvicorn.loops',
    'uvicorn.loops.auto',
    'uvicorn.loops.asyncio',
    'uvicorn.protocols',
    'uvicorn.protocols.http',
    'uvicorn.protocols.http.auto',
    'uvicorn.protocols.http.h11_impl',
    'uvicorn.protocols.http.httptools_impl',
    'uvicorn.protocols.websockets',
    'uvicorn.protocols.websockets.auto',
    'uvicorn.protocols.websockets.websockets_impl',
    'uvicorn.protocols.websockets.wsproto_impl',
    'uvicorn.lifespan',
    'uvicorn.lifespan.on',
    'uvicorn.lifespan.off',
    
    # FastAPI 相关
    'fastapi',
    'fastapi.applications',
    'fastapi.routing',
    'fastapi.middleware',
    'fastapi.middleware.cors',
    'starlette',
    'starlette.routing',
    'starlette.middleware',
    'starlette.responses',
    'starlette.websockets',
    'starlette.staticfiles',
    'anyio',
    'anyio._backends._asyncio',
    
    # OpenAI 相关
    'openai',
    'openai._client',
    'openai.types',
    'httpx',
    'httpcore',
    
    # EdgeTTS 相关
    'edge_tts',
    'edge_tts.communicate',
    
    # 音频处理
    'pyaudio',
    'webrtcvad',
    'pygame',
    'pygame.mixer',
    'soundfile',
    'numpy',
    
    # LangChain 相关
    'langchain',
    'langchain.chains',
    'langchain.prompts',
    'langchain.schema',
    'langchain_openai',
    'langchain_community',
    'langchain_community.vectorstores',
    'langchain_community.document_loaders',
    'langchain_text_splitters',
    'langchain_core',
    
    # FAISS
    'faiss',
    
    # 语言检测
    'langid',
    'langdetect',
    
    # 拼音
    'pypinyin',
    
    # 其他
    'python_multipart',
    'dotenv',
    'pydantic',
    'pydantic_core',
    'onnxruntime',
    'torch',
    'torchaudio',
    'torchvision',
    
    # 文档处理
    'pypdf',
    'docx2txt',
    'docx',
    
    # 网络搜索
    'ddgs',
    'duckduckgo_search',
]

# 合并所有隐藏导入
hiddenimports.extend(funasr_hiddenimports)
hiddenimports.extend(modelscope_hiddenimports)
hiddenimports.extend(langchain_hiddenimports)

# 去重
hiddenimports = list(set(hiddenimports))

# 数据文件
datas = [
    # 配置文件
    ('.env', '.'),
    ('.env.example', '.'),
    ('hotwords.txt', '.'),
    
    # Python 模块（作为数据文件包含，确保能找到）
    ('config.py', '.'),
    ('persona_manager.py', '.'),
    ('rag_manager.py', '.'),
    ('tool_manager.py', '.'),
    ('profile_manager.py', '.'),
    ('interruption_manager.py', '.'),
    ('asr_training_collector.py', '.'),
    ('asr_finetune_scheduler.py', '.'),
    ('build_rag_index.py', '.'),
    
    # RAG 文档和索引
    ('rag_documents', 'rag_documents'),
    ('rag_index', 'rag_index'),
    
    # 声纹验证数据
    ('SpeakerVerification_DIR', 'SpeakerVerification_DIR'),
    
    # ASR 训练数据
    ('asr_training_data', 'asr_training_data'),
]

# 收集第三方库的数据文件
datas += collect_data_files('funasr')
datas += collect_data_files('modelscope')
datas += collect_data_files('langchain')
datas += collect_data_files('langchain_community')
datas += collect_data_files('edge_tts')
datas += collect_data_files('pypinyin')
datas += collect_data_files('langdetect')

# 二进制文件（如果有 DLL 需要手动添加）
binaries = []

# 排除不需要的模块以减小体积
excludes = [
    'matplotlib',
    'tkinter',
    'PyQt5',
    'PyQt6',
    'PySide2',
    'PySide6',
    'IPython',
    'jupyter',
    'notebook',
    'pytest',
    'sphinx',
    'cv2',
    'PIL.ImageTk',
]

a = Analysis(
    ['api_server.py'],
    pathex=[SPEC_ROOT],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=None,
    noarchive=False,
)

# 过滤掉重复的数据文件
seen = set()
a.datas = [x for x in a.datas if not (x[0] in seen or seen.add(x[0]))]

pyz = PYZ(a.pure, a.zipped_data, cipher=None)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='backend',  # 输出名称为 backend.exe，与 pythonBridge.ts 匹配
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,  # 不显示控制台窗口
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=None,  # 可以添加图标：icon='frontend/public/icon.ico'
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='backend',  # 输出目录名
)
