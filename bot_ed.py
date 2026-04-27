#!/usr/bin/env python3
"""
Ed Discussion polling bot.

The bot watches recent threads/comments, responds when a trigger is present,
and stores processed IDs locally to avoid duplicate replies.
"""
from __future__ import annotations

import os
import re
import sqlite3
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from dotenv import load_dotenv
import requests

load_dotenv(dotenv_path=Path(__file__).resolve().with_name(".env"), override=True)

from rag_core import answer_question


def _clean_text(text: str) -> str:
    return (text or "").strip()


def strip_xml_tags(text: str) -> str:
    text = re.sub(r"<[^>]+>", " ", text or "")
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def extract_best_text(obj: Dict[str, Any]) -> str:
    document = _clean_text(obj.get("document", ""))
    if document:
        return document

    content = _clean_text(obj.get("content", ""))
    if content:
        return strip_xml_tags(content)

    return ""


def parse_triggers() -> List[str]:
    raw = os.getenv("BOT_TRIGGERS") or os.getenv("BOT_TRIGGER") or "@bot"
    triggers = [trigger.strip().lower() for trigger in raw.split(",") if trigger.strip()]
    return triggers or ["@bot"]


def contains_trigger(text: str, triggers: List[str]) -> bool:
    lowered = (text or "").lower()
    return any(trigger in lowered for trigger in triggers)


def remove_triggers(text: str, triggers: List[str]) -> str:
    output = text or ""
    for trigger in triggers:
        output = re.sub(re.escape(trigger), "", output, flags=re.IGNORECASE)
    return output.strip()


def raw_content(obj: Dict[str, Any]) -> str:
    return _clean_text(obj.get("content", ""))


def mentioned_bot(raw_xml: str, bot_user_id: Optional[int]) -> bool:
    if not raw_xml or not bot_user_id:
        return False
    return re.search(rf'<mention\s+id="{bot_user_id}"\b', raw_xml) is not None


def allow_self_triggers() -> bool:
    return os.getenv("ALLOW_SELF_TRIGGERS", "false").lower() in {"1", "true", "yes"}


def flatten_comments(comments: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    output: List[Dict[str, Any]] = []
    queue: List[Dict[str, Any]] = list(comments or [])

    while queue:
        comment = queue.pop(0)
        output.append(comment)
        children = comment.get("comments")
        if isinstance(children, list) and children:
            queue.extend(children)

    return output


def dedupe_by_id(comments: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    seen = set()
    output: List[Dict[str, Any]] = []

    for comment in comments:
        comment_id = comment.get("id")
        if not isinstance(comment_id, int) or comment_id in seen:
            continue
        seen.add(comment_id)
        output.append(comment)

    return output


def comment_author(comment: Dict[str, Any]) -> str:
    user = comment.get("user") if isinstance(comment.get("user"), dict) else {}
    name = user.get("name") or ""
    if name:
        return str(name)
    user_id = comment.get("user_id")
    return f"user_{user_id}" if user_id else "user"


def excerpt(text: str, limit: int = 180) -> str:
    text = re.sub(r"\s+", " ", _clean_text(text))
    if len(text) <= limit:
        return text
    return text[: limit - 1] + "..."


def sanitize_quote(text: str, triggers: List[str]) -> str:
    output = text or ""
    for trigger in triggers:
        output = re.sub(re.escape(trigger), "", output, flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", output).strip()


class EdClient:
    def __init__(self, base_url: str, token: str, timeout_s: int = 30):
        self.base_url = base_url.rstrip("/")
        self.timeout_s = timeout_s
        self.session = requests.Session()
        self.session.headers.update(
            {
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
                "User-Agent": "course-rag-bot/1.0",
                "Accept": "application/json",
            }
        )

    def _url(self, path: str) -> str:
        if not path.startswith("/"):
            path = "/" + path
        return self.base_url + path

    def get_user(self) -> Dict[str, Any]:
        response = self.session.get(self._url("/api/user"), timeout=self.timeout_s)
        response.raise_for_status()
        return response.json()

    def get_course_threads(self, course_id: int) -> Dict[str, Any]:
        params = {
            "limit": int(os.getenv("THREAD_LIMIT", "30")),
            "sort": "new",
        }
        response = self.session.get(
            self._url(f"/api/courses/{course_id}/threads"),
            params=params,
            timeout=self.timeout_s,
        )
        response.raise_for_status()
        return response.json()

    def get_thread(self, thread_id: int) -> Dict[str, Any]:
        response = self.session.get(self._url(f"/api/threads/{thread_id}"), timeout=self.timeout_s)
        response.raise_for_status()
        return response.json()

    def get_thread_comments(self, thread_id: int) -> Dict[str, Any]:
        response = self.session.get(self._url(f"/api/threads/{thread_id}/comments"), timeout=self.timeout_s)
        response.raise_for_status()
        return response.json()

    def post_comment(self, thread_id: int, text: str, is_private: bool = False) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "comment": {
                "type": "comment",
                "is_anonymous": False,
                "is_private": bool(is_private),
                "content": self._to_ed_document(text),
            }
        }
        response = self.session.post(
            self._url(f"/api/threads/{thread_id}/comments"),
            json=payload,
            timeout=self.timeout_s,
        )
        response.raise_for_status()
        return response.json()

    @staticmethod
    def _to_ed_document(text: str) -> str:
        escaped = (
            (text or "")
            .replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
        )
        return f'<document version="2.0"><paragraph>{escaped}</paragraph></document>'


class StateDB:
    def __init__(self, path: str = "ed_bot_state.sqlite"):
        self.conn = sqlite3.connect(path)
        self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS processed_threads (
                thread_id INTEGER PRIMARY KEY,
                processed_at INTEGER NOT NULL
            )
            """
        )
        self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS processed_comments (
                comment_id INTEGER PRIMARY KEY,
                processed_at INTEGER NOT NULL
            )
            """
        )
        self.conn.commit()

    def is_thread_processed(self, thread_id: int) -> bool:
        cursor = self.conn.execute("SELECT 1 FROM processed_threads WHERE thread_id=?", (thread_id,))
        return cursor.fetchone() is not None

    def mark_thread_processed(self, thread_id: int) -> None:
        self.conn.execute(
            "INSERT OR REPLACE INTO processed_threads(thread_id, processed_at) VALUES (?, ?)",
            (thread_id, int(time.time())),
        )
        self.conn.commit()

    def is_comment_processed(self, comment_id: int) -> bool:
        cursor = self.conn.execute("SELECT 1 FROM processed_comments WHERE comment_id=?", (comment_id,))
        return cursor.fetchone() is not None

    def mark_comment_processed(self, comment_id: int) -> None:
        self.conn.execute(
            "INSERT OR REPLACE INTO processed_comments(comment_id, processed_at) VALUES (?, ?)",
            (comment_id, int(time.time())),
        )
        self.conn.commit()


def list_threads(payload: Dict[str, Any]) -> List[Dict[str, Any]]:
    if isinstance(payload.get("threads"), list):
        return payload["threads"]
    if isinstance(payload.get("data"), dict) and isinstance(payload["data"].get("threads"), list):
        return payload["data"]["threads"]
    if isinstance(payload, list):
        return payload
    return []


def get_thread_id(thread: Dict[str, Any]) -> Optional[int]:
    for key in ("id", "thread_id"):
        value = thread.get(key)
        if isinstance(value, int):
            return value
    return None


def extract_thread_text(thread_obj: Dict[str, Any]) -> str:
    base = thread_obj.get("thread") if isinstance(thread_obj.get("thread"), dict) else thread_obj
    title = _clean_text(base.get("title", ""))
    body = extract_best_text(base)
    return "\n".join(part for part in [title, body] if part).strip()


def list_comments(payload: Dict[str, Any]) -> List[Dict[str, Any]]:
    if isinstance(payload.get("comments"), list):
        return payload["comments"]
    if isinstance(payload.get("data"), dict) and isinstance(payload["data"].get("comments"), list):
        return payload["data"]["comments"]
    if isinstance(payload, list):
        return payload
    return []


def get_comment_id(comment: Dict[str, Any]) -> Optional[int]:
    value = comment.get("id")
    return value if isinstance(value, int) else None


def extract_comment_text(comment: Dict[str, Any]) -> str:
    return extract_best_text(comment)


def build_conversation_window(
    thread_title_and_body: str,
    comments: List[Dict[str, Any]],
    up_to_comment_id: Optional[int],
    window_size: int,
) -> str:
    filtered = comments
    if up_to_comment_id is not None:
        filtered = [
            comment
            for comment in comments
            if isinstance(comment.get("id"), int) and comment["id"] <= up_to_comment_id
        ]
        filtered.sort(key=lambda item: item.get("id", 0))

    tail = filtered[-window_size:] if window_size > 0 else filtered

    lines: List[str] = []
    if thread_title_and_body:
        lines.extend(["THREAD:", thread_title_and_body, ""])

    lines.append("CONVERSATION (most recent last):")
    for comment in tail:
        text = extract_comment_text(comment)
        if text:
            lines.append(f"{comment_author(comment)}: {text}")

    return "\n".join(lines).strip()


def make_quote_header(trigger_comment: Dict[str, Any], triggers: List[str]) -> str:
    who = comment_author(trigger_comment)
    text = sanitize_quote(excerpt(extract_comment_text(trigger_comment), 180), triggers)
    comment_id = trigger_comment.get("id")

    if text:
        return f'Replying to {who} (comment {comment_id}): "{text}"\n\n'
    return f"Replying to {who} (comment {comment_id}).\n\n"


def collect_comments(ed: EdClient, thread_id: int, thread_full: Dict[str, Any]) -> List[Dict[str, Any]]:
    embedded_comments: List[Dict[str, Any]] = []
    if isinstance(thread_full.get("thread"), dict) and isinstance(thread_full["thread"].get("comments"), list):
        embedded_comments = thread_full["thread"]["comments"]
    elif isinstance(thread_full.get("comments"), list):
        embedded_comments = thread_full["comments"]

    if embedded_comments:
        comments = embedded_comments
    else:
        try:
            comments = list_comments(ed.get_thread_comments(thread_id))
        except Exception:
            comments = []

    comments = flatten_comments(comments)
    comments = dedupe_by_id(comments)
    return sorted(comments, key=lambda item: item.get("id", 0) if isinstance(item.get("id"), int) else 0)


def run_bot(ed: EdClient, course_id: int, poll_seconds: int) -> None:
    triggers = parse_triggers()
    window_size = int(os.getenv("CONTEXT_WINDOW", "10"))
    reply_private = os.getenv("BOT_REPLY_PRIVATE", "false").lower() in {"1", "true", "yes"}
    scan_newest_threads = int(os.getenv("SCAN_NEWEST_THREADS", "50"))
    db = StateDB(path=os.getenv("STATE_DB_PATH", "ed_bot_state.sqlite"))

    me = ed.get_user()
    user = me.get("user") if isinstance(me.get("user"), dict) else {}
    my_email = user.get("email", "(unknown)")
    my_user_id = user.get("id")

    print(f"Logged in as: {my_email}")
    print(f"Triggers: {triggers}")
    print(f"My user_id: {my_user_id}")
    print(f"Context window: last {window_size} comments")
    print(f"Reply private: {reply_private}")
    print(f"Scanning newest {scan_newest_threads} threads")

    while True:
        try:
            threads = list_threads(ed.get_course_threads(course_id))
            threads = sorted(threads, key=lambda item: item.get("id", 0), reverse=True)
            threads = threads[: max(1, scan_newest_threads)]

            for thread in threads:
                thread_id = get_thread_id(thread)
                if thread_id is None:
                    continue

                thread_full = ed.get_thread(thread_id)
                thread_text = extract_thread_text(thread_full)
                comments = collect_comments(ed, thread_id, thread_full)

                thread_raw = ""
                if isinstance(thread_full.get("thread"), dict):
                    thread_raw = raw_content(thread_full["thread"])

                fired_thread = contains_trigger(thread_text, triggers) or mentioned_bot(thread_raw, my_user_id)

                if not db.is_thread_processed(thread_id) and fired_thread:
                    thread_author_id = None
                    if isinstance(thread_full.get("thread"), dict):
                        thread_author_id = thread_full["thread"].get("user_id")

                    if not allow_self_triggers() and my_user_id is not None and thread_author_id == my_user_id:
                        db.mark_thread_processed(thread_id)
                    else:
                        question = remove_triggers(thread_text, triggers)
                        conversation = build_conversation_window(
                            thread_text,
                            comments,
                            up_to_comment_id=None,
                            window_size=window_size,
                        )
                        answer = answer_question(question=question, conversation=conversation)
                        ed.post_comment(thread_id, answer, is_private=reply_private)
                        print(f"Replied to thread body {thread_id}")
                        db.mark_thread_processed(thread_id)

                for comment in comments:
                    comment_id = get_comment_id(comment)
                    if comment_id is None or db.is_comment_processed(comment_id):
                        continue

                    if not allow_self_triggers() and my_user_id is not None and comment.get("user_id") == my_user_id:
                        db.mark_comment_processed(comment_id)
                        continue

                    comment_text = extract_comment_text(comment)
                    comment_raw = raw_content(comment)

                    if not comment_text and not comment_raw:
                        db.mark_comment_processed(comment_id)
                        continue

                    fired_comment = contains_trigger(comment_text, triggers) or mentioned_bot(comment_raw, my_user_id)
                    if not fired_comment:
                        db.mark_comment_processed(comment_id)
                        continue

                    question = remove_triggers(comment_text, triggers)
                    conversation = build_conversation_window(
                        thread_text,
                        comments,
                        up_to_comment_id=comment_id,
                        window_size=window_size,
                    )
                    answer = answer_question(question=question, conversation=conversation)
                    final_text = make_quote_header(comment, triggers) + answer
                    ed.post_comment(thread_id, final_text, is_private=reply_private)
                    print(f"Replied to comment {comment_id} in thread {thread_id}")
                    db.mark_comment_processed(comment_id)

        except Exception as exc:
            import traceback

            print(f"Loop error: {exc}")
            traceback.print_exc()

        time.sleep(poll_seconds)


def main() -> None:
    base_url = os.getenv("ED_BASE_URL", "https://us.edstem.org").rstrip("/")
    token = os.getenv("ED_TOKEN")
    course_id_raw = os.getenv("ED_COURSE_ID")

    if not token:
        raise RuntimeError("ED_TOKEN is missing. Add it to .env.")
    if not course_id_raw:
        raise RuntimeError("ED_COURSE_ID is missing. Add it to .env.")

    poll_seconds = int(os.getenv("POLL_SECONDS", "15"))
    ed = EdClient(base_url=base_url, token=token)
    run_bot(ed, course_id=int(course_id_raw), poll_seconds=poll_seconds)


if __name__ == "__main__":
    main()
