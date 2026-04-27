"""
Shared RAG answer generation for Ed and Slack bots.
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Optional

from anthropic import Anthropic
from dotenv import load_dotenv

from retrieval import retrieve_context

load_dotenv(dotenv_path=Path(__file__).resolve().with_name(".env"), override=True)

NOT_IN = "NOT_IN_COURSE_MATERIAL"

FORMAT_STYLE_INSTRUCTIONS = (
    "Formatting guidelines:\n"
    "- Prefer plain text.\n"
    "- Use Markdown lists when they make an explanation easier to scan.\n"
    "- You may use LaTeX math with $...$ or $$...$$ if the platform supports it.\n"
    "- Do not over-format.\n"
)

COURSE_ONLY_SYSTEM = (
    "You are a course assistant.\n"
    "Answer only from the retrieved course context.\n"
    "Use the conversation history only to resolve references, not as factual evidence.\n"
    f"If the context does not contain the answer, respond exactly with:\n{NOT_IN}\n\n"
    + FORMAT_STYLE_INSTRUCTIONS
)

GENERAL_SYSTEM = (
    "You are a helpful teaching assistant.\n"
    "Answer clearly and note uncertainty.\n\n"
    + FORMAT_STYLE_INSTRUCTIONS
)

_client: Anthropic | None = None


def _truthy(value: str | None) -> bool:
    return (value or "").strip().lower() in {"1", "true", "yes", "y", "on"}


def _get_client() -> Anthropic:
    global _client
    if _client is None:
        key = os.getenv("ANTHROPIC_API_KEY")
        if not key:
            raise RuntimeError("ANTHROPIC_API_KEY is missing. Add it to .env.")
        _client = Anthropic(api_key=key)
    return _client


def _strip_rtf_to_text(rtf: str) -> str:
    """Light RTF-to-text cleanup for users who paste prompts from rich-text editors."""
    text = rtf
    text = re.sub(r"{\\\*?\\(fonttbl|colortbl|stylesheet|info|generator|themedata)[\s\S]*?}", "", text)
    text = re.sub(r"\\'[0-9a-fA-F]{2}", "", text)
    text = re.sub(r"\\[a-zA-Z]+-?\d*\s?", "", text)
    text = text.replace("{", "").replace("}", "")
    text = text.replace("\\~", " ").replace("\\-", "-").replace("\\_", "_")
    text = re.sub(r"[ \t]{2,}", " ", text)
    return text.strip()


def load_prompt_text() -> str:
    env_path = os.getenv("PROMPT_PATH")
    here = Path(__file__).resolve().parent
    candidates: list[Path] = []

    if env_path:
        configured = Path(env_path).expanduser()
        candidates.append(configured if configured.is_absolute() else here / configured)

    candidates.extend([here / "prompt_template.txt", here / "prompt.txt", here / "prompt.rtf"])

    path = next((candidate for candidate in candidates if candidate.exists()), None)
    if not path:
        return (
            "You are an AI teaching assistant for {course_name}.\n"
            "Use only the course context to answer.\n"
            f"If the answer is not in the context, respond exactly with {NOT_IN}.\n\n"
            "Conversation:\n{conversation}\n\n"
            "Course context:\n{context}\n\n"
            "Student question:\n{question}\n"
        )

    raw = path.read_text(encoding="utf-8", errors="ignore")
    if raw.lstrip().startswith("{\\rtf"):
        return _strip_rtf_to_text(raw)
    return raw.strip()


def build_prompt(template: str, *, context: str, conversation: str, question: str) -> str:
    values = {
        "course_name": os.getenv("COURSE_NAME", "this course"),
        "bot_name": os.getenv("BOT_NAME", "CourseBot"),
        "context": context,
        "conversation": conversation,
        "question": question,
    }

    if any("{" + key + "}" in template for key in values):
        prompt = template
        for key, value in values.items():
            prompt = prompt.replace("{" + key + "}", value)
        return prompt

    return (
        template.strip()
        + "\n\nConversation:\n"
        + conversation
        + "\n\nCourse context:\n"
        + context
        + "\n\nStudent question:\n"
        + question
        + "\n"
    )


def _anthropic_call(*, system: str, user_text: str, max_tokens: int | None = None) -> str:
    model = os.getenv("ANTHROPIC_MODEL", "claude-3-5-sonnet-20241022")
    tokens = max_tokens or int(os.getenv("MAX_OUTPUT_TOKENS", "900"))
    msg = _get_client().messages.create(
        model=model,
        max_tokens=tokens,
        system=system,
        messages=[{"role": "user", "content": user_text}],
    )
    return msg.content[0].text.strip()


def _is_not_in_course(answer: str) -> bool:
    text = (answer or "").strip()
    if not text:
        return True
    if text == NOT_IN or text.startswith(NOT_IN):
        return True
    first_line = text.splitlines()[0].strip() if text.splitlines() else ""
    return first_line == NOT_IN or NOT_IN in text


def _not_found_response() -> str:
    return os.getenv(
        "NOT_FOUND_RESPONSE",
        "I could not find enough information in the indexed course materials to answer that. "
        "Try rephrasing the question, mentioning the relevant lecture or reading, or adding the missing material.",
    )


def _general_fallback(question: str, conversation: str) -> str:
    user_text = (
        "Use the conversation below to understand the user's question.\n\n"
        f"Conversation:\n{conversation}\n\n"
        f"User question:\n{question}\n"
    )
    answer = _anthropic_call(system=GENERAL_SYSTEM, user_text=user_text)
    return (
        "Not found in the indexed course materials.\n\n"
        "General background answer, not course-grounded:\n\n"
        f"{answer}"
    )


def answer_question(question: str, conversation: Optional[str] = None) -> str:
    conversation_text = (conversation or "").strip() or "(No prior conversation provided.)"
    question_text = (question or "").strip()
    if not question_text:
        return "Please include a question after mentioning the bot."

    context = retrieve_context(question_text).strip()
    if not context:
        if _truthy(os.getenv("ALLOW_GENERAL_FALLBACK")):
            return _general_fallback(question_text, conversation_text)
        return _not_found_response()

    prompt = build_prompt(
        load_prompt_text(),
        context=context,
        conversation=conversation_text,
        question=question_text,
    )
    course_answer = _anthropic_call(system=COURSE_ONLY_SYSTEM, user_text=prompt)
    if not _is_not_in_course(course_answer):
        return course_answer

    if _truthy(os.getenv("ALLOW_GENERAL_FALLBACK")):
        return _general_fallback(question_text, conversation_text)
    return _not_found_response()
