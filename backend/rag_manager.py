# -*- coding: utf-8 -*-
"""
RAG 管理器 (Retrieval-Augmented Generation Manager)
====================================================
基于 LangChain + FAISS 的检索增强生成模块

核心职责：
    1. Load    - 从 rag_documents/ 加载多种格式文档（txt/pdf/docx/md/csv）
    2. Chunk   - 将文档切分为语义连贯的文本块
    3. Embed   - 调用 Embedding API 将文本块向量化
    4. Store   - 构建 FAISS 向量索引并持久化到磁盘
    5. Retrieve - 根据用户查询检索最相关的文本片段

设计原则：
    - API 隔离：Embedding 使用独立模型（bge-large-zh），与 Chat LLM 分离
    - 时间隔离：索引构建（build_rag_index.py）和对话运行不同时执行
    - 对话时只做"只读检索"，不做任何写入操作

使用方法：
    # === 索引构建阶段（独立运行） ===
    manager = RAGManager(config)
    manager.build_and_save()

    # === 对话阶段（主脚本启动时加载） ===
    manager = RAGManager(config)
    manager.load_index()
    results = manager.retrieve("A股怎么看", top_k=3)
"""

import os
import glob

from langchain_openai import OpenAIEmbeddings
from langchain_community.vectorstores import FAISS
from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_community.document_loaders import (
    TextLoader,
    PyPDFLoader,
    Docx2txtLoader,
    CSVLoader,
    UnstructuredMarkdownLoader,
)


class RAGManager:
    """
    RAG 检索增强生成管理器

    属性:
        docs_dir:        文档目录路径
        index_dir:       索引持久化目录路径
        embeddings:      LangChain Embeddings 实例（独立于 Chat LLM）
        vector_store:    FAISS 向量存储实例
        chunk_size:      文本分块大小
        chunk_overlap:   分块重叠大小
    """

    # 支持的文档格式 → 对应的 LangChain Loader
    LOADER_MAP = {
        ".txt":  TextLoader,
        ".pdf":  PyPDFLoader,
        ".docx": Docx2txtLoader,
        ".csv":  CSVLoader,
        ".md":   UnstructuredMarkdownLoader,
    }

    def __init__(self, docs_dir, index_dir, api_key, api_base_url,
                 embedding_model, chunk_size=500, chunk_overlap=100, top_k=3):
        """
        初始化 RAG 管理器

        参数:
            docs_dir:        rag_documents/ 目录路径
            index_dir:       rag_index/ 目录路径
            api_key:         硅基流动 API Key
            api_base_url:    硅基流动 API Base URL
            embedding_model: Embedding 模型名称（如 BAAI/bge-large-zh-v1.5）
            chunk_size:      文本分块大小（字符数）
            chunk_overlap:   分块重叠大小（字符数）
            top_k:           默认检索返回的片段数量
        """
        self.docs_dir = docs_dir
        self.index_dir = index_dir
        self.chunk_size = chunk_size
        self.chunk_overlap = chunk_overlap
        self.top_k = top_k
        self.vector_store = None

        # 创建独立的 Embedding 客户端（与 Chat LLM 的 OpenAI client 隔离）
        self.embeddings = OpenAIEmbeddings(
            model=embedding_model,
            openai_api_key=api_key,
            openai_api_base=api_base_url,
        )

    # ============================================================
    #  Step 1: Load - 加载文档
    # ============================================================

    def load_documents(self):
        """
        从 docs_dir 加载所有支持格式的文档

        返回:
            list[Document]: LangChain Document 对象列表

        支持格式: .txt, .pdf, .docx, .csv, .md
        """
        if not os.path.exists(self.docs_dir):
            print(f"[RAG] 文档目录不存在: {self.docs_dir}")
            return []

        all_documents = []
        file_count = 0

        for ext, loader_cls in self.LOADER_MAP.items():
            # 搜索该扩展名的所有文件
            pattern = os.path.join(self.docs_dir, f"*{ext}")
            files = glob.glob(pattern)

            for file_path in files:
                try:
                    # TextLoader 需要指定编码，避免 Windows 默认 GBK 读 UTF-8 文件出错
                    if ext == ".txt":
                        loader = loader_cls(file_path, encoding="utf-8")
                    else:
                        loader = loader_cls(file_path)

                    docs = loader.load()
                    all_documents.extend(docs)
                    file_count += 1
                    print(f"  [加载] {os.path.basename(file_path)} -> {len(docs)} 个文档段")
                except Exception as e:
                    print(f"  [警告] 加载失败 {os.path.basename(file_path)}: {e}")

        print(f"[RAG] 共加载 {file_count} 个文件，{len(all_documents)} 个文档段")
        return all_documents

    # ============================================================
    #  Step 2: Chunk - 文本分块
    # ============================================================

    def chunk_documents(self, documents):
        """
        将文档切分为语义连贯的文本块

        使用 RecursiveCharacterTextSplitter，它会按以下优先级分割：
            \\n\\n → \\n → 。→ ！→ ？→ ，→ 空格 → 字符
        这样能尽量保持段落和句子的完整性。

        参数:
            documents: load_documents() 返回的文档列表

        返回:
            list[Document]: 切分后的文本块列表
        """
        splitter = RecursiveCharacterTextSplitter(
            chunk_size=self.chunk_size,
            chunk_overlap=self.chunk_overlap,
            # 中文优化：优先按段落、句号、逗号分割
            separators=["\n\n", "\n", "。", "！", "？", "；", "，", " ", ""],
            length_function=len,
        )

        chunks = splitter.split_documents(documents)
        print(f"[RAG] 文本分块完成: {len(documents)} 个文档段 -> {len(chunks)} 个文本块")
        print(f"  分块参数: chunk_size={self.chunk_size}, overlap={self.chunk_overlap}")
        return chunks

    # ============================================================
    #  Step 3: Embed + Store - 向量化并构建索引
    # ============================================================

    def build_index(self, chunks):
        """
        将文本块向量化并构建 FAISS 索引

        参数:
            chunks: chunk_documents() 返回的文本块列表

        说明:
            - 调用 Embedding API 将每个文本块转为向量
            - 构建 FAISS 索引用于高效相似度检索
            - 这一步会产生 API 调用费用（按 token 计费，Embedding 很便宜）
        """
        if not chunks:
            print("[RAG] 没有文本块可供索引，跳过")
            return

        print(f"[RAG] 正在向量化 {len(chunks)} 个文本块（调用 Embedding API）...")
        self.vector_store = FAISS.from_documents(
            documents=chunks,
            embedding=self.embeddings,
        )
        print(f"[RAG] FAISS 索引构建完成！共 {len(chunks)} 个向量")

    # ============================================================
    #  Step 4: Save / Load - 索引持久化
    # ============================================================

    def save_index(self):
        """将 FAISS 索引持久化到磁盘"""
        if self.vector_store is None:
            print("[RAG] 没有索引可保存")
            return

        os.makedirs(self.index_dir, exist_ok=True)
        self.vector_store.save_local(self.index_dir)
        print(f"[RAG] 索引已保存到: {self.index_dir}")

    def load_index(self):
        """
        从磁盘加载已构建的 FAISS 索引（对话时使用）

        返回:
            bool: 是否成功加载
        """
        index_file = os.path.join(self.index_dir, "index.faiss")
        if not os.path.exists(index_file):
            print(f"[RAG] 索引文件不存在: {index_file}")
            print(f"[RAG] 请先运行 build_rag_index.py 构建索引")
            return False

        try:
            self.vector_store = FAISS.load_local(
                self.index_dir,
                self.embeddings,
                allow_dangerous_deserialization=True,  # FAISS 需要此参数
            )
            # 获取索引中的向量数量
            num_vectors = self.vector_store.index.ntotal
            print(f"[RAG] 索引加载成功！共 {num_vectors} 个向量")
            return True
        except Exception as e:
            print(f"[RAG] 索引加载失败: {e}")
            return False

    # ============================================================
    #  Step 5: Retrieve - 检索相关片段
    # ============================================================

    def is_index_ready(self):
        """检查索引是否已加载就绪"""
        return self.vector_store is not None

    def get_stats(self):
        """获取索引统计信息"""
        if self.vector_store is None:
            return {"vectors": 0, "ready": False}
        return {
            "vectors": self.vector_store.index.ntotal,
            "ready": True,
        }

    def retrieve(self, query, top_k=None):
        """
        根据用户查询检索最相关的文本片段

        参数:
            query:  用户输入的查询文本
            top_k:  返回的最相关片段数量（默认使用初始化时的 self.top_k）

        返回:
            list[str]: 相关文本片段列表（纯文本）
            如果索引未加载或检索失败，返回空列表
        """
        if top_k is None:
            top_k = self.top_k

        if self.vector_store is None:
            return []

        try:
            # similarity_search_with_score 返回 (Document, score) 元组
            results = self.vector_store.similarity_search_with_score(query, k=top_k)

            retrieved_texts = []
            for doc, score in results:
                retrieved_texts.append(doc.page_content)
                source = doc.metadata.get("source", "未知来源")
                source_name = os.path.basename(source) if source != "未知来源" else source
                print(f"  [检索] 相似度={score:.4f} | 来源={source_name} | 内容={doc.page_content[:50]}...")

            return retrieved_texts

        except Exception as e:
            print(f"[RAG] 检索失败: {e}")
            return []

    def format_context(self, retrieved_texts):
        """
        将检索到的文本片段格式化为 LLM 可用的参考资料字符串

        参数:
            retrieved_texts: retrieve() 返回的文本列表

        返回:
            str: 格式化后的参考资料文本，可直接注入到 prompt 中
        """
        if not retrieved_texts:
            return ""

        context_parts = ["[以下是与你的问题相关的参考资料，请基于这些资料回答]"]
        for i, text in enumerate(retrieved_texts, 1):
            context_parts.append(f"--- 参考资料 {i} ---\n{text}")
        context_parts.append("--- 参考资料结束 ---")

        return "\n\n".join(context_parts)

    # ============================================================
    #  便捷方法：一键构建索引（供 build_rag_index.py 使用）
    # ============================================================

    def build_and_save(self):
        """
        完整的索引构建流程：加载 → 分块 → 向量化 → 保存

        设计为独立运行，不与对话同时执行。
        """
        print("=" * 60)
        print("  RAG 索引构建")
        print("=" * 60)

        # Step 1: 加载文档
        print("\n[Step 1/4] 加载文档...")
        documents = self.load_documents()
        if not documents:
            print("[RAG] 没有找到任何文档，请将文件放入 rag_documents/ 目录")
            return False

        # Step 2: 文本分块
        print("\n[Step 2/4] 文本分块...")
        chunks = self.chunk_documents(documents)
        if not chunks:
            print("[RAG] 分块后没有内容，请检查文档")
            return False

        # Step 3: 向量化 + 构建索引
        print("\n[Step 3/4] 向量化 + 构建索引...")
        self.build_index(chunks)

        # Step 4: 保存索引
        print("\n[Step 4/4] 保存索引...")
        self.save_index()

        print("\n" + "=" * 60)
        print("  RAG 索引构建完成！")
        print(f"  文档数: {len(documents)}")
        print(f"  文本块数: {len(chunks)}")
        print(f"  索引位置: {self.index_dir}")
        print("=" * 60)
        return True


# ============================================================
#  模块级便捷函数
# ============================================================

def format_rag_context(retrieved_texts):
    """
    将检索到的文本片段格式化为可注入 prompt 的参考资料字符串

    这是一个模块级函数，方便主脚本直接调用：
        from rag_manager import RAGManager, format_rag_context

    参数:
        retrieved_texts: RAGManager.retrieve() 返回的文本列表

    返回:
        str: 格式化后的参考资料文本，空列表返回空字符串
    """
    if not retrieved_texts:
        return ""

    parts = []
    for i, text in enumerate(retrieved_texts, 1):
        parts.append(f"[参考资料{i}]\n{text}")

    return "\n\n".join(parts)
