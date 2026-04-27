#!/usr/bin/env python3
"""
Slack Socket Mode bot for the course RAG assistant.
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Dict, List

from dotenv import load_dotenv
from slack_bolt import App
from slack_bolt.adapter.socket_mode import SocketModeHandler

load_dotenv(dotenv_path=Path(__file__).resolve().with_name(".env"), override=True)

from rag_core import answer_question


def required_env(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise RuntimeError(f"{name} is missing. Add it to .env.")
    return value


BOT_NAME = os.getenv("BOT_NAME", "CourseBot")
COURSE_NAME = os.getenv("COURSE_NAME", "your course")
MAX_HISTORY_TURNS = int(os.getenv("MAX_HISTORY_TURNS", "6"))
ALLOW_DMS = os.getenv("SLACK_ALLOW_DMS", "true").lower() in {"1", "true", "yes"}

app = App(token=required_env("SLACK_BOT_TOKEN"))
conversation_history: Dict[str, List[Dict[str, str]]] = {}


def strip_bot_mention(text: str) -> str:
    return re.sub(r"<@[A-Z0-9]+>\s*", "", text or "").strip()


def remember(user_id: str, role: str, content: str) -> None:
    history = conversation_history.setdefault(user_id, [])
    history.append({"role": role, "content": content})
    max_messages = max(1, MAX_HISTORY_TURNS) * 2
    if len(history) > max_messages:
        del history[:-max_messages]


def conversation_text(user_id: str) -> str:
    history = conversation_history.get(user_id, [])
    if not history:
        return "(No prior conversation provided.)"

    lines = []
    for item in history:
        label = "Student" if item["role"] == "user" else BOT_NAME
        lines.append(f"{label}: {item['content']}")
    return "\n".join(lines)


def answer_for_user(message: str, user_id: str) -> str:
    prior = conversation_text(user_id)
    remember(user_id, "user", message)
    answer = answer_question(question=message, conversation=prior)
    remember(user_id, "assistant", answer)
    return answer


@app.event("app_mention")
def handle_app_mention(event, say):
    user_id = event["user"]
    message = strip_bot_mention(event.get("text", ""))
    answer = answer_for_user(message, user_id)
    say(text=answer, thread_ts=event.get("thread_ts", event["ts"]))


@app.event("message")
def handle_direct_message(event, say):
    if event.get("subtype") == "bot_message":
        return
    if event.get("channel_type") != "im":
        return
    if not ALLOW_DMS:
        return

    user_id = event["user"]
    message = event.get("text", "")
    answer = answer_for_user(message, user_id)
    say(text=answer)


@app.command("/coursebot_reset")
def handle_reset_command(ack, command, say):
    ack()
    user_id = command["user_id"]
    conversation_history.pop(user_id, None)
    say("Your conversation history with the course bot has been reset.")


@app.command("/coursebot_help")
def handle_help_command(ack, say):
    ack()
    help_text = (
        f"*{BOT_NAME} for {COURSE_NAME}*\n\n"
        "Ask a question by mentioning the bot in a channel or sending a direct message.\n"
        "Answers are grounded in the indexed course materials. If the answer is not in those materials, "
        "the bot will say so.\n\n"
        "Commands:\n"
        "- `/coursebot_reset` clears your conversation history with the bot.\n"
        "- `/coursebot_help` shows this message."
    )
    say(help_text)


def main() -> None:
    handler = SocketModeHandler(app, required_env("SLACK_APP_TOKEN"))
    print(f"{BOT_NAME} is running in Slack Socket Mode.")
    handler.start()


if __name__ == "__main__":
    main()
