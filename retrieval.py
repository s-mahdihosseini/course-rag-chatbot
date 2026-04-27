"""
Retrieve relevant course-document chunks from a local ChromaDB database.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Dict, List

from dotenv import load_dotenv

load_dotenv(dotenv_path=Path(__file__).resolve().with_name(".env"), override=True)
os.environ.setdefault("ANONYMIZED_TELEMETRY", os.getenv("ANONYMIZED_TELEMETRY", "False"))

import chromadb
from chromadb.utils import embedding_functions


ROOT = Path(__file__).resolve().parent
DEFAULT_DB_PATH = "./chroma_db"
DEFAULT_COLLECTION = "course_materials"


def resolve_local_path(path_value: str) -> str:
    path = Path(path_value).expanduser()
    if path.is_absolute():
        return str(path)
    return str((ROOT / path).resolve())


class DocumentRetriever:
    """Small wrapper around ChromaDB retrieval for course materials."""

    def __init__(self, db_path: str | None = None, collection_name: str | None = None):
        self.db_path = resolve_local_path(db_path or os.getenv("CHROMA_DB_PATH", DEFAULT_DB_PATH))
        self.collection_name = collection_name or os.getenv("CHROMA_COLLECTION", DEFAULT_COLLECTION)
        self.is_ready = False
        self.collection = None

        try:
            self.client = chromadb.PersistentClient(path=self.db_path)
            self.embedding_function = embedding_functions.DefaultEmbeddingFunction()
            self.collection = self.client.get_collection(
                name=self.collection_name,
                embedding_function=self.embedding_function,
            )
            self.is_ready = True
            print(
                f"DocumentRetriever initialized with "
                f"{self.collection.count()} chunks in '{self.collection_name}'."
            )
        except Exception as exc:
            print(f"Warning: could not initialize document retrieval: {exc}")
            print("Run `python ingest_documents.py documents/` before starting the bot.")

    def retrieve(self, query: str, n_results: int = 4) -> List[Dict]:
        if not self.is_ready or self.collection is None:
            return []

        try:
            count = self.collection.count()
            if count <= 0:
                return []

            results = self.collection.query(
                query_texts=[query],
                n_results=min(max(1, n_results), count),
            )

            documents: List[Dict] = []
            result_docs = results.get("documents") or [[]]
            result_metadatas = results.get("metadatas") or [[]]
            result_distances = results.get("distances") or [[]]

            for i, content in enumerate(result_docs[0]):
                metadata = result_metadatas[0][i] if i < len(result_metadatas[0]) else {}
                distance = result_distances[0][i] if i < len(result_distances[0]) else None
                documents.append(
                    {
                        "content": content,
                        "metadata": metadata or {},
                        "distance": distance,
                    }
                )

            return documents
        except Exception as exc:
            print(f"Error during retrieval: {exc}")
            return []

    @staticmethod
    def format_context(documents: List[Dict]) -> str:
        if not documents:
            return ""

        context_parts = ["Relevant excerpts from indexed course materials:"]
        for i, doc in enumerate(documents, 1):
            metadata = doc.get("metadata") or {}
            source = metadata.get("source", "Unknown source")
            doc_type = metadata.get("type", "document")

            if doc_type == "pdf":
                page = metadata.get("page", "?")
                source_info = f"{source} (page {page})"
            elif doc_type == "webpage":
                source_info = metadata.get("title") or source
            else:
                source_info = source

            context_parts.append(f"\n--- Source {i}: {source_info} ---")
            context_parts.append(doc.get("content", ""))

        return "\n".join(context_parts).strip()


_retriever: DocumentRetriever | None = None


def get_retriever() -> DocumentRetriever:
    global _retriever
    if _retriever is None:
        _retriever = DocumentRetriever()
    return _retriever


def retrieve_context(query: str, n_results: int | None = None) -> str:
    requested = n_results or int(os.getenv("RETRIEVAL_RESULTS", "4"))
    retriever = get_retriever()
    documents = retriever.retrieve(query, requested)
    return retriever.format_context(documents)
