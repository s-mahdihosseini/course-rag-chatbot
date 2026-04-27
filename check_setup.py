#!/usr/bin/env python3
"""
Quick local setup check. This script never prints secret values.
"""
from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
load_dotenv(dotenv_path=ROOT / ".env", override=True)


def resolve_local_path(path_value: str) -> str:
    path = Path(path_value).expanduser()
    if path.is_absolute():
        return str(path)
    return str((ROOT / path).resolve())


def status(label: str, ok: bool, detail: str = "") -> None:
    marker = "OK" if ok else "MISSING"
    suffix = f" - {detail}" if detail else ""
    print(f"[{marker}] {label}{suffix}")


def main() -> None:
    env_path = ROOT / ".env"
    status(".env file", env_path.exists(), str(env_path) if env_path.exists() else "copy .env.example to .env")

    status("ANTHROPIC_API_KEY", bool(os.getenv("ANTHROPIC_API_KEY")), "configured" if os.getenv("ANTHROPIC_API_KEY") else "")
    status("COURSE_NAME", bool(os.getenv("COURSE_NAME")), os.getenv("COURSE_NAME", ""))

    docs_dir = ROOT / "documents"
    docs = [path for path in docs_dir.rglob("*") if path.is_file() and path.name != "README.md"] if docs_dir.exists() else []
    status("course documents", bool(docs), f"{len(docs)} file(s) found")

    try:
        import chromadb
        from chromadb.utils import embedding_functions

        db_path = os.getenv("CHROMA_DB_PATH", "./chroma_db")
        collection_name = os.getenv("CHROMA_COLLECTION", "course_materials")
        client = chromadb.PersistentClient(path=resolve_local_path(db_path))
        collection = client.get_collection(
            name=collection_name,
            embedding_function=embedding_functions.DefaultEmbeddingFunction(),
        )
        status("vector database", collection.count() > 0, f"{collection.count()} indexed chunk(s)")
    except Exception as exc:
        status("vector database", False, f"run `python ingest_documents.py documents/` ({exc})")

    status("Ed token", bool(os.getenv("ED_TOKEN")), "needed only for Ed bot")
    status("Ed course id", bool(os.getenv("ED_COURSE_ID")), "needed only for Ed bot")
    status("Slack bot token", bool(os.getenv("SLACK_BOT_TOKEN")), "needed only for Slack bot")
    status("Slack app token", bool(os.getenv("SLACK_APP_TOKEN")), "needed only for Slack bot")


if __name__ == "__main__":
    main()
