"""Export a self-contained "voice pack" — the style guide, measured stats,
and a handful of representative real exchanges — as one markdown file.

This is the bridge to the UTH mailbox: Outlook there is driven by Claude in
Chrome rather than an API pipeline, so the voice travels as a document.
Paste the pack into Claude in Chrome's instructions (or keep it open in a
tab and reference it) and ask it to draft replies in Outlook Web using it.
"""

import json
import logging

import config
import style as style_mod
from corpus import ReplyPair

logger = logging.getLogger(__name__)

_HEADER = """# Voice pack: how I write email

You (the assistant reading this) are drafting email replies on my behalf.
Write exactly what I would have written — my words, my tone, my length.
The style guide below was distilled from my real sent mail, the statistics
were measured over the full corpus, and the examples are real exchanges.

Rules:
- Draft replies only; never send anything without me reviewing it.
- Match my typical length — do not pad.
- If a reply needs a fact I haven't given you (a date, a number, a
  decision), leave a bracketed placeholder like [DATE] instead of inventing.
- Output only the email body when I ask for a draft.
"""


def _select_examples(pairs: list[ReplyPair], max_examples: int, max_chars: int) -> list[ReplyPair]:
    """Most recent exchange per correspondent, newest first — diversity over volume."""
    by_date = sorted(pairs, key=lambda p: p.reply_date, reverse=True)
    seen: set[str] = set()
    picked: list[ReplyPair] = []
    used = 0
    for p in by_date:
        if p.incoming_from in seen:
            continue
        cost = len(p.incoming_body) + len(p.reply_body) + 100
        if used + cost > max_chars:
            continue
        seen.add(p.incoming_from)
        picked.append(p)
        used += cost
        if len(picked) >= max_examples:
            break
    return picked


def build_voicepack(
    pairs: list[ReplyPair],
    max_examples: int = 12,
    max_chars: int = 14_000,
) -> str:
    if not config.STYLE_GUIDE_PATH.exists():
        raise RuntimeError(
            "No style guide yet — run `python cli.py build` before exporting "
            "a voice pack."
        )
    guide = config.STYLE_GUIDE_PATH.read_text(encoding="utf-8")

    stats_summary = ""
    if config.STYLE_STATS_PATH.exists():
        stats = json.loads(config.STYLE_STATS_PATH.read_text(encoding="utf-8"))
        stats_summary = style_mod.render_stats_summary(stats)

    examples = _select_examples(pairs, max_examples, max_chars)
    examples_block = "\n\n".join(
        f"### Real exchange {i}\n"
        f"**They wrote** (from {p.incoming_from_name or p.incoming_from}, "
        f"subject: {p.incoming_subject}):\n\n{p.incoming_body}\n\n"
        f"**I replied:**\n\n{p.reply_body}"
        for i, p in enumerate(examples, 1)
    )

    pack = (
        _HEADER
        + "\n---\n\n"
        + guide
        + "\n\n---\n\n## Measured statistics\n\n"
        + stats_summary
        + "\n\n---\n\n## Real examples\n\n"
        + examples_block
        + "\n"
    )

    config.VOICEPACK_PATH.parent.mkdir(parents=True, exist_ok=True)
    config.VOICEPACK_PATH.write_text(pack, encoding="utf-8")
    logger.info(
        "Voice pack written to %s (%d chars, %d examples)",
        config.VOICEPACK_PATH, len(pack), len(examples),
    )
    return pack
