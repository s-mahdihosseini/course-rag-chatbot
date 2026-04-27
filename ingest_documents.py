"""
Ingest course documents into a local ChromaDB vector database.

Examples:
    python ingest_documents.py documents/
    python ingest_documents.py documents/lecture-01.pdf
    python ingest_documents.py https://example.edu/course/notes
    python ingest_documents.py --list
    python ingest_documents.py --clear --yes
"""
from __future__ import annotations

import argparse
import hashlib
import os
from pathlib import Path
from typing import Dict, List

from dotenv import load_dotenv

load_dotenv(dotenv_path=Path(__file__).resolve().with_name(".env"), override=True)
os.environ.setdefault("ANONYMIZED_TELEMETRY", os.getenv("ANONYMIZED_TELEMETRY", "False"))

import chromadb
import requests
from bs4 import BeautifulSoup
from chromadb.config import Settings
from chromadb.utils import embedding_functions
from pypdf import PdfReader


ROOT = Path(__file__).resolve().parent


def resolve_local_path(path_value: str) -> str:
    path = Path(path_value).expanduser()
    if path.is_absolute():
        return str(path)
    return str((ROOT / path).resolve())


CHROMA_DB_PATH = resolve_local_path(os.getenv("CHROMA_DB_PATH", "./chroma_db"))
CHROMA_COLLECTION = os.getenv("CHROMA_COLLECTION", "course_materials")

SUPPORTED_TEXT_EXTS = {
    ".txt",
    ".md",
    ".rst",
    ".tex",
    ".py",
    ".js",
    ".java",
    ".cpp",
    ".c",
    ".go",
    ".rs",
    ".html",
    ".css",
}
SUPPORTED_PDF_EXTS = {".pdf"}
SUPPORTED_EXTS = SUPPORTED_TEXT_EXTS | SUPPORTED_PDF_EXTS

client = chromadb.PersistentClient(
    path=CHROMA_DB_PATH,
    settings=Settings(anonymized_telemetry=False),
)
embedding_function = embedding_functions.DefaultEmbeddingFunction()
collection = client.get_or_create_collection(
    name=CHROMA_COLLECTION,
    embedding_function=embedding_function,
    metadata={"description": "Indexed course materials"},
)


def display_source(file_path: str | Path) -> str:
    path = Path(file_path).resolve()
    try:
        return str(path.relative_to(ROOT.resolve()))
    except ValueError:
        return path.name


def chunk_text(text: str, chunk_size: int = 1000, overlap: int = 200) -> List[str]:
    chunks: List[str] = []
    start = 0
    text = (text or "").strip()
    n = len(text)

    if not text:
        return []

    while start < n:
        end = min(start + chunk_size, n)
        chunk = text[start:end]

        if end < n:
            last_period = chunk.rfind(". ")
            last_newline = chunk.rfind("\n")
            last_break = max(last_period, last_newline)
            if last_break > int(chunk_size * 0.5):
                chunk = chunk[: last_break + 1]
                end = start + last_break + 1

        chunk = chunk.strip()
        if chunk:
            chunks.append(chunk)

        next_start = end - overlap
        if next_start <= start:
            next_start = end
        start = next_start

    return chunks


def ingest_pdf(file_path: str) -> List[Dict]:
    print(f"Processing PDF: {file_path}")
    reader = PdfReader(file_path)
    documents: List[Dict] = []

    for page_num, page in enumerate(reader.pages):
        text = (page.extract_text() or "").strip()
        if not text:
            continue

        for i, chunk in enumerate(chunk_text(text)):
            documents.append(
                {
                    "content": chunk,
                    "metadata": {
                        "source": display_source(file_path),
                        "type": "pdf",
                        "page": page_num + 1,
                        "chunk": i,
                    },
                }
            )

    print(f"  Extracted {len(documents)} chunks from {len(reader.pages)} pages.")
    return documents


def ingest_text_file(file_path: str) -> List[Dict]:
    print(f"Processing text file: {file_path}")
    path = Path(file_path)
    text = path.read_text(encoding="utf-8", errors="ignore")
    file_ext = path.suffix.lower()
    file_type = "code" if file_ext in {".py", ".js", ".java", ".cpp", ".c", ".go", ".rs"} else "text"

    documents: List[Dict] = []
    for i, chunk in enumerate(chunk_text(text)):
        documents.append(
            {
                "content": chunk,
                "metadata": {
                    "source": display_source(path),
                    "type": file_type,
                    "extension": file_ext,
                    "chunk": i,
                },
            }
        )

    print(f"  Extracted {len(documents)} chunks.")
    return documents


def ingest_web_page(url: str) -> List[Dict]:
    print(f"Processing web page: {url}")
    try:
        response = requests.get(url, timeout=20)
        response.raise_for_status()
    except Exception as exc:
        print(f"  Error fetching page: {exc}")
        return []

    soup = BeautifulSoup(response.text, "html.parser")
    for node in soup(["script", "style"]):
        node.decompose()

    lines = [line.strip() for line in soup.get_text(separator="\n").splitlines()]
    text = "\n".join(line for line in lines if line)
    title = soup.title.string.strip() if soup.title and soup.title.string else "Untitled page"

    documents: List[Dict] = []
    for i, chunk in enumerate(chunk_text(text)):
        documents.append(
            {
                "content": chunk,
                "metadata": {
                    "source": url,
                    "type": "webpage",
                    "title": title,
                    "chunk": i,
                },
            }
        )

    print(f"  Extracted {len(documents)} chunks.")
    return documents


def stable_id(metadata: Dict) -> str:
    key = "|".join(
        str(metadata.get(field, ""))
        for field in ("type", "source", "page", "chunk")
    )
    return hashlib.sha1(key.encode("utf-8")).hexdigest()


def add_to_database(documents: List[Dict]) -> None:
    if not documents:
        return

    ids = [stable_id(doc["metadata"]) for doc in documents]
    contents = [doc["content"] for doc in documents]
    metadatas = [doc["metadata"] for doc in documents]
    collection.upsert(documents=contents, metadatas=metadatas, ids=ids)
    print(f"  Added or updated {len(documents)} chunks.")


def ingest_path(path: str) -> None:
    if path.startswith(("http://", "https://")):
        add_to_database(ingest_web_page(path))
        return

    candidate = Path(path)
    if candidate.is_file():
        ext = candidate.suffix.lower()
        if ext in SUPPORTED_PDF_EXTS:
            add_to_database(ingest_pdf(str(candidate)))
        elif ext in SUPPORTED_TEXT_EXTS:
            add_to_database(ingest_text_file(str(candidate)))
        else:
            print(f"Unsupported file type: {ext} ({candidate})")
        return

    if candidate.is_dir():
        print(f"Processing directory: {candidate}")
        for file_path in sorted(candidate.rglob("*")):
            if file_path.is_file() and file_path.suffix.lower() in SUPPORTED_EXTS:
                try:
                    ingest_path(str(file_path))
                except Exception as exc:
                    print(f"  Error processing {file_path}: {exc}")
        return

    print(f"Path not found: {path}")


def list_documents() -> None:
    count = collection.count()
    print(f"\nTotal chunks in database: {count}")
    if count <= 0:
        return

    results = collection.get(limit=min(10, count))
    print("\nSample indexed chunks:")
    for i, metadata in enumerate(results.get("metadatas", []), 1):
        source = metadata.get("source", "Unknown")
        page = metadata.get("page")
        suffix = f", page {page}" if page else ""
        print(f"{i}. {source}{suffix} ({metadata.get('type', 'document')})")


def clear_database(assume_yes: bool = False) -> None:
    global collection
    if not assume_yes:
        confirm = input(f"Clear the entire '{CHROMA_COLLECTION}' collection? Type yes: ")
        if confirm.lower() != "yes":
            print("Operation cancelled.")
            return

    try:
        client.delete_collection(CHROMA_COLLECTION)
    except Exception:
        pass

    collection = client.get_or_create_collection(
        name=CHROMA_COLLECTION,
        embedding_function=embedding_function,
        metadata={"description": "Indexed course materials"},
    )
    print("Database cleared.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Ingest course documents for the RAG chatbot.")
    parser.add_argument("paths", nargs="*", help="Files, directories, or URLs to index")
    parser.add_argument("--list", action="store_true", help="List indexed documents")
    parser.add_argument("--clear", action="store_true", help="Clear the vector database")
    parser.add_argument("--yes", action="store_true", help="Skip confirmation when used with --clear")
    args = parser.parse_args()

    if args.clear:
        clear_database(assume_yes=args.yes)
    elif args.list:
        list_documents()
    elif args.paths:
        for input_path in args.paths:
            ingest_path(input_path)
        print("\nIngestion complete.")
        list_documents()
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
