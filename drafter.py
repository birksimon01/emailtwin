"""Compose a reply draft in the user's voice.

Prompt layout is built for cache efficiency: the system prompt (instructions
+ style guide + hard stats) is identical across every draft, carries a cache
breakpoint, and everything volatile — retrieved examples, the incoming
thread — goes in the user turn after it.
"""

import logging
from dataclasses import dataclass, field

import claude_client
import config
import style
from corpus import ReplyPair
from retrieval import Retriever

logger = logging.getLogger(__name__)


@dataclass
class IncomingEmail:
    """The email we are drafting a reply to."""

    sender: str = ""            # bare address
    sender_name: str = ""
    subject: str = ""
    body: str = ""              # cleaned plain text
    thread_context: list[str] = field(default_factory=list)
    # earlier messages in the thread, oldest first, already cleaned/truncated


_BASE_INSTRUCTIONS = """You ghostwrite email replies for one specific person. Your ONLY job is to write exactly what they would have written themselves — their words, their tone, their length, their quirks — as described in the style guide below and evidenced by the example replies provided with each request.

Rules:
- Match the register the style guide prescribes for this kind of recipient. When in doubt, mirror the example replies to the same person.
- Match their typical length. If they answer in two sentences, write two sentences. Never pad.
- Never use phrasing the style guide lists under "Things I never do".
- If the incoming email asks for something you don't have the facts to answer (a specific date, a number, a decision), write the reply the way they would, leaving a bracketed placeholder like [DATE] rather than inventing facts.
- The draft will be reviewed by the person before sending — but write it to be sendable as-is.
- Output ONLY the body of the reply email. No subject line, no commentary, no explanation before or after, no markdown code fences. End the email the way they typically end emails, and nothing after that."""


def _load_style_guide() -> str:
    if config.STYLE_GUIDE_PATH.exists():
        return config.STYLE_GUIDE_PATH.read_text(encoding="utf-8")
    logger.warning(
        "No style guide at %s — run `python cli.py build` first. "
        "Drafting with examples only.", config.STYLE_GUIDE_PATH,
    )
    return "(No style guide built yet — rely entirely on the example replies.)"


def _load_stats_summary() -> str:
    import json

    if config.STYLE_STATS_PATH.exists():
        stats = json.loads(config.STYLE_STATS_PATH.read_text(encoding="utf-8"))
        return style.render_stats_summary(stats)
    return ""


def build_system() -> list[dict]:
    """Stable system prompt: instructions + style guide + stats, cached."""
    guide = _load_style_guide()
    stats = _load_stats_summary()
    text = _BASE_INSTRUCTIONS + "\n\n# Style guide\n\n" + guide
    if stats:
        text += "\n\n# Measured writing statistics\n\n" + stats
    return [{
        "type": "text",
        "text": text,
        "cache_control": {"type": "ephemeral"},
    }]


def build_user_content(
    incoming: IncomingEmail,
    examples: list[ReplyPair],
    instruction: str | None = None,
) -> str:
    parts: list[str] = []

    if examples:
        parts.append(
            "# Example replies this person actually wrote\n"
            "(most similar past exchanges — mirror their voice, not their content)"
        )
        for i, p in enumerate(examples, 1):
            same = " — SAME SENDER as the email below" if (
                p.incoming_from and p.incoming_from == incoming.sender
            ) else ""
            parts.append(
                f"## Example {i}{same}\n"
                f"[Received — from {p.incoming_from_name or p.incoming_from}, "
                f"subject: {p.incoming_subject}]\n{p.incoming_body}\n\n"
                f"[Their actual reply]\n{p.reply_body}"
            )

    parts.append("# The email to reply to now")
    if incoming.thread_context:
        parts.append(
            "[Earlier messages in this thread, oldest first]\n"
            + "\n\n---\n\n".join(incoming.thread_context)
        )
    parts.append(
        f"[Latest message — from {incoming.sender_name or incoming.sender} "
        f"<{incoming.sender}>, subject: {incoming.subject}]\n{incoming.body}"
    )

    if instruction:
        parts.append(f"# Direction from the person for this reply\n{instruction}")

    parts.append(
        "# Task\nWrite the reply they would write. Output only the email body."
    )
    return "\n\n".join(parts)


def _strip_fences(text: str) -> str:
    text = text.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1] if "\n" in text else ""
        text = text.rsplit("```", 1)[0]
    return text.strip()


def draft_reply(
    incoming: IncomingEmail,
    retriever: Retriever,
    instruction: str | None = None,
    model: str | None = None,
) -> str:
    """Produce a reply draft (body text only) for one incoming email."""
    examples = retriever.retrieve(
        incoming.subject, incoming.body, sender=incoming.sender
    )
    system = build_system()
    user_content = build_user_content(incoming, examples, instruction)
    text = claude_client.complete(system, user_content, max_tokens=4096, model=model)
    return _strip_fences(text)
