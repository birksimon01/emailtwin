"""Voice analysis: hard stats computed from the corpus, plus a Claude-written
style guide distilled from real examples.

The stats are deterministic and trustworthy (greeting/sign-off frequencies,
length habits); the LLM guide captures what frequency tables can't (rhythm,
warmth, how directness varies by audience). The drafter uses both.
"""

import json
import logging
import re
import statistics

import claude_client
import config
from corpus import ReplyPair

logger = logging.getLogger(__name__)

_GREETING_RE = re.compile(
    r"^(hi|hey|hello|dear|good (morning|afternoon|evening)|greetings)\b[^\n]*",
    re.IGNORECASE,
)
_SIGNOFF_RE = re.compile(
    r"^(best|thanks|thank you|cheers|sincerely|regards|warm regards|"
    r"best regards|kind regards|talk soon|all the best|take care|warmly|v/r|"
    r"much appreciated|appreciate it)\b[,!.]?\s*$",
    re.IGNORECASE,
)
_EMOJI_RE = re.compile(
    "[\U0001f300-\U0001faff\U00002600-\U000027bf\U0001f000-\U0001f0ff]"
)


def _first_line(text: str) -> str:
    for line in text.split("\n"):
        if line.strip():
            return line.strip()
    return ""


def _detect_signoff(text: str) -> str:
    lines = [ln.strip() for ln in text.split("\n") if ln.strip()]
    for ln in lines[-3:]:
        m = _SIGNOFF_RE.match(ln)
        if m:
            return m.group(1).lower()
    return ""


def compute_stats(pairs: list[ReplyPair]) -> dict:
    """Deterministic voice statistics over the whole corpus."""
    if not pairs:
        return {}

    greetings: dict[str, int] = {}
    signoffs: dict[str, int] = {}
    lengths: list[int] = []
    exclaims = 0
    questions = 0
    emoji_replies = 0
    total_words = 0

    for p in pairs:
        body = p.reply_body
        words = len(body.split())
        lengths.append(words)
        total_words += words

        first = _first_line(body)
        m = _GREETING_RE.match(first)
        key = m.group(1).lower() if m else "(no greeting)"
        greetings[key] = greetings.get(key, 0) + 1

        so = _detect_signoff(body) or "(no sign-off)"
        signoffs[so] = signoffs.get(so, 0) + 1

        exclaims += body.count("!")
        questions += body.count("?")
        if _EMOJI_RE.search(body):
            emoji_replies += 1

    n = len(pairs)
    lengths.sort()
    return {
        "pairs": n,
        "greetings": dict(sorted(greetings.items(), key=lambda kv: -kv[1])),
        "signoffs": dict(sorted(signoffs.items(), key=lambda kv: -kv[1])),
        "reply_words_median": int(statistics.median(lengths)),
        "reply_words_p25": lengths[n // 4],
        "reply_words_p75": lengths[(3 * n) // 4],
        "exclamations_per_100_words": round(100 * exclaims / max(total_words, 1), 2),
        "questions_per_100_words": round(100 * questions / max(total_words, 1), 2),
        "emoji_reply_share": round(emoji_replies / n, 3),
    }


def render_stats_summary(stats: dict) -> str:
    """Human/model-readable summary of the hard stats."""
    if not stats:
        return "(no stats available)"

    def top(d: dict, k: int = 4) -> str:
        items = list(d.items())[:k]
        total = sum(d.values()) or 1
        return ", ".join(f"{key} ({100 * v // total}%)" for key, v in items)

    return (
        f"Measured from {stats['pairs']} real replies:\n"
        f"- Typical reply length: {stats['reply_words_median']} words "
        f"(middle half: {stats['reply_words_p25']}-{stats['reply_words_p75']})\n"
        f"- Greetings: {top(stats['greetings'])}\n"
        f"- Sign-offs: {top(stats['signoffs'])}\n"
        f"- Exclamation marks per 100 words: {stats['exclamations_per_100_words']}\n"
        f"- Questions per 100 words: {stats['questions_per_100_words']}\n"
        f"- Share of replies containing emoji: {stats['emoji_reply_share']}"
    )


def _sample_pairs(pairs: list[ReplyPair], max_chars: int) -> list[ReplyPair]:
    """Recent-weighted, deterministic sample that fits in max_chars."""
    by_date = sorted(pairs, key=lambda p: p.reply_date, reverse=True)
    recent, older = by_date[: len(by_date) * 2 // 3], by_date[len(by_date) * 2 // 3:]
    ordered = recent + older[:: max(len(older) // 20, 1)] if older else recent

    sample, used = [], 0
    for p in ordered:
        cost = len(p.incoming_body) + len(p.reply_body) + 100
        if used + cost > max_chars:
            continue
        sample.append(p)
        used += cost
    return sample


def build_style_guide(
    pairs: list[ReplyPair],
    model: str | None = None,
    max_sample_chars: int = 60_000,
) -> str:
    """Distill a style guide from the corpus; writes it and the stats to disk."""
    stats = compute_stats(pairs)
    config.STYLE_STATS_PATH.parent.mkdir(parents=True, exist_ok=True)
    config.STYLE_STATS_PATH.write_text(
        json.dumps(stats, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    sample = _sample_pairs(pairs, max_sample_chars)
    logger.info("Building style guide from %d sampled pairs...", len(sample))

    examples_block = "\n\n".join(
        f"### Example {i}\n"
        f"[They wrote — from {p.incoming_from_name or p.incoming_from}, "
        f"subject: {p.incoming_subject}]\n{p.incoming_body}\n\n"
        f"[I replied]\n{p.reply_body}"
        for i, p in enumerate(sample, 1)
    )

    user_content = f"""Below are {len(sample)} real email exchanges: something someone sent me, and the reply I actually wrote. Study ONLY my replies and write a style guide that would let a ghostwriter produce emails indistinguishable from mine.

Hard statistics measured over my full corpus (treat these as ground truth):
{render_stats_summary(stats)}

{examples_block}

---

Write the style guide in markdown with exactly these sections:

## Voice in one paragraph
## Greetings and sign-offs (and when I skip them)
## Tone by audience (close colleagues vs. new contacts vs. formal/administrative)
## Sentence rhythm and length habits
## Characteristic phrases and vocabulary (with real examples from my replies)
## Punctuation, capitalization, formatting quirks
## How I say no, push back, or deliver bad news
## Things I never do (patterns absent from my replies that generic AI email drafts typically contain)

Be specific and evidence-based — quote short fragments from my actual replies as evidence. Do not invent traits the examples don't support. Output only the style guide markdown."""

    system = [{
        "type": "text",
        "text": "You are a forensic writing-style analyst. You describe how a "
                "specific person writes, grounded strictly in evidence from "
                "their real writing.",
    }]

    guide = claude_client.complete(
        system, user_content, max_tokens=8192, model=model, stream=True
    )
    config.STYLE_GUIDE_PATH.write_text(guide, encoding="utf-8")
    logger.info("Style guide written to %s", config.STYLE_GUIDE_PATH)
    return guide
