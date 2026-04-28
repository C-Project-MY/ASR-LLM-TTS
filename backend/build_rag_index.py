# -*- coding: utf-8 -*-
"""
RAG 索引构建脚本（独立运行）
=============================
此脚本负责将 rag_documents/ 中的文档加载、分块、向量化，
并将 FAISS 索引保存到 rag_index/ 目录。

!!! 重要 !!!
    - 此脚本必须在对话程序停止时运行，不可与对话同时执行
    - 每次向 rag_documents/ 添加/修改/删除文档后，需重新运行此脚本
    - 构建索引会调用 Embedding API（按 token 计费，费用极低）

使用方法:
    python build_rag_index.py

支持的文档格式:
    .txt  .pdf  .docx  .md  .csv
"""

import sys
import io
if sys.stdout.encoding != 'utf-8':
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

import os

from config import (
    API_KEY, API_BASE_URL,
    RAG_DOCS_DIR, RAG_INDEX_DIR, RAG_EMBEDDING_MODEL,
    RAG_CHUNK_SIZE, RAG_CHUNK_OVERLAP,
)
from rag_manager import RAGManager


def main():
    # 检查文档目录是否存在
    if not os.path.exists(RAG_DOCS_DIR):
        os.makedirs(RAG_DOCS_DIR, exist_ok=True)
        print(f"[提示] 已创建文档目录: {RAG_DOCS_DIR}")
        print(f"[提示] 请将文档文件（.txt/.pdf/.docx/.md/.csv）放入该目录后重新运行")
        return

    # 检查是否有文件
    files = [f for f in os.listdir(RAG_DOCS_DIR)
             if os.path.isfile(os.path.join(RAG_DOCS_DIR, f)) and not f.startswith('.')]
    if not files:
        print(f"[提示] 文档目录为空: {RAG_DOCS_DIR}")
        print(f"[提示] 请将文档文件放入该目录后重新运行")
        return

    print(f"[信息] 文档目录: {RAG_DOCS_DIR}")
    print(f"[信息] 发现 {len(files)} 个文件:")
    for f in files:
        size = os.path.getsize(os.path.join(RAG_DOCS_DIR, f))
        print(f"  - {f} ({size:,} bytes)")

    print(f"\n[信息] Embedding 模型: {RAG_EMBEDDING_MODEL}")
    print(f"[信息] 分块参数: chunk_size={RAG_CHUNK_SIZE}, overlap={RAG_CHUNK_OVERLAP}")
    print(f"[信息] 索引保存目录: {RAG_INDEX_DIR}")

    # 创建 RAG 管理器并构建索引
    manager = RAGManager(
        docs_dir=RAG_DOCS_DIR,
        index_dir=RAG_INDEX_DIR,
        api_key=API_KEY,
        api_base_url=API_BASE_URL,
        embedding_model=RAG_EMBEDDING_MODEL,
        chunk_size=RAG_CHUNK_SIZE,
        chunk_overlap=RAG_CHUNK_OVERLAP,
    )

    success = manager.build_and_save()

    if success:
        print("\n索引构建成功！现在可以启动对话程序了。")
    else:
        print("\n索引构建失败，请检查上面的错误信息。")


if __name__ == "__main__":
    main()
